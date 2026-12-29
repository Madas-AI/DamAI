import { httpTransport } from './http'
import type { Transport } from './types'

export const loadTransport = async (): Promise<Transport> =>
  __BROWSER_ENGINE__ ? (await import('./browser')).browserTransport : httpTransport
