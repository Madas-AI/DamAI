import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { execFileSync } from 'node:child_process'
import { cpSync, mkdirSync } from 'node:fs'
import { defineConfig, type Plugin } from 'vite'

const PY_FILES = ['pyodide.js', 'pyodide.asm.mjs', 'pyodide.asm.wasm', 'pyodide-lock.json']
const copyPyodide = (): Plugin => ({
  name: 'copy-pyodide',
  writeBundle(options) {
    mkdirSync(`${options.dir}/py`, { recursive: true })
    for (const f of PY_FILES) cpSync(`node_modules/pyodide/${f}`, `${options.dir}/py/${f}`)
    execFileSync('python3', ['scripts/stdlib.py', 'node_modules/pyodide/python_stdlib.zip', `${options.dir}/py/stdlib.json`])
  },
})

// mode "preview": ядро Python запускается прямо в браузере (Pyodide), сервер не нужен
export default defineConfig(({ mode }) => ({
  base: mode === 'preview' ? './' : '/',
  plugins: [react(), tailwindcss(), ...(mode === 'preview' ? [copyPyodide()] : [])],
  define: { __BROWSER_ENGINE__: JSON.stringify(mode === 'preview') },
  server: { proxy: { '/api': 'http://localhost:8000' }, fs: { allow: ['..'] } },
  build: { chunkSizeWarningLimit: 3000, assetsInlineLimit: 0 },
}))
