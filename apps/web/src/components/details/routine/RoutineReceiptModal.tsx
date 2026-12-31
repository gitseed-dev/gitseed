import React, { useEffect, useState } from 'react'
import {
  AlertTriangle,
  Check,
  Copy,
  Download,
  ExternalLink,
  Loader2,
  ShieldCheck,
  Terminal,
} from 'lucide-react'
import { api } from '../../../api/client'
import { formatFileSize, formatTokens, formatUsd } from '../../../utils/format'
import { safeExternalUrl } from '../../../utils/gitUrls'
import {
  verifyGovernanceReceiptClientSide,
  type ReceiptVerificationResult,
} from '../../../utils/receiptVerification'
import { Modal } from '../../common/Modal'
import type { RoutineReceiptEnvelope } from '../../../types'

export interface RoutineReceiptModalProps {
  isOpen: boolean
  onClose: () => void
  runId: string | null
  routineName: string
}

export const RoutineReceiptModal: React.FC<RoutineReceiptModalProps> = ({
  isOpen,
  onClose,
  runId,
  routineName,
}) => {
  const [envelope, setEnvelope] = useState<RoutineReceiptEnvelope | null>(null)
  const [verification, setVerification] =
    useState<ReceiptVerificationResult | null>(null)
  const [isLoading, setIsLoading] = useState(false)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [copied, setCopied] = useState(false)
  const [copiedVerifyCmd, setCopiedVerifyCmd] = useState(false)

  const receiptFilename = `gitseed-routine-receipt-${runId || 'run'}.json`
  const verifyCommand = `gitseed receipt verify ${receiptFilename} --offline --public-key-file gitseed-pubkey.pem`

  const handleCopyVerifyCommand = async () => {
    try {
      await navigator.clipboard.writeText(verifyCommand)
      setCopiedVerifyCmd(true)
      window.setTimeout(() => setCopiedVerifyCmd(false), 1800)
    } catch {
      /* ignore clipboard error */
    }
  }

  useEffect(() => {
    if (!isOpen || !runId) return
    let cancelled = false
    setIsLoading(true)
    setLoadError(null)
    setEnvelope(null)
    setVerification(null)
    setCopied(false)

    void (async () => {
      try {
        const [fetchedEnvelope, pubKey] = await Promise.all([
          api.routines.getRunReceipt(runId),
          api.receipts.getPublicKey().catch(() => null),
        ])
        if (cancelled) return
        setEnvelope(fetchedEnvelope)
        const result = await verifyGovernanceReceiptClientSide(
          fetchedEnvelope,
          pubKey
        )
        if (!cancelled) {
          setVerification(result)
        }
      } catch (err) {
        if (!cancelled) {
          setLoadError(
            err instanceof Error
              ? err.message
              : 'Failed to load signed routine receipt'
          )
        }
      } finally {
        if (!cancelled) {
          setIsLoading(false)
        }
      }
    })()

    return () => {
      cancelled = true
    }
  }, [isOpen, runId])

  const handleCopyJson = async () => {
    if (!envelope) return
    const { markdown: _unused, ...exportable } = envelope
    void _unused
    try {
      await navigator.clipboard.writeText(JSON.stringify(exportable, null, 2))
      setCopied(true)
      window.setTimeout(() => setCopied(false), 2000)
    } catch {
      // Ignore clipboard write errors in restricted browsing contexts
    }
  }

  const handleDownloadJson = () => {
    if (!envelope) return
    const { markdown: _unused, ...exportable } = envelope
    void _unused
    const blob = new Blob([JSON.stringify(exportable, null, 2)], {
      type: 'application/json',
    })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `gitseed-routine-receipt-${envelope.receipt.run.id}.json`
    a.click()
    window.setTimeout(() => URL.revokeObjectURL(url), 1000)
  }

  return (
    <Modal
      isOpen={isOpen}
      onClose={onClose}
      size="3xl"
      title={
        <div className="flex items-center gap-2 min-w-0">
          <ShieldCheck size={18} className="text-teal-500 shrink-0" />
          <span className="truncate">
            Signed Routine Receipt · {routineName}
          </span>
        </div>
      }
    >
      {isLoading ? (
        <div className="py-12 flex items-center justify-center gap-2.5 text-sm text-zinc-500 dark:text-zinc-400">
          <Loader2 size={16} className="animate-spin text-teal-500" />
          <span>Verifying Ed25519 signature…</span>
        </div>
      ) : loadError || !envelope ? (
        <div className="p-4 rounded-xl bg-rose-500/10 border border-rose-500/30 text-sm text-rose-600 dark:text-rose-300">
          {loadError || 'Signed receipt unavailable'}
        </div>
      ) : (
        <div className="flex flex-col gap-4 text-xs">
          {/* Verification Status Banner */}
          <div
            className={`p-3.5 rounded-xl border flex flex-col gap-2.5 ${verification?.status === 'verified'
                ? 'bg-emerald-500/8 border-emerald-500/30'
                : verification?.status === 'invalid'
                  ? 'bg-rose-500/10 border-rose-500/30'
                  : 'bg-zinc-50 dark:bg-zinc-900/60 border-zinc-200 dark:border-zinc-800'
              }`}
          >
            <div className="flex items-start justify-between gap-3 flex-wrap">
              <div className="flex items-start gap-2.5">
                {verification?.status === 'invalid' ? (
                  <AlertTriangle
                    size={16}
                    className="text-rose-500 shrink-0 mt-0.5"
                  />
                ) : (
                  <ShieldCheck
                    size={16}
                    className="text-emerald-600 dark:text-emerald-400 shrink-0 mt-0.5"
                  />
                )}
                <div className="flex flex-col gap-0.5">
                  <span className="text-sm font-bold text-zinc-900 dark:text-zinc-100">
                    {verification?.label || 'Signed Receipt (Ed25519)'}
                  </span>
                  <span className="text-zinc-600 dark:text-zinc-300">
                    {verification?.detail ||
                      'Canonical payload signed with the control plane Ed25519 key.'}
                  </span>
                </div>
              </div>
              <span className="px-2 py-0.5 rounded-md font-mono bg-white/80 dark:bg-zinc-950/70 border border-zinc-200 dark:border-zinc-800 text-zinc-700 dark:text-zinc-300">
                Key ID: {envelope.key_id}
              </span>
            </div>

            <div className="flex flex-col gap-1">
              <span className="font-semibold text-zinc-600 dark:text-zinc-300">
                Signature Preview (Base64URL)
              </span>
              <code
                title={envelope.signature}
                className="px-2.5 py-1.5 rounded-lg bg-white/90 dark:bg-zinc-950/70 border border-zinc-200/80 dark:border-zinc-800 font-mono text-zinc-700 dark:text-zinc-300 break-all"
              >
                {envelope.signature.length > 64
                  ? `${envelope.signature.slice(0, 36)}…${envelope.signature.slice(-24)}`
                  : envelope.signature}
              </code>
            </div>
          </div>

          {/* Attested Artifact Digests */}
          <div className="flex flex-col gap-2">
            <h4 className="font-bold uppercase tracking-wider text-zinc-600 dark:text-zinc-300">
              Attested Digests (SHA-256)
            </h4>
            <div className="rounded-xl border border-zinc-200 dark:border-zinc-800 divide-y divide-zinc-200 dark:divide-zinc-800 overflow-hidden bg-zinc-50/60 dark:bg-zinc-900/50">
              {[
                {
                  label: 'Routine Instructions',
                  digest: envelope.receipt.artifacts.prompt_sha256,
                },
                {
                  label: 'Summary Report',
                  digest: envelope.receipt.artifacts.summary_sha256,
                },
                {
                  label: 'Memory for Next Run',
                  digest: envelope.receipt.artifacts.carryover_sha256,
                },
              ].map((item) => (
                <div
                  key={item.label}
                  className="px-3.5 py-2 flex flex-col sm:flex-row sm:items-center justify-between gap-1"
                >
                  <span className="font-semibold text-zinc-700 dark:text-zinc-200">
                    {item.label}
                  </span>
                  {item.digest ? (
                    <code className="font-mono text-teal-700 dark:text-teal-300 break-all">
                      sha256:{item.digest}
                    </code>
                  ) : (
                    <span className="font-mono text-zinc-400 dark:text-zinc-500">
                      — (none)
                    </span>
                  )}
                </div>
              ))}
              {envelope.receipt.artifacts.files.map((f) => (
                <div
                  key={f.rel_path}
                  className="px-3.5 py-2 flex flex-col sm:flex-row sm:items-center justify-between gap-1"
                >
                  <span className="font-mono font-semibold text-zinc-700 dark:text-zinc-200">
                    {f.rel_path}{' '}
                    <span className="font-normal text-zinc-400">
                      ({formatFileSize(f.size_bytes)})
                    </span>
                  </span>
                  <code className="font-mono text-teal-700 dark:text-teal-300 break-all">
                    sha256:{f.sha256}
                  </code>
                </div>
              ))}
            </div>
          </div>

          {/* Attested Execution Summary */}
          <div className="rounded-xl border border-zinc-200 dark:border-zinc-800 p-3.5 bg-white dark:bg-zinc-900/40 grid grid-cols-2 sm:grid-cols-4 gap-3">
            <div>
              <span className="block text-zinc-500 dark:text-zinc-400">
                Run ID
              </span>
              <span className="font-mono font-semibold text-zinc-900 dark:text-zinc-100">
                {envelope.receipt.run.id}
              </span>
            </div>
            <div>
              <span className="block text-zinc-500 dark:text-zinc-400">
                Runtime · Model
              </span>
              <span className="font-mono font-semibold text-zinc-900 dark:text-zinc-100">
                {envelope.receipt.run.runtime} · {envelope.receipt.run.model}
              </span>
            </div>
            <div>
              <span className="block text-zinc-500 dark:text-zinc-400">
                Workspace · MCP
              </span>
              <span className="font-mono font-semibold text-zinc-900 dark:text-zinc-100">
                {envelope.receipt.routine.workspace_mode} ·{' '}
                {envelope.receipt.routine.gitseed_mcp_mode}
              </span>
            </div>
            <div>
              <span className="block text-zinc-500 dark:text-zinc-400">
                Spend · Tokens
              </span>
              <span className="font-mono font-semibold text-zinc-900 dark:text-zinc-100 tabular-nums">
                {formatUsd(envelope.receipt.run.cost_usd)} ·{' '}
                {envelope.receipt.run.input_tokens +
                  envelope.receipt.run.output_tokens >
                  0
                  ? `${formatTokens(
                    envelope.receipt.run.input_tokens +
                    envelope.receipt.run.output_tokens
                  )} tok`
                  : 'usage n/a'}
              </span>
            </div>
            <div>
              <span className="block text-zinc-500 dark:text-zinc-400">
                Spend Enforcement
              </span>
              <span className="inline-flex items-center px-1.5 py-0.5 rounded font-mono font-semibold bg-zinc-100 dark:bg-zinc-800 text-zinc-700 dark:text-zinc-200 mt-0.5">
                {envelope.receipt.run.cost_enforcement}
              </span>
            </div>
            <div>
              <span className="block text-zinc-500 dark:text-zinc-400">
                Findings
              </span>
              <span className="font-mono font-semibold text-zinc-900 dark:text-zinc-100">
                {envelope.receipt.run.findings_count}
              </span>
            </div>
            {(envelope.receipt.run.branch_name || envelope.receipt.run.commit_sha) && (
              <div className="col-span-2">
                <span className="block text-zinc-500 dark:text-zinc-400">
                  Git Output
                </span>
                <div className="flex items-center gap-2 flex-wrap font-mono font-semibold text-zinc-900 dark:text-zinc-100">
                  {envelope.receipt.run.branch_name && (
                    <span>{envelope.receipt.run.branch_name}</span>
                  )}
                  {envelope.receipt.run.commit_sha && (
                    <code className="px-1.5 py-0.5 rounded bg-zinc-100 dark:bg-zinc-800 text-xs">
                      {envelope.receipt.run.commit_sha.slice(0, 12)}
                    </code>
                  )}
                  {safeExternalUrl(envelope.receipt.run.pull_request_url) && (
                    <a
                      href={safeExternalUrl(envelope.receipt.run.pull_request_url)!}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="inline-flex items-center gap-1 text-teal-600 dark:text-teal-400 hover:underline"
                    >
                      <span>PR</span>
                      <ExternalLink size={11} />
                    </a>
                  )}
                </div>
              </div>
            )}
          </div>

          {/* Offline CLI Verification Command */}
          <div className="flex flex-col gap-1.5 p-3.5 rounded-xl bg-zinc-50 dark:bg-zinc-950/60 border border-zinc-200 dark:border-zinc-800">
            <div className="flex items-center justify-between gap-2">
              <span className="inline-flex items-center gap-1.5 text-xs font-bold text-zinc-700 dark:text-zinc-200">
                <Terminal size={13} className="text-teal-600 dark:text-teal-400" />
                <span>Independent CLI Verification</span>
              </span>
              <button
                type="button"
                onClick={() => void handleCopyVerifyCommand()}
                className="inline-flex items-center gap-1 text-xs font-semibold text-teal-600 dark:text-teal-400 hover:underline cursor-pointer"
              >
                {copiedVerifyCmd ? <Check size={11} /> : <Copy size={11} />}
                <span>{copiedVerifyCmd ? 'Copied!' : 'Copy command'}</span>
              </button>
            </div>
            <code className="px-2.5 py-2 rounded-lg bg-zinc-900 text-zinc-100 font-mono text-xs overflow-x-auto">
              {verifyCommand}
            </code>
          </div>

          {/* Actions */}
          <div className="flex items-center justify-end gap-2 pt-2 border-t border-zinc-200 dark:border-zinc-800">
            <button
              type="button"
              onClick={() => void handleCopyJson()}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-zinc-100 hover:bg-zinc-200/80 dark:bg-zinc-800 dark:hover:bg-zinc-700/80 text-zinc-800 dark:text-zinc-200 font-semibold transition cursor-pointer"
            >
              {copied ? (
                <>
                  <Check size={13} className="text-emerald-500" />
                  <span>Copied JSON</span>
                </>
              ) : (
                <>
                  <Copy size={13} />
                  <span>Copy JSON</span>
                </>
              )}
            </button>
            <button
              type="button"
              onClick={handleDownloadJson}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-teal-600 hover:bg-teal-500 text-white font-semibold transition cursor-pointer"
            >
              <Download size={13} />
              <span>Download Receipt</span>
            </button>
          </div>
        </div>
      )}
    </Modal>
  )
}

