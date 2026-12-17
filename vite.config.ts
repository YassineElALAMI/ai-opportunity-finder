import { createRequire } from 'node:module'
import { defineConfig } from 'vite'

export default defineConfig({
  server: { port: 5173 },
  optimizeDeps: {
    esbuildOptions: {
      plugins: [{
        name: 'resolve-dependency-files',
        setup(build) {
          build.onResolve({ filter: /^\.{1,2}\// }, ({ importer, path }) => {
            if (!importer || !importer.includes('node_modules')) return
            try { return { path: createRequire(importer).resolve(path) } }
            catch { return }
          })
        },
      }],
    },
  },
})