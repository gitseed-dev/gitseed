import {
  Prism,
  type Token,
  type TokenInputProps,
  type TokenOutputProps,
} from 'prism-react-renderer'

// Expose Prism on globalThis BEFORE evaluating any CJS prismjs/components/prism-* grammars
;(globalThis as unknown as { Prism: typeof Prism }).Prism = Prism

let grammarsRequested = false

export function ensurePrismGrammars(): void {
  if (grammarsRequested) return
  grammarsRequested = true
  void Promise.all([
    import('prismjs/components/prism-bash'),
    import('prismjs/components/prism-csharp'),
    import('prismjs/components/prism-diff'),
    import('prismjs/components/prism-docker'),
    import('prismjs/components/prism-hcl'),
    import('prismjs/components/prism-ini'),
    import('prismjs/components/prism-java'),
    import('prismjs/components/prism-makefile'),
    import('prismjs/components/prism-ruby'),
    import('prismjs/components/prism-scss'),
    import('prismjs/components/prism-toml'),
  ]).catch(() => {
    // Fallback to built-in prism-react-renderer grammars if an optional language fails to load
  })
}

/**
 * Strips raw Prism token type classes (e.g. `tag`, `table`, `block`, `hidden`, `header`, `link`, `button`)
 * from `getTokenProps` output so they never collide with global HeroUI BEM classes (`.tag`) or Tailwind utilities.
 * `prism-react-renderer` applies all theme colors and font styles via inline `style`.
 */
export function getSafeTokenProps(
  getTokenProps: (input: TokenInputProps) => TokenOutputProps,
  token: Token
): Omit<TokenOutputProps, 'className'> {
  const { className: _rawTokenClasses, ...safeProps } = getTokenProps({ token })
  return safeProps
}

ensurePrismGrammars()

export { Prism }
