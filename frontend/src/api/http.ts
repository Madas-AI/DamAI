import { ApiError, type Transport } from './types'

const GET = new Set(['restaurants', 'menu'])

export const httpTransport: Transport = {
  async ready() {},
  async call<T>(name: string, payload: Record<string, unknown>): Promise<T> {
    const ctl = new AbortController()
    const timer = setTimeout(() => ctl.abort(), 60_000)       // бесплатный хостинг может просыпаться до минуты
    try {
      let url = `/api/${name}`
      const init: RequestInit = { signal: ctl.signal }
      if (GET.has(name)) {
        const q = new URLSearchParams()
        for (const [k, v] of Object.entries(payload)) if (v != null) q.set(k, Array.isArray(v) ? v.join(',') : String(v))
        url += `?${q}`
      } else {
        Object.assign(init, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) })
      }
      const r = await fetch(url, init)
      if (!r.ok) {
        const body = await r.json().catch(() => ({}))
        throw new ApiError(typeof body.detail === 'string' ? body.detail : `http_${r.status}`)
      }
      return (await r.json()) as T
    } catch (e) {
      throw e instanceof ApiError ? e : new ApiError('network')
    } finally {
      clearTimeout(timer)
    }
  },
}
