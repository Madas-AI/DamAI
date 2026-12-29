import { type Key, tr } from './i18n'
import { useStore } from './store'

export function useT() {
  const lang = useStore((s) => s.lang)
  return { lang, t: (k: Key) => tr(lang, k) }
}
