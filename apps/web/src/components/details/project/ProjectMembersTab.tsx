import React, { useMemo, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import {
  AlertCircle,
  Plus,
  Search,
  Shield,
  Users,
} from 'lucide-react'
import { Button } from '@heroui/react'
import { api } from '../../../api/client'
import { queryKeys } from '../../../api/queryClient'
import { Modal } from '../../common/Modal'
import { SegmentedControl } from '../../common/SegmentedControl'
import { Tooltip } from '../../common/Tooltip'
import {
  EntityTableCard,
  EntityTableHeaderRow,
} from '../../layout/EntityPageLayout'
import { useData } from '../../../context/DataContext'
import { useTranslation } from '../../../context/I18nContext'
import {
  deriveProjectStageApprovals,
  ROLE_PRESET_LABELS,
  ROLE_PRESET_STAGES,
  STAGE_LABELS,
  STAGE_ORDER,
} from '../../../utils/users'
import type {
  Project,
  ProjectMember,
  ProjectRole,
  ProjectRolePreset,
  SeedStage,
  StagePolicy,
} from '../../../types'

const PROJECT_ROLES: ProjectRole[] = ['maintainer', 'developer', 'viewer']

function resolveMemberRoleSelectValue(member: ProjectMember): string {
  if (member.role !== 'developer') return member.role
  if (member.role_preset && member.role_preset in ROLE_PRESET_LABELS) {
    return `preset:${member.role_preset}`
  }
  if (Array.isArray(member.allowed_stages)) {
    return 'preset:custom'
  }
  return 'developer'
}

export interface ProjectMembersTabProps {
  project: Project
  members: ProjectMember[]
  effectivePolicies: StagePolicy[]
  canManage: boolean
}

export const ProjectMembersTab: React.FC<ProjectMembersTabProps> = ({
  project,
  members,
  effectivePolicies,
  canManage,
}) => {
  const queryClient = useQueryClient()
  const { users } = useData()
  const { t } = useTranslation()

  const [searchQuery, setSearchQuery] = useState('')
  const [addModalOpen, setAddModalOpen] = useState(false)
  const [selectedUserId, setSelectedUserId] = useState('')
  const [selectedRole, setSelectedRole] = useState<ProjectRole>('developer')
  const [selectedPreset, setSelectedPreset] = useState<
    ProjectRolePreset | 'default'
  >('default')
  const [selectedStages, setSelectedStages] = useState<SeedStage[] | null>(null)
  const [isAdding, setIsAdding] = useState(false)
  const [errorMessage, setErrorMessage] = useState<string | null>(null)
  const [modalError, setModalError] = useState<string | null>(null)

  const usersById = useMemo(
    () => new Map(users.map((u) => [u.id, u])),
    [users]
  )

  const memberUserIds = useMemo(
    () => new Set(members.map((m) => m.user_id)),
    [members]
  )

  const availableUsers = useMemo(
    () =>
      users.filter(
        (u) => !memberUserIds.has(u.id) && u.status !== 'suspended'
      ),
    [users, memberUserIds]
  )

  const filteredMembers = useMemo(() => {
    const q = searchQuery.trim().toLowerCase()
    if (!q) return members
    return members.filter(
      (m) =>
        m.name.toLowerCase().includes(q) ||
        m.email.toLowerCase().includes(q) ||
        (m.preferred_name && m.preferred_name.toLowerCase().includes(q)) ||
        m.role.toLowerCase().includes(q)
    )
  }, [members, searchQuery])

  const previewDerivedApprovals = useMemo(
    () =>
      deriveProjectStageApprovals(
        'active',
        selectedRole,
        effectivePolicies,
        selectedRole === 'developer' ? selectedStages : null
      ),
    [selectedRole, selectedStages, effectivePolicies]
  )

  const invalidateMembers = async () => {
    await Promise.all([
      queryClient.invalidateQueries({
        queryKey: queryKeys.projectMembers(project.id),
      }),
      queryClient.invalidateQueries({ queryKey: queryKeys.projects }),
      queryClient.invalidateQueries({ queryKey: queryKeys.activity }),
    ])
  }

  const openAddModal = () => {
    setSelectedUserId(availableUsers[0]?.id || '')
    setSelectedRole('developer')
    setSelectedPreset('default')
    setSelectedStages(null)
    setModalError(null)
    setAddModalOpen(true)
  }

  const handleSelectAddPreset = (presetVal: ProjectRolePreset | 'default') => {
    setSelectedPreset(presetVal)
    if (presetVal === 'default') {
      setSelectedStages(null)
    } else if (presetVal === 'custom') {
      setSelectedStages(
        selectedStages ?? previewDerivedApprovals.stages
      )
    } else {
      setSelectedStages([...ROLE_PRESET_STAGES[presetVal]])
    }
  }

  const handleToggleAddStage = (stage: SeedStage) => {
    const base = selectedStages ?? previewDerivedApprovals.stages
    const next = base.includes(stage)
      ? base.filter((s) => s !== stage)
      : STAGE_ORDER.filter((s) => s === stage || base.includes(s))
    setSelectedStages(next)
    setSelectedPreset('custom')
  }

  const handleAddMember = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!selectedUserId) {
      setModalError('Please select a user to add.')
      return
    }
    setIsAdding(true)
    setModalError(null)
    try {
      await api.projects.addMember(project.id, {
        user_id: selectedUserId,
        role: selectedRole,
        ...(selectedRole === 'developer' && selectedPreset !== 'default'
          ? {
              role_preset: selectedPreset,
              allowed_stages: selectedStages ?? [],
            }
          : {}),
      })
      await invalidateMembers()
      setAddModalOpen(false)
    } catch (err) {
      setModalError(
        err instanceof Error ? err.message : 'Failed to add member to project.'
      )
    } finally {
      setIsAdding(false)
    }
  }

  const handleRoleChange = async (
    member: ProjectMember,
    nextValue: string
  ) => {
    setErrorMessage(null)
    try {
      if (nextValue === '__remove__') {
        await api.projects.removeMember(project.id, member.user_id)
      } else if (nextValue.startsWith('preset:')) {
        const preset = nextValue.slice('preset:'.length) as ProjectRolePreset
        const stages =
          preset === 'custom'
            ? (member.allowed_stages ??
              deriveProjectStageApprovals(
                'active',
                'developer',
                effectivePolicies
              ).stages)
            : [...ROLE_PRESET_STAGES[preset]]
        await api.projects.updateMember(project.id, member.user_id, {
          role: 'developer',
          role_preset: preset,
          allowed_stages: stages,
        })
      } else {
        await api.projects.updateMember(project.id, member.user_id, {
          role: nextValue as ProjectRole,
          role_preset: null,
          allowed_stages: null,
        })
      }
      await invalidateMembers()
    } catch (err) {
      setErrorMessage(
        err instanceof Error
          ? err.message
          : 'Failed to update project member role.'
      )
    }
  }

  const handleToggleMemberStage = async (
    member: ProjectMember,
    stage: SeedStage,
    currentlyAllowed: SeedStage[]
  ) => {
    if (!canManage || member.role !== 'developer') return
    setErrorMessage(null)
    const nextStages = currentlyAllowed.includes(stage)
      ? currentlyAllowed.filter((s) => s !== stage)
      : STAGE_ORDER.filter((s) => s === stage || currentlyAllowed.includes(s))
    try {
      await api.projects.updateMember(project.id, member.user_id, {
        role: 'developer',
        allowed_stages: nextStages,
      })
      await invalidateMembers()
    } catch (err) {
      setErrorMessage(
        err instanceof Error
          ? err.message
          : 'Failed to update stage gate permissions.'
      )
    }
  }

  return (
    <div className="flex flex-col gap-4">
      {errorMessage && (
        <div className="p-3 rounded-xl bg-rose-500/10 border border-rose-500/30 text-xs text-rose-600 dark:text-rose-400 font-medium flex items-center gap-2">
          <AlertCircle size={15} className="shrink-0" />
          <span>{errorMessage}</span>
        </div>
      )}

      {/* Toolbar: Search + Add Member Button */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        <div className="relative flex-1 max-w-sm">
          <Search
            size={15}
            className="absolute left-3.5 top-1/2 -translate-y-1/2 text-zinc-400 pointer-events-none"
          />
          <input
            type="text"
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            placeholder="Search project members..."
            className="w-full pl-9 pr-3.5 py-2 text-xs rounded-xl bg-white dark:bg-zinc-900 border border-zinc-200 dark:border-zinc-700/80 text-zinc-900 dark:text-zinc-100 placeholder-zinc-400 focus:outline-none focus:border-teal-500 shadow-2xs"
          />
        </div>

        {canManage && (
          <Button
            type="button"
            variant="primary"
            size="sm"
            isDisabled={availableUsers.length === 0}
            onClick={openAddModal}
            className="rounded-xl font-semibold flex items-center gap-1.5 shadow-sm shadow-teal-600/20 cursor-pointer shrink-0"
          >
            <Plus size={15} />
            <span>Add Member</span>
          </Button>
        )}
      </div>

      {/* Members Table */}
      <EntityTableCard>
        <EntityTableHeaderRow>
          <th className="py-3 px-4">Member</th>
          <th className="py-3 px-4">Project Role</th>
          <th className="py-3 px-4">Can Approve Stages</th>
        </EntityTableHeaderRow>
        <tbody className="divide-y divide-zinc-200 dark:divide-zinc-700/80 text-sm">
          {filteredMembers.length === 0 ? (
            <tr>
              <td
                colSpan={3}
                className="py-10 px-4 text-center text-xs text-zinc-500 dark:text-zinc-400"
              >
                <div className="flex flex-col items-center gap-2.5">
                  <div className="w-11 h-11 rounded-2xl bg-zinc-100 dark:bg-zinc-800/80 border border-zinc-200/70 dark:border-zinc-700/60 text-zinc-400 flex items-center justify-center">
                    <Users size={20} />
                  </div>
                  <h4 className="font-heading text-sm font-bold text-zinc-900 dark:text-zinc-100">
                    {t('details.project.emptyMembers')}
                  </h4>
                </div>
              </td>
            </tr>
          ) : (
            filteredMembers.map((member) => {
              const orgUser = usersById.get(member.user_id)
              const userStatus = orgUser?.status || 'active'
              const derived = deriveProjectStageApprovals(
                userStatus,
                member.role,
                effectivePolicies,
                member.allowed_stages
              )
              const displayName = member.preferred_name
                ? `${member.name} (${member.preferred_name})`
                : member.name || member.email

              return (
                <tr
                  key={member.user_id}
                  className="hover:bg-zinc-50/70 dark:hover:bg-zinc-800/30 transition"
                >
                  <td className="py-3.5 px-4">
                    <div className="flex items-center gap-3 min-w-0">
                      <div className="w-8 h-8 rounded-xl bg-teal-500/15 border border-teal-500/30 text-teal-700 dark:text-teal-300 flex items-center justify-center font-mono font-bold text-xs uppercase shrink-0">
                        {(member.name || member.email || '?')
                          .trim()
                          .slice(0, 2)}
                      </div>
                      <div className="flex flex-col min-w-0">
                        <div className="flex items-center gap-2">
                          <span className="font-semibold text-zinc-900 dark:text-zinc-100 truncate">
                            {displayName}
                          </span>
                          {orgUser?.org_role === 'admin' && (
                            <span className="px-1.5 py-0.5 rounded-md text-xs font-bold uppercase tracking-wider bg-teal-500/10 text-teal-600 dark:text-teal-400 border border-teal-500/25">
                              Org Admin
                            </span>
                          )}
                          {userStatus === 'invited' && (
                            <span className="px-1.5 py-0.5 rounded-md text-xs font-bold uppercase tracking-wider bg-amber-500/10 text-amber-600 dark:text-amber-400 border border-amber-500/25">
                              Invited
                            </span>
                          )}
                        </div>
                        <span className="text-xs text-zinc-500 dark:text-zinc-400 font-mono truncate">
                          {member.email}
                        </span>
                      </div>
                    </div>
                  </td>

                  <td className="py-3.5 px-4">
                    <Tooltip
                      content={t('details.user.rolePickerHint')}
                      placement="top"
                    >
                      <select
                        value={resolveMemberRoleSelectValue(member)}
                        disabled={!canManage}
                        onChange={(e) =>
                          handleRoleChange(member, e.target.value)
                        }
                        aria-label={`${displayName} project role`}
                        className="bg-zinc-100 dark:bg-zinc-800 border border-zinc-200 dark:border-zinc-700/80 rounded-lg px-3 py-1.5 text-xs font-medium text-zinc-800 dark:text-zinc-200 focus:outline-none focus:ring-1 focus:ring-teal-500 cursor-pointer disabled:opacity-60 disabled:cursor-not-allowed"
                      >
                        <option value="maintainer">
                          {t('users.roles.maintainer')}
                        </option>
                        <option value="developer">
                          {t('users.roles.developer')} (Policy Default)
                        </option>
                        <optgroup label="AI-Native Role Presets">
                          <option value="preset:product_designer">
                            Product Designer (Ideate)
                          </option>
                          <option value="preset:product_architect">
                            Product Architect (Ideate · Plan)
                          </option>
                          <option value="preset:product_engineer">
                            Product Engineer (Execute · Review · Merge)
                          </option>
                          <option value="preset:feeder">
                            Pipeline Feeder (Create Seeds Only)
                          </option>
                          <option value="preset:custom">
                            Custom Stage Gates
                          </option>
                        </optgroup>
                        <option value="viewer">{t('users.roles.viewer')}</option>
                        <option value="__remove__">
                          {t('details.user.removeFromProject')}
                        </option>
                      </select>
                    </Tooltip>
                  </td>

                  <td className="py-3.5 px-4">
                    {canManage && member.role === 'developer' && userStatus === 'active' ? (
                      <div className="flex items-center gap-1 flex-wrap">
                        {STAGE_ORDER.map((stage) => {
                          const isAllowed = derived.stages.includes(stage)
                          return (
                            <button
                              key={stage}
                              type="button"
                              onClick={() =>
                                void handleToggleMemberStage(
                                  member,
                                  stage,
                                  derived.stages
                                )
                              }
                              title={`Click to ${isAllowed ? 'revoke' : 'grant'} ${STAGE_LABELS[stage]} gate approval`}
                              className={`px-2 py-0.5 rounded-md text-xs font-semibold border transition cursor-pointer ${
                                isAllowed
                                  ? 'bg-teal-500/12 text-teal-700 dark:text-teal-300 border-teal-500/30 hover:bg-teal-500/20'
                                  : 'bg-zinc-100/80 dark:bg-zinc-800/60 text-zinc-400 dark:text-zinc-500 border-zinc-200/80 dark:border-zinc-700/70 hover:text-zinc-700 dark:hover:text-zinc-300'
                              }`}
                            >
                              {STAGE_LABELS[stage]}
                            </button>
                          )
                        })}
                        {Array.isArray(member.allowed_stages) && (
                          <button
                            type="button"
                            onClick={() =>
                              void handleRoleChange(member, 'developer')
                            }
                            title="Reset to project policy defaults"
                            className="ml-1 text-xs text-zinc-400 hover:text-teal-600 dark:hover:text-teal-400 underline cursor-pointer"
                          >
                            Reset
                          </button>
                        )}
                      </div>
                    ) : derived.stageLabels.length > 0 ? (
                      <span className="text-xs text-zinc-600 dark:text-zinc-300 font-medium inline-flex items-center gap-1.5">
                        <span>{derived.stageLabels.join(' · ')}</span>
                        {derived.requiresMultiApprover && (
                          <Tooltip
                            content={t(
                              'users.canApprove.twoApprovalsSatisfied'
                            )}
                            placement="top"
                          >
                            <span className="inline-flex items-center text-zinc-500 dark:text-zinc-400">
                              <Shield size={12} />
                            </span>
                          </Tooltip>
                        )}
                      </span>
                    ) : (
                      <span className="text-xs text-zinc-400 dark:text-zinc-500">
                        {t('details.user.noApprovals')}
                      </span>
                    )}
                  </td>
                </tr>
              )
            })
          )}
        </tbody>
      </EntityTableCard>

      {/* Brief Add Member Modal */}
      <Modal
        isOpen={addModalOpen}
        onClose={() => setAddModalOpen(false)}
        title={`Add Member to ${project.name}`}
        size="lg"
      >
        <form onSubmit={handleAddMember} className="flex flex-col gap-4">
          {modalError && (
            <div className="p-3 rounded-xl bg-rose-500/10 border border-rose-500/30 text-xs text-rose-600 dark:text-rose-400 font-medium flex items-center gap-2">
              <AlertCircle size={15} className="shrink-0" />
              <span>{modalError}</span>
            </div>
          )}

          <div className="flex flex-col gap-1.5">
            <label className="text-xs font-bold uppercase tracking-wider text-zinc-500 dark:text-zinc-400">
              User *
            </label>
            <select
              value={selectedUserId}
              onChange={(e) => setSelectedUserId(e.target.value)}
              className="w-full px-3.5 py-2.5 text-sm font-medium rounded-xl bg-zinc-50 dark:bg-zinc-800/60 border border-zinc-200 dark:border-zinc-700/80 text-zinc-900 dark:text-zinc-100 focus:outline-none focus:border-teal-500 cursor-pointer"
            >
              {availableUsers.map((u) => (
                <option key={u.id} value={u.id}>
                  {u.preferred_name ? `${u.name} (${u.preferred_name})` : u.name} · {u.email}
                </option>
              ))}
            </select>
          </div>

          <div className="flex flex-col gap-1.5">
            <label className="text-xs font-bold uppercase tracking-wider text-zinc-500 dark:text-zinc-400">
              Project Role
            </label>
            <SegmentedControl<ProjectRole>
              ariaLabel="Project role"
              selectedId={selectedRole}
              onSelect={(nextRole) => {
                setSelectedRole(nextRole)
                if (nextRole !== 'developer') {
                  setSelectedPreset('default')
                  setSelectedStages(null)
                }
              }}
              className="w-full grid grid-cols-3"
              items={PROJECT_ROLES.map((r) => ({
                id: r,
                label: t(`users.roles.${r}`),
              }))}
            />

            {selectedRole === 'developer' && (
              <div className="mt-2 p-3 rounded-xl bg-zinc-50 dark:bg-zinc-800/50 border border-zinc-200/80 dark:border-zinc-700/80 flex flex-col gap-2.5">
                <div className="flex flex-col gap-1">
                  <label className="text-xs font-semibold text-zinc-700 dark:text-zinc-300">
                    Role Preset &amp; Gate Scope
                  </label>
                  <select
                    value={selectedPreset}
                    onChange={(e) =>
                      handleSelectAddPreset(
                        e.target.value as ProjectRolePreset | 'default'
                      )
                    }
                    className="w-full px-3.5 py-2 text-sm font-medium rounded-xl bg-white dark:bg-zinc-900 border border-zinc-200 dark:border-zinc-700 text-zinc-900 dark:text-zinc-100 focus:outline-none focus:border-teal-500 cursor-pointer"
                  >
                    <option value="default">
                      Policy Default (all developer-eligible gates)
                    </option>
                    <option value="product_designer">
                      Product Designer (Ideate gate &amp; feed pipeline)
                    </option>
                    <option value="product_architect">
                      Product Architect (Ideate &amp; Plan gates)
                    </option>
                    <option value="product_engineer">
                      Product Engineer (Execute, Review &amp; Merge gates)
                    </option>
                    <option value="feeder">
                      Pipeline Feeder (Create seeds only · no gate approvals)
                    </option>
                    <option value="custom">Custom stage gate selection</option>
                  </select>
                </div>

                <div className="flex items-center gap-1.5 flex-wrap">
                  {STAGE_ORDER.map((stage) => {
                    const active = previewDerivedApprovals.stages.includes(stage)
                    return (
                      <button
                        key={stage}
                        type="button"
                        onClick={() => handleToggleAddStage(stage)}
                        className={`px-2.5 py-1 rounded-lg text-xs font-semibold border transition cursor-pointer ${
                          active
                            ? 'bg-teal-500/15 text-teal-700 dark:text-teal-300 border-teal-500/30'
                            : 'bg-white dark:bg-zinc-900 text-zinc-500 dark:text-zinc-400 border-zinc-200 dark:border-zinc-700'
                        }`}
                      >
                        {STAGE_LABELS[stage]}
                      </button>
                    )
                  })}
                </div>
              </div>
            )}
            <p className="text-xs text-zinc-500 dark:text-zinc-400 mt-1">
              {previewDerivedApprovals.stageLabels.length > 0 ? (
                <>
                  {t('details.user.approvesPrefix')}{' '}
                  <span className="font-medium text-zinc-800 dark:text-zinc-200">
                    {previewDerivedApprovals.stageLabels.join(' · ')}
                  </span>
                </>
              ) : (
                t('details.user.noApprovals')
              )}
            </p>
          </div>

          <div className="flex items-center justify-end gap-2.5 pt-3 border-t border-zinc-200 dark:border-zinc-700/80">
            <Button
              type="button"
              variant="secondary"
              size="md"
              onClick={() => setAddModalOpen(false)}
              isDisabled={isAdding}
              className="rounded-xl font-semibold cursor-pointer"
            >
              {t('common.cancel')}
            </Button>
            <Button
              type="submit"
              variant="primary"
              size="md"
              isDisabled={!selectedUserId || isAdding}
              className="rounded-xl font-semibold shadow-sm shadow-teal-600/20 cursor-pointer"
            >
              {isAdding ? 'Adding...' : 'Add Member'}
            </Button>
          </div>
        </form>
      </Modal>
    </div>
  )
}
