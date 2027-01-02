import type { ProjectSandboxConfig } from '../types'
import { DEFAULT_APP_VERSION } from '../utils/format'

export type StackPresetId =
  | 'auto'
  | 'python'
  | 'node'
  | 'java-maven'
  | 'java-gradle'
  | 'dotnet'
  | 'go'
  | 'rust'
  | 'android'
  | 'swift'
  | 'apple-ios'
  | 'custom'

export interface StackPresetDefinition {
  id: StackPresetId
  label: string
  shortLabel: string
  description: string
  image: string
  setupCommand: string
  runCommand: string
  testCommand: string
  artifactGlobs: string[]
  callout?: string
  requiresCustomRunnerToolchain?: boolean
}

export const STACK_PRESETS: readonly StackPresetDefinition[] = [
  {
    id: 'auto',
    label: 'Auto-detect from repository (Recommended)',
    shortLabel: 'Auto-detect',
    description:
      'Inspects repository manifests (.gitseed/run.json, pyproject.toml, package.json, pom.xml, build.gradle*, *.csproj/*.sln, go.mod, Cargo.toml, Package.swift).',
    image: '',
    setupCommand: '',
    runCommand: '',
    testCommand: '',
    artifactGlobs: [],
  },
  {
    id: 'python',
    label: 'Python 3.12 (uv / pytest)',
    shortLabel: 'Python 3.12',
    description: 'Python 3.12 slim environment for FastAPI, Django, CLI, and ML libraries.',
    image: 'python:3.12-slim',
    setupCommand: '',
    runCommand: 'python -m pytest -q',
    testCommand: 'pytest -q',
    artifactGlobs: ['dist/*.whl', 'dist/*.tar.gz'],
  },
  {
    id: 'node',
    label: 'Node.js 22 & TypeScript (npm / pnpm)',
    shortLabel: 'Node.js 22',
    description: 'Node.js 22 Bookworm environment for React, Next.js, Vite, and TypeScript apps.',
    image: 'node:22-bookworm-slim',
    setupCommand: '',
    runCommand: 'npm run build',
    testCommand: 'npm test',
    artifactGlobs: ['dist/**/*', 'build/**/*'],
  },
  {
    id: 'java-maven',
    label: 'Java 21 (Maven)',
    shortLabel: 'Java 21 · Maven',
    description: 'Eclipse Temurin JDK 21 + Apache Maven 3.9 for Spring Boot and JVM services.',
    image: 'maven:3.9-eclipse-temurin-21',
    setupCommand: '',
    runCommand: 'mvn -B package -DskipTests',
    testCommand: 'mvn -B test',
    artifactGlobs: ['**/target/*.jar', '**/target/*.war'],
    requiresCustomRunnerToolchain: true,
  },
  {
    id: 'java-gradle',
    label: 'Java / Kotlin 21 (Gradle)',
    shortLabel: 'JDK 21 · Gradle',
    description: 'Eclipse Temurin JDK 21 for Gradle-based Java and Kotlin backend projects.',
    image: 'eclipse-temurin:21-jdk',
    setupCommand: '',
    runCommand: './gradlew build -x test',
    testCommand: './gradlew test',
    artifactGlobs: ['**/build/libs/*.jar'],
    requiresCustomRunnerToolchain: true,
  },
  {
    id: 'dotnet',
    label: '.NET 9 SDK (C# / F#)',
    shortLabel: '.NET 9 SDK',
    description: 'Official Microsoft .NET 9 SDK image for ASP.NET Core, libraries, and xUnit/NUnit.',
    image: 'mcr.microsoft.com/dotnet/sdk:9.0',
    setupCommand: '',
    runCommand: 'dotnet build',
    testCommand: 'dotnet test',
    artifactGlobs: ['**/bin/Release/**/*.dll', '**/bin/Release/**/*.nupkg'],
    requiresCustomRunnerToolchain: true,
  },
  {
    id: 'go',
    label: 'Go 1.23',
    shortLabel: 'Go 1.23',
    description: 'Go 1.23 toolchain for Go services, CLIs, and module workspaces.',
    image: 'golang:1.23-alpine',
    setupCommand: '',
    runCommand: 'go build ./...',
    testCommand: 'go test ./...',
    artifactGlobs: ['bin/*'],
    requiresCustomRunnerToolchain: true,
  },
  {
    id: 'rust',
    label: 'Rust 1.82 (Cargo)',
    shortLabel: 'Rust 1.82',
    description: 'Rust 1.82 Cargo toolchain for systems, CLI, and WebAssembly crates.',
    image: 'rust:1.82-slim',
    setupCommand: '',
    runCommand: 'cargo build --release',
    testCommand: 'cargo test',
    artifactGlobs: ['target/release/*'],
    requiresCustomRunnerToolchain: true,
  },
  {
    id: 'android',
    label: 'Android (JDK 21 + Android SDK)',
    shortLabel: 'Android · JDK 21',
    description: 'Android Gradle projects requiring JDK 21 plus Android SDK command-line tools.',
    image: 'eclipse-temurin:21-jdk',
    setupCommand: '',
    runCommand: './gradlew assembleDebug',
    testCommand: './gradlew testDebugUnitTest',
    artifactGlobs: ['**/*.apk', '**/*.aab'],
    requiresCustomRunnerToolchain: true,
    callout:
      'Gradle detection alone does not bundle the Android SDK (~2–4 GB) or accepted Google SDK licenses. Use the Custom Runner Dockerfile generator in Project Settings to build a reproducible runner image with cmdline-tools and accepted licenses.',
  },
  {
    id: 'swift',
    label: 'Swift 6.0 (Linux / SwiftPM)',
    shortLabel: 'Swift 6.0',
    description: 'Swift 6.0 Linux toolchain for server-side Swift and cross-platform SwiftPM packages.',
    image: 'swift:6.0-jammy',
    setupCommand: '',
    runCommand: 'swift build',
    testCommand: 'swift test',
    artifactGlobs: ['.build/release/*'],
    requiresCustomRunnerToolchain: true,
  },
  {
    id: 'apple-ios',
    label: 'Apple iOS / macOS (Xcode Advisory)',
    shortLabel: 'Apple / Xcode',
    description: 'Swift source editing & SwiftPM package tests on Linux; Xcode builds require macOS CI.',
    image: 'swift:6.0-jammy',
    setupCommand: '',
    runCommand: 'swift build',
    testCommand: 'swift test',
    artifactGlobs: [],
    callout:
      'Apple iOS/macOS app builds (xcodebuild, UIKit/SwiftUI, and iOS Simulator) require macOS + Xcode and cannot compile inside Linux Docker containers. Agents can author Swift/Xcode code and test pure SwiftPM logic packages; verify full Xcode builds via external macOS CI webhooks.',
  },
  {
    id: 'custom',
    label: 'Custom Container Image & Commands',
    shortLabel: 'Custom',
    description: 'Specify your own OCI container image and build/test commands.',
    image: '',
    setupCommand: '',
    runCommand: '',
    testCommand: '',
    artifactGlobs: [],
  },
] as const

export function getStackPreset(id: string | null | undefined): StackPresetDefinition {
  const cleaned = (id || 'auto').trim().toLowerCase()
  return STACK_PRESETS.find((p) => p.id === cleaned) || STACK_PRESETS[0]
}

export function inferStackPresetFromConfig(
  cfg?: ProjectSandboxConfig | null
): StackPresetId {
  if (!cfg) return 'auto'
  const explicit = (cfg.stack_preset || '').trim().toLowerCase()
  if (explicit && STACK_PRESETS.some((p) => p.id === explicit)) {
    return explicit as StackPresetId
  }
  const img = (cfg.image || '').trim()
  if (!img && !(cfg.test_command || '').trim() && !(cfg.run_command || '').trim()) {
    return 'auto'
  }
  const matched = STACK_PRESETS.find(
    (p) => p.id !== 'auto' && p.id !== 'custom' && p.id !== 'android' && p.id !== 'apple-ios' && p.image === img
  )
  if (matched) {
    if (
      img === 'eclipse-temurin:21-jdk' &&
      ((cfg.run_command || '').includes('assemble') ||
        (cfg.artifact_globs || []).some((g) => g.includes('.apk') || g.includes('.aab')))
    ) {
      return 'android'
    }
    return matched.id
  }
  return 'custom'
}

export function buildPresetSandboxPatch(presetId: StackPresetId): Record<string, unknown> {
  if (presetId === 'auto') {
    return { stack_preset: 'auto' }
  }
  const preset = getStackPreset(presetId)
  if (preset.id === 'custom') {
    return { stack_preset: 'custom' }
  }
  const patch: Record<string, unknown> = {
    stack_preset: preset.id,
  }
  if (preset.image) patch.image = preset.image
  if (preset.runCommand) patch.run_command = preset.runCommand
  if (preset.testCommand) patch.test_command = preset.testCommand
  patch.artifact_globs = [...preset.artifactGlobs]
  return patch
}

export interface GeneratedRunnerDockerfile {
  imageTag: string
  dockerfile: string
  buildCommand: string
}

export function buildCustomRunnerDockerfile(params: {
  presetId?: StackPresetId | string | null
  projectSlug?: string | null
  appVersion?: string | null
}): GeneratedRunnerDockerfile {
  const rawVer = (params.appVersion || DEFAULT_APP_VERSION).trim().replace(/^v/i, '')
  const cleanVersion =
    !rawVer || rawVer.toLowerCase() === 'dev' || rawVer.toLowerCase() === 'development'
      ? DEFAULT_APP_VERSION
      : rawVer
  const safeSlug =
    (params.projectSlug || 'project')
      .trim()
      .toLowerCase()
      .replace(/[^a-z0-9-]/g, '-')
      .replace(/-+/g, '-')
      .replace(/^-|-$/g, '') || 'project'
  const preset = getStackPreset(params.presetId)
  const suffix = preset.id === 'auto' || preset.id === 'custom' ? 'toolchain' : preset.id
  const imageTag = `gitseed-custom/${safeSlug}-runner:${cleanVersion}`

  let layerLines: string[]
  switch (preset.id) {
    case 'java-maven':
      layerLines = [
        '# Install OpenJDK 21 + Apache Maven alongside GitSeed runner supervisor & agent CLIs',
        'RUN apt-get update && apt-get install -y --no-install-recommends \\',
        '    openjdk-21-jdk-headless maven \\',
        '  && ln -sfn "$(dirname "$(dirname "$(readlink -f "$(which javac)")")")" /usr/lib/jvm/java-21-openjdk \\',
        '  && rm -rf /var/lib/apt/lists/*',
        'ENV JAVA_HOME=/usr/lib/jvm/java-21-openjdk',
      ]
      break
    case 'java-gradle':
      layerLines = [
        '# Install OpenJDK 21 for Gradle builds alongside GitSeed runner supervisor & agent CLIs',
        'RUN apt-get update && apt-get install -y --no-install-recommends \\',
        '    openjdk-21-jdk-headless unzip \\',
        '  && ln -sfn "$(dirname "$(dirname "$(readlink -f "$(which javac)")")")" /usr/lib/jvm/java-21-openjdk \\',
        '  && rm -rf /var/lib/apt/lists/*',
        'ENV JAVA_HOME=/usr/lib/jvm/java-21-openjdk',
      ]
      break
    case 'android':
      layerLines = [
        '# Install OpenJDK 21 + Android SDK Command-Line Tools (explicitly accepts Google SDK licenses)',
        'ENV ANDROID_HOME=/opt/android-sdk',
        'ENV ANDROID_SDK_ROOT=/opt/android-sdk',
        'RUN apt-get update && apt-get install -y --no-install-recommends \\',
        '    openjdk-21-jdk-headless curl unzip \\',
        '  && mkdir -p ${ANDROID_HOME}/cmdline-tools \\',
        '  && curl -fsSL https://dl.google.com/android/repository/commandlinetools-linux-11076708_latest.zip -o /tmp/cmdline-tools.zip \\',
        '  && unzip -q /tmp/cmdline-tools.zip -d ${ANDROID_HOME}/cmdline-tools \\',
        '  && mv ${ANDROID_HOME}/cmdline-tools/cmdline-tools ${ANDROID_HOME}/cmdline-tools/latest \\',
        '  && rm -f /tmp/cmdline-tools.zip \\',
        '  && yes | ${ANDROID_HOME}/cmdline-tools/latest/bin/sdkmanager --licenses >/dev/null \\',
        '  && ${ANDROID_HOME}/cmdline-tools/latest/bin/sdkmanager "platform-tools" "platforms;android-35" "build-tools;35.0.0" \\',
        '  && chown -R 1000:1000 ${ANDROID_HOME} \\',
        '  && rm -rf /var/lib/apt/lists/*',
        'ENV PATH="${ANDROID_HOME}/cmdline-tools/latest/bin:${ANDROID_HOME}/platform-tools:${PATH}"',
      ]
      break
    case 'dotnet':
      layerLines = [
        '# Install Microsoft .NET 9 SDK alongside GitSeed runner supervisor & agent CLIs',
        'RUN apt-get update && apt-get install -y --no-install-recommends curl ca-certificates libicu-dev \\',
        '  && curl -fsSL https://dot.net/v1/dotnet-install.sh -o /tmp/dotnet-install.sh \\',
        '  && bash /tmp/dotnet-install.sh --channel 9.0 --install-dir /usr/share/dotnet \\',
        '  && ln -sf /usr/share/dotnet/dotnet /usr/local/bin/dotnet \\',
        '  && rm -f /tmp/dotnet-install.sh \\',
        '  && rm -rf /var/lib/apt/lists/*',
        'ENV DOTNET_CLI_TELEMETRY_OPTOUT=1',
      ]
      break
    case 'go':
      layerLines = [
        '# Install Go toolchain alongside GitSeed runner supervisor & agent CLIs',
        'RUN apt-get update && apt-get install -y --no-install-recommends golang-go build-essential \\',
        '  && rm -rf /var/lib/apt/lists/*',
      ]
      break
    case 'rust':
      layerLines = [
        '# Install Rust / Cargo toolchain alongside GitSeed runner supervisor & agent CLIs',
        'ENV RUSTUP_HOME=/usr/local/rustup CARGO_HOME=/usr/local/cargo',
        'RUN apt-get update && apt-get install -y --no-install-recommends curl build-essential pkg-config libssl-dev \\',
        '  && curl -fsSL https://sh.rustup.rs | sh -s -- -y --default-toolchain stable --profile minimal \\',
        '  && chmod -R a+rX ${RUSTUP_HOME} ${CARGO_HOME} \\',
        '  && rm -rf /var/lib/apt/lists/*',
        'ENV PATH="/usr/local/cargo/bin:${PATH}"',
      ]
      break
    case 'swift':
    case 'apple-ios':
      layerLines = [
        '# Install system build prerequisites (note: full Xcode / iOS Simulator requires macOS CI)',
        'RUN apt-get update && apt-get install -y --no-install-recommends \\',
        '    clang libicu-dev libxml2-dev libcurl4-openssl-dev \\',
        '  && rm -rf /var/lib/apt/lists/*',
      ]
      break
    default:
      layerLines = [
        `# Add project-specific system packages (${suffix}) on top of GitSeed's runner runtime`,
        'RUN apt-get update && apt-get install -y --no-install-recommends \\',
        '    build-essential pkg-config jq \\',
        '  && rm -rf /var/lib/apt/lists/*',
      ]
      break
  }

  const dockerfile = [
    `# Reproducible GitSeed Custom Runner & Sandbox Image (${preset.shortLabel})`,
    `# Extends the official GitSeed runner so 3-phase SDLC supervisor + coding agent CLIs stay intact.`,
    `FROM ghcr.io/gitseed-dev/runner:${cleanVersion}`,
    '',
    'USER root',
    ...layerLines,
    '',
    '# Restore non-root agent runtime UID/GID enforced by GitSeed 3-phase broker',
    'USER 1000:1000',
    '',
  ].join('\n')

  const buildCommand = `docker build -t ${imageTag} -f Dockerfile.gitseed-runner .`

  return {
    imageTag,
    dockerfile,
    buildCommand,
  }
}

