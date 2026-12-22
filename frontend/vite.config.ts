import { defineConfig } from 'vite'

export default defineConfig({
  resolve: {
    alias: [
      { find: 'react-dom/client', replacement: 'preact/compat/client' },
      { find: 'react-dom/test-utils', replacement: 'preact/test-utils' },
      { find: 'react-dom', replacement: 'preact/compat' },
      { find: 'react/jsx-runtime', replacement: 'preact/jsx-runtime' },
      { find: 'react/jsx-dev-runtime', replacement: 'preact/jsx-dev-runtime' },
      { find: 'react', replacement: 'preact/compat' },
    ],
  },
  esbuild: {
    jsx: 'automatic',
    jsxImportSource: 'preact',
    legalComments: 'none',
    drop: ['console'],
  },
  build: {
    rollupOptions: {
      output: {
        manualChunks(id) {
          if (id.includes('node_modules/preact')) return 'vendor-preact'
          if (
            id.includes('/src/components/ui.tsx') ||
            id.includes('/src/components/icons.tsx') ||
            id.includes('/src/components/FilterControls.tsx') ||
            id.includes('/src/components/PaginationBar.tsx') ||
            id.includes('/src/components/StyledSelect.tsx') ||
            id.includes('/src/components/TickerAutocompleteInput.tsx') ||
            id.includes('/src/hooks/useCommon.ts') ||
            id.includes('/src/types.ts')
          ) {
            return 'ui'
          }
        },
      },
    },
  },
  server: {
    port: 5173,
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
        ws: true,
      },
    },
  },
})
