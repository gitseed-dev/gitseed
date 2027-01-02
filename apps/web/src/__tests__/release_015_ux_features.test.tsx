import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import React from 'react'
import { SpendTrendCard } from '../components/common/SpendTrendCard'
import { NewSessionMenu } from '../components/details/project/NewSessionMenu'
import {
  ProjectAvatar,
  resolveProjectAvatarColor,
} from '../components/common/ProjectAvatar'
import { ProjectSettingsTab } from '../components/details/project/ProjectSettingsTab'
import { extractLiveRunActivity } from '../components/details/seed/banner/liveRunActivity'
import { SeedMetadataSidebar } from '../components/details/seed/SeedMetadataSidebar'
import { SidebarFooter } from '../components/layout/SidebarFooter'
import { humanizeRepoName, ProjectModalForm } from '../components/modals/ProjectModal'
import { AuthProvider } from '../context/AuthContext'
import { DataProvider } from '../context/DataContext'
import { SessionDockProvider } from '../context/SessionDockContext'
import {
  buildCustomRunnerDockerfile,
  buildPresetSandboxPatch,
  inferStackPresetFromConfig,
  STACK_PRESETS,
} from '../constants/sandboxPresets'
import { DEFAULT_APP_VERSION } from '../utils/format'
import { summarizeSpendBreakdown } from '../utils/spend'
import { OverviewView } from '../views/OverviewView'
import {
  mockProjects,
  mockRepos,
  mockRuns,
  mockSeeds,
  mockUser,
  renderWithProviders,
  setupTestDom,
} from './setup'
import type { Run, Seed } from '../types'

setupTestDom()

describe('GitSeed 0.1.5 Overview CTA, Spend Semantics & Environment Presets', () => {
  it('renders 1-click primary New seed CTA and secondary New session menu on Overview', () => {
    const overviewHtml = renderWithProviders(
      <AuthProvider initialUser={mockUser}>
        <DataProvider>
          <SessionDockProvider>
            <OverviewView />
          </SessionDockProvider>
        </DataProvider>
      </AuthProvider>
    )
    assert.ok(
      overviewHtml.includes('data-testid="overview-create-seed-btn"'),
      'Expected primary New seed button in Overview header'
    )
    assert.ok(overviewHtml.includes('New seed'))
    assert.ok(overviewHtml.includes('New session'))

    const sessionMenuHtml = renderWithProviders(
      <NewSessionMenu
        onChoose={() => {}}
        onNewRoutine={() => {}}
        tone="secondary"
      />
    )
    assert.ok(
      sessionMenuHtml.includes('New session'),
      'Expected secondary menu without onNewSeed to default label to New session'
    )
  })

  it('separates billed API spend from Personal Mode subscription API-equivalent estimates', () => {
    const subSeed: Seed = {
      ...mockSeeds[0],
      id: 'sed_sub_1',
      spent: '34.50',
      budget_cap: '25.00',
    }
    const billedSeed: Seed = {
      ...mockSeeds[1],
      id: 'sed_billed_1',
      spent: '4.25',
      budget_cap: '25.00',
    }
    const subRun: Run = {
      ...mockRuns[0],
      id: 'run_sub_1',
      seed_id: subSeed.id,
      cost: '34.50',
      cost_enforcement: 'estimated',
      input_tokens: 180_000,
      output_tokens: 22_000,
      output: { auth_mode: 'cli_oauth', cost_enforcement: 'estimated' },
    }
    const billedRun: Run = {
      ...mockRuns[0],
      id: 'run_billed_1',
      seed_id: billedSeed.id,
      cost: '4.25',
      cost_enforcement: 'enforced',
      input_tokens: 40_000,
      output_tokens: 8_000,
      output: { auth_mode: 'api_key', cost_enforcement: 'enforced' },
    }

    // 1. Pure subscription breakdown: $0 billed, $34.50 estimated subscription API-equivalent
    const pureSub = summarizeSpendBreakdown({
      runs: [subRun],
      seeds: [subSeed],
      projectEnforcement: 'estimated',
    })
    assert.equal(pureSub.billedSpend, 0)
    assert.equal(pureSub.estimatedSubSpend, 34.5)

    const pureSubHtml = renderWithProviders(
      <SpendTrendCard
        seeds={[subSeed]}
        runs={[subRun]}
        monthlyBudgetUsd={20}
        projectEnforcement="estimated"
      />
    )
    assert.ok(pureSubHtml.includes('$0.00 billed'))
    assert.ok(pureSubHtml.includes('~$34.50 est. API-equiv. (Sub)'))
    assert.ok(
      pureSubHtml.includes('0% consumed'),
      'Subscription API-equivalent usage must not consume the metered monthly API budget bar'
    )

    // 2. Mixed metered + subscription breakdown
    const mixed = summarizeSpendBreakdown({
      runs: [subRun, billedRun],
      seeds: [subSeed, billedSeed],
    })
    assert.equal(mixed.billedSpend, 4.25)
    assert.equal(mixed.estimatedSubSpend, 34.5)

    const mixedHtml = renderWithProviders(
      <SpendTrendCard
        seeds={[subSeed, billedSeed]}
        runs={[subRun, billedRun]}
        monthlyBudgetUsd={20}
      />
    )
    assert.ok(mixedHtml.includes('$4.25 billed'))
    assert.ok(mixedHtml.includes('+ ~$34.50 sub est.'))
    assert.ok(mixedHtml.includes('21% consumed'))

    // 3. SeedMetadataSidebar displays Est. API-Equiv. and Sub · Est. without cash cap ceiling
    const sidebarHtml = renderWithProviders(
      <SeedMetadataSidebar
        seed={subSeed}
        project={{ ...mockProjects[0], enforcement: 'estimated' }}
        primaryRepo={mockRepos[0]}
        runs={[subRun]}
        canContribute={true}
        autonomyNotice={null}
        onAutonomyChange={() => {}}
        resolveActorName={() => 'Admin'}
      />
    )
    assert.ok(sidebarHtml.includes('Est. API-Equiv.'))
    assert.ok(sidebarHtml.includes('Sub · Est.'))
    assert.ok(sidebarHtml.includes('~$34.50'))
  })

  it('provides curated stack presets and generates a reproducible Custom Runner Dockerfile', () => {
    assert.ok(STACK_PRESETS.some((p) => p.id === 'java-maven'))
    assert.ok(STACK_PRESETS.some((p) => p.id === 'dotnet'))
    assert.ok(STACK_PRESETS.some((p) => p.id === 'android'))
    assert.ok(STACK_PRESETS.some((p) => p.id === 'apple-ios'))

    const mavenPatch = buildPresetSandboxPatch('java-maven')
    assert.equal(mavenPatch.image, 'maven:3.9-eclipse-temurin-21')
    assert.equal(mavenPatch.test_command, 'mvn -B test')
    assert.deepEqual(mavenPatch.artifact_globs, ['**/target/*.jar', '**/target/*.war'])

    const iosPatch = buildPresetSandboxPatch('apple-ios')
    assert.deepEqual(
      iosPatch.artifact_globs,
      [],
      'Switching to a preset with no artifactGlobs must clear stale artifact_globs'
    )

    const mavenDocker = buildCustomRunnerDockerfile({
      presetId: 'java-maven',
      projectSlug: 'billing-service',
    })
    assert.ok(mavenDocker.dockerfile.includes('ENV JAVA_HOME=/usr/lib/jvm/java-21-openjdk'))
    assert.ok(!mavenDocker.dockerfile.includes('java-21-openjdk-amd64'))
    assert.equal(
      inferStackPresetFromConfig({ image: 'maven:3.9-eclipse-temurin-21' }),
      'java-maven'
    )
    assert.equal(
      inferStackPresetFromConfig({
        image: 'eclipse-temurin:21-jdk',
        run_command: './gradlew assembleDebug',
      }),
      'android'
    )

    const androidDocker = buildCustomRunnerDockerfile({
      presetId: 'android',
      projectSlug: 'mobile-app',
    })
    assert.equal(
      androidDocker.imageTag,
      `gitseed-custom/mobile-app-runner:${DEFAULT_APP_VERSION}`
    )
    assert.ok(
      androidDocker.dockerfile.includes(
        `FROM ghcr.io/gitseed-dev/runner:${DEFAULT_APP_VERSION}`
      )
    )
    assert.ok(androidDocker.dockerfile.includes('sdkmanager --licenses'))
    assert.ok(androidDocker.dockerfile.includes('USER 1000:1000'))

    const modalHtml = renderWithProviders(
      <ProjectModalForm onClose={() => {}} />
    )
    assert.ok(modalHtml.includes('data-testid="project-stack-preset-select"'))
    assert.ok(modalHtml.includes('data-testid="project-modal-advanced-toggle"'))
    assert.ok(
      modalHtml.indexOf('data-testid="project-repo-mode-local"') <
        modalHtml.indexOf('data-testid="project-modal-name-input"'),
      'Create Project modal should present Repository before Project Name'
    )
    assert.equal(humanizeRepoName('acme/billing-api'), 'Billing API')
    assert.equal(humanizeRepoName('org/my_ios_app.git'), 'My iOS App')

    const settingsHtml = renderWithProviders(
      <AuthProvider initialUser={mockUser}>
        <ProjectSettingsTab
          project={mockProjects[0]}
          repos={mockRepos}
          canManage={true}
        />
      </AuthProvider>
    )
    assert.ok(settingsHtml.includes('Project Avatar'))
    assert.ok(settingsHtml.includes('Upload image'))
    assert.ok(settingsHtml.includes('Environment &amp; Runner'))

    const envSettingsHtml = renderWithProviders(
      <AuthProvider initialUser={mockUser}>
        <ProjectSettingsTab
          project={mockProjects[0]}
          repos={mockRepos}
          canManage={true}
          initialSection="sandbox"
        />
      </AuthProvider>
    )
    assert.ok(envSettingsHtml.includes('data-testid="project-settings-stack-preset"'))
    assert.ok(envSettingsHtml.includes('data-testid="project-settings-advanced-env-toggle"'))
    assert.ok(envSettingsHtml.includes('data-testid="project-settings-auto-sleep-toggle"'))
    assert.ok(envSettingsHtml.includes('data-testid="project-settings-session-idle-minutes"'))
    assert.ok(envSettingsHtml.includes('data-testid="project-settings-auto-docs-adrs-toggle"'))
    assert.ok(envSettingsHtml.includes('data-testid="project-settings-follow-up-mode"'))

    const noIdleSettingsHtml = renderWithProviders(
      <AuthProvider initialUser={mockUser}>
        <ProjectSettingsTab
          project={{
            ...mockProjects[0],
            sandbox_config: { ...mockProjects[0].sandbox_config, session_idle_minutes: 0 },
          }}
          repos={mockRepos}
          canManage={true}
          initialSection="sandbox"
        />
      </AuthProvider>
    )
    assert.ok(noIdleSettingsHtml.includes('data-testid="project-settings-auto-sleep-toggle"'))
    assert.ok(
      !noIdleSettingsHtml.includes('data-testid="project-settings-session-idle-minutes"'),
      'Idle minutes input should be hidden when Auto-Sleep Idle Sessions is disabled (0)'
    )

    const footerExpandedHtml = renderWithProviders(
      <AuthProvider initialUser={mockUser}>
        <DataProvider>
          <SidebarFooter isCollapsed={false} />
        </DataProvider>
      </AuthProvider>
    )
    assert.ok(
      !footerExpandedHtml.includes('Connected'),
      'SidebarFooter should not render a Connected indicator when control plane is healthy'
    )
    const footerCollapsedHtml = renderWithProviders(
      <AuthProvider initialUser={mockUser}>
        <DataProvider>
          <SidebarFooter isCollapsed={true} />
        </DataProvider>
      </AuthProvider>
    )
    assert.ok(
      !footerCollapsedHtml.includes('Control Plane Status'),
      'Collapsed SidebarFooter should not render a status dot when control plane is healthy'
    )

    // ProjectAvatar renders deterministic colors, explicit overrides, and custom uploaded images
    const colorA = resolveProjectAvatarColor({ name: 'Alpha API', slug: 'alpha-api' })
    const colorB = resolveProjectAvatarColor({ name: 'Alpha API', slug: 'alpha-api' })
    assert.equal(colorA, colorB)
    assert.equal(
      resolveProjectAvatarColor({
        name: 'Alpha API',
        slug: 'alpha-api',
        sandbox_config: { avatar_color: 'violet' },
      }),
      'violet'
    )
    const imgAvatarHtml = renderWithProviders(
      <ProjectAvatar
        project={{
          name: 'Alpha API',
          slug: 'alpha-api',
          sandbox_config: {
            avatar_data_url: 'data:image/png;base64,AAAA',
          },
        }}
      />
    )
    assert.ok(imgAvatarHtml.includes('<img'))
    assert.ok(imgAvatarHtml.includes('data:image/png;base64,AAAA'))
    assert.ok(settingsHtml.includes('Project Avatar'))
    assert.ok(settingsHtml.includes('Upload image'))

    // Live run activity ticker strips ANSI codes, ignores brace-only noise, and returns latest line
    const act = extractLiveRunActivity(
      `\u001b[32mReading AGENTS.md\u001b[0m\n{\n}\n---\nRunning pytest -q tests/test_api.py\n`
    )
    assert.equal(act.latestLine, 'Running pytest -q tests/test_api.py')
    assert.deepEqual(act.tailLines, [
      'Reading AGENTS.md',
      'Running pytest -q tests/test_api.py',
    ])
    assert.equal(extractLiveRunActivity('').latestLine, null)
  })
})
