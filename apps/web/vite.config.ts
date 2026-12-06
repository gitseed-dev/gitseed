import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'
import { defineConfig } from 'vite'

const apiTarget = process.env.API_TARGET || 'http://localhost:8420'

export default defineConfig({
  plugins: [react(), tailwindcss()],
  build: {
    rolldownOptions: {
      output: {
        manualChunks(id) {
          if (!id.includes('node_modules')) return undefined
          const norm = id.replace(/\\/g, '/')
          if (
            norm.includes('/node_modules/react/') ||
            norm.includes('/node_modules/react-dom/') ||
            norm.includes('/node_modules/scheduler/')
          ) {
            return 'vendor-react'
          }
          if (
            norm.includes('/@heroui/') ||
            norm.includes('/@react-aria/') ||
            norm.includes('/@react-stately/') ||
            norm.includes('/@internationalized/') ||
            norm.includes('/framer-motion/') ||
            norm.includes('/motion-dom/') ||
            norm.includes('/motion-utils/')
          ) {
            return 'vendor-ui'
          }
          if (norm.includes('/lucide-react/')) {
            return 'vendor-icons'
          }
          if (norm.includes('/@tanstack/')) {
            return 'vendor-query'
          }
          // NOTE: Do NOT add `prismjs` / `prism-react-renderer` to `manualChunks`.
          // `src/utils/prismSetup.ts` must set `globalThis.Prism = Prism` before
          // `prismjs/components/prism-*` CJS grammars evaluate.
          if (norm.includes('/@xterm/')) {
            return 'vendor-xterm'
          }
          return undefined
        },
      },
    },
  },
  server: {
    host: '0.0.0.0',
    port: 8421,
    watch: {
      usePolling: true,
      interval: 100,
    },
    proxy: {
      '/api': {
        target: apiTarget,
        changeOrigin: true,
        ws: true,
      },
      '/healthz': {
        target: apiTarget,
        changeOrigin: true,
      },
      '/version': {
        target: apiTarget,
        changeOrigin: true,
      },
      '/docs': {
        target: apiTarget,
        changeOrigin: true,
      },
      '/redoc': {
        target: apiTarget,
        changeOrigin: true,
      },
      '/openapi.json': {
        target: apiTarget,
        changeOrigin: true,
      },
    },
  },
})
