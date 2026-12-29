/** Превью без сервера: те же файлы backend/app/core исполняются Python-интерпретатором в браузере (Pyodide). */
import { storeZip } from '../lib/zip'
import { ApiError, type Transport } from './types'

const PYODIDE = new URL('./py/', document.baseURI).href          // интерпретатор лежит рядом со страницей
const sources = import.meta.glob('../../../backend/app/core/*.py', { query: '?raw', import: 'default', eager: true }) as Record<string, string>
const data = import.meta.glob('../../../backend/data/*.json', { query: '?raw', import: 'default' }) as Record<string, () => Promise<string>>

let engine: { call_json(name: string, payload: string): string } | null = null
let boot: Promise<void> | null = null

function script(src: string): Promise<void> {
  return new Promise((ok, fail) => {
    const s = document.createElement('script')
    s.src = src
    s.onload = () => ok()
    s.onerror = () => fail(new ApiError('network'))
    document.head.append(s)
  })
}

async function start(onProgress: (share: number) => void) {
  onProgress(0.08)
  await script(`${PYODIDE}pyodide.js`)
  onProgress(0.25)
  const stdLibURL = URL.createObjectURL(storeZip(await (await fetch(`${PYODIDE}stdlib.json`)).json()))
  onProgress(0.4)
  const py = await (window as unknown as { loadPyodide(o: object): Promise<any> }).loadPyodide({ indexURL: PYODIDE, stdLibURL })
  onProgress(0.7)
  for (const dir of ['/damai', '/damai/app', '/damai/app/core', '/damai/data']) py.FS.mkdir(dir)
  py.FS.writeFile('/damai/app/__init__.py', '')
  for (const [path, text] of Object.entries(sources)) {
    const name = path.split('/').pop()!
    if (name !== 'storage.py') py.FS.writeFile(`/damai/app/core/${name}`, text)
  }
  // sqlite3 не входит в базовую сборку Pyodide, поэтому берём из storage.py только хранилище в памяти
  const storage = Object.entries(sources).find(([p]) => p.endsWith('/storage.py'))![1]
  py.FS.writeFile('/damai/app/core/storage.py', storage.replace(/^import sqlite3$/m, '').replace(/class SqliteStore:[\s\S]*$/m, ''))
  for (const [path, load] of Object.entries(data)) py.FS.writeFile(`/damai/data/${path.split('/').pop()}`, await load())
  onProgress(0.85)
  engine = await py.runPythonAsync(`
import sys
sys.path.insert(0, '/damai')
from pathlib import Path
from app.core.engine import Engine
Engine(Path('/damai/data'))
`)
  onProgress(1)
}

export const browserTransport: Transport = {
  ready(onProgress) {
    boot ??= start(onProgress).catch((e) => { console.error('damai boot', e); boot = null; throw e instanceof ApiError ? e : new ApiError('network') })
    return boot
  },
  async call<T>(name: string, payload: Record<string, unknown>): Promise<T> {
    if (!engine) throw new ApiError('network')
    await new Promise((r) => setTimeout(r, 30))                // даём интерфейсу показать индикатор
    const out = JSON.parse(engine.call_json(name, JSON.stringify(payload)))
    if (!out.ok) throw new ApiError(out.error)
    return out.data as T
  },
}
