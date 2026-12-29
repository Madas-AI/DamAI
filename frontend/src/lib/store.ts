import { create } from 'zustand'
import { loadTransport } from '../api'
import { ApiError, type CartOp, type Dish, type Lang, type Quote, type Reply, type RestaurantInfo, type Session, type Transport, type Zone } from '../api/types'

export interface Message { id: string; role: 'user' | 'bot'; text: string; reply?: Reply; status?: 'sending' | 'error'; error?: string }
export interface Chat { id: string; title: string; messages: Message[] }
export type View = 'chat' | 'restaurants' | 'favorites'
export type Theme = 'system' | 'light' | 'dark'
type Panel = 'menu' | 'cart' | 'settings' | null

const EMPTY: Quote = { groups: [], count: 0, subtotal: 0, method: null, zone: null, delivery_from: 0, total_from: 0, exact: true }
const uid = () => Array.from(crypto.getRandomValues(new Uint8Array(12)), (b) => b.toString(16).padStart(2, '0')).join('')
const newChat = (): Chat => ({ id: `w-${uid()}`, title: '', messages: [] })

// Память браузера может быть недоступна (приватный режим, встроенный просмотр): тогда просто работаем без неё
const read = <T,>(area: 'local' | 'session', key: string, fallback: T): T => {
  try { const v = window[`${area}Storage`].getItem(key); return v ? (JSON.parse(v) as T) : fallback } catch { return fallback }
}
const write = (area: 'local' | 'session', key: string, value: unknown) => {
  try { window[`${area}Storage`].setItem(key, JSON.stringify(value)) } catch { /* без сохранения */ }
}

interface State {
  lang: Lang; theme: Theme; view: View; panel: Panel; restaurant: string | null
  chats: Chat[]; current: string; busy: boolean
  session: Session | null; restaurants: RestaurantInfo[]; favorites: string[]; dish: Dish | null
  boot: number; bootError: boolean; announce: string
  start(): Promise<void>
  send(text: string, retryId?: string): Promise<void>
  cart(op: CartOp): Promise<void>
  settings(p: { zone?: Zone; now_override?: string; reset_time?: boolean }): Promise<void>
  openChat(id: string): Promise<void>
  createChat(): void
  clearChat(): Promise<void>
  removeChat(id: string): void
  setLang(l: Lang): void
  setTheme(t: Theme): void
  go(v: View, restaurant?: string | null): void
  setPanel(p: Panel): void
  setDish(d: Dish | null): void
  toggleFavorite(id: string): void
  loadRestaurants(): Promise<void>
  loadMenu(p: { restaurant?: string; ids?: string[] }): Promise<Dish[]>
}

let api: Transport
const saved = read<{ chats: Chat[]; current: string } | null>('session', 'damai.chats', null)
const first = saved?.chats?.length ? saved : (() => { const c = newChat(); return { chats: [c], current: c.id } })()

const applyTheme = (t: Theme) => {
  if (t === 'system') document.documentElement.removeAttribute('data-theme')
  else document.documentElement.setAttribute('data-theme', t)
}

export const useStore = create<State>((set, get) => {
  const patch = (id: string, fn: (c: Chat) => Chat) => {
    set((s) => ({ chats: s.chats.map((c) => (c.id === id ? fn(c) : c)) }))
    // в браузерном превью память ядра живёт до перезагрузки, поэтому историю там не сохраняем
    if (!__BROWSER_ENGINE__) write('session', 'damai.chats', { chats: get().chats, current: get().current })
  }
  const bot = (reply: Reply): Message => ({ id: uid(), role: 'bot', text: reply.text, reply })
  const speak = (text: string) => set({ announce: text })

  return {
    lang: read<Lang>('local', 'damai.lang', 'ru'), theme: read<Theme>('local', 'damai.theme', 'system'), view: 'chat', panel: null, restaurant: null,
    chats: first.chats, current: first.current, busy: false, session: null, restaurants: [], favorites: read<string[]>('local', 'damai.favorites', []), dish: null,
    boot: 0, bootError: false, announce: '',

    async start() {
      set({ boot: 0.03, bootError: false })
      document.documentElement.lang = get().lang
      if (get().theme !== 'system') applyTheme(get().theme)
      try {
        api = await loadTransport()
        await api.ready((boot) => set({ boot }))
        const { session } = await api.call<{ session: Session }>('session', { session_id: get().current, lang: get().lang })
        set({ session, boot: 1 })
        void get().loadRestaurants()
      } catch { set({ bootError: true }) }
    },

    async send(text, retryId) {
      const clean = text.trim()
      const { current: id, busy, lang } = get()
      if (!clean || busy) return
      const msg: Message = { id: retryId ?? uid(), role: 'user', text: clean, status: 'sending' }
      set({ busy: true, view: 'chat', panel: get().panel === 'cart' && window.innerWidth >= 1100 ? 'cart' : null })
      patch(id, (c) => ({ ...c, title: c.title || clean.slice(0, 48), messages: retryId ? c.messages.map((m) => (m.id === retryId ? msg : m)) : [...c.messages, msg] }))
      try {
        const out = await api.call<{ reply: Reply; session: Session }>('chat', { session_id: id, text: clean, lang })
        patch(id, (c) => ({ ...c, messages: [...c.messages.map((m) => (m.id === msg.id ? { ...m, status: undefined } : m)), bot(out.reply)] }))
        if (get().current === id) set({ session: out.session })
        speak(out.reply.text)
      } catch (e) {
        const error = e instanceof ApiError ? e.code : 'network'
        patch(id, (c) => ({ ...c, messages: c.messages.map((m) => (m.id === msg.id ? { ...m, status: 'error', error } : m)) }))
      } finally { set({ busy: false }) }
    },

    async cart(op) {
      const { current: id, lang } = get()
      try {
        const out = await api.call<{ reply?: Reply; session: Session }>('cart', { session_id: id, lang, ...op })
        set({ session: out.session })
        if (out.reply) { patch(id, (c) => ({ ...c, messages: [...c.messages, bot(out.reply!)] })); set({ view: 'chat', dish: null, panel: get().panel === 'cart' && window.innerWidth >= 1280 ? 'cart' : null }); speak(out.reply.text) }
      } catch { speak('!') }
    },

    async settings(p) {
      const out = await api.call<{ session: Session }>('settings', { session_id: get().current, lang: get().lang, ...p })
      set({ session: out.session })
      if (p.now_override || p.reset_time) void get().loadRestaurants()
    },

    async openChat(id) {
      set({ current: id, view: 'chat', panel: null })
      if (!__BROWSER_ENGINE__) write('session', 'damai.chats', { chats: get().chats, current: id })
      try {
        const { session } = await api.call<{ session: Session }>('session', { session_id: id, lang: get().lang })
        if (get().current === id) set({ session })
      } catch { /* корзина обновится при следующем сообщении */ }
    },

    createChat() {
      const cur = get().chats.find((c) => c.id === get().current)
      if (cur && !cur.messages.length && !get().session?.cart.count) { set({ view: 'chat', panel: null }); return }
      const c = newChat()
      set((s) => ({ chats: [c, ...s.chats].slice(0, 30) }))
      void get().openChat(c.id)
    },

    async clearChat() {
      const id = get().current
      const out = await api.call<{ session: Session }>('reset', { session_id: id, lang: get().lang })
      patch(id, (c) => ({ ...c, title: '', messages: [] }))
      set({ session: out.session })
    },

    removeChat(id) {
      const rest = get().chats.filter((c) => c.id !== id)
      const chats = rest.length ? rest : [newChat()]
      set({ chats })
      if (get().current === id) void get().openChat(chats[0].id)
      else if (!__BROWSER_ENGINE__) write('session', 'damai.chats', { chats, current: get().current })
    },

    setLang(lang) {
      set({ lang })
      document.documentElement.lang = lang
      write('local', 'damai.lang', lang)
      void get().settings({}).then(() => get().loadRestaurants()).catch(() => {})
    },
    setTheme(theme) { set({ theme }); applyTheme(theme); write('local', 'damai.theme', theme) },
    go: (view, restaurant = null) => set({ view, restaurant, panel: null }),
    setPanel: (panel) => set({ panel }),
    setDish: (dish) => set({ dish }),
    toggleFavorite(id) {
      const favorites = get().favorites.includes(id) ? get().favorites.filter((x) => x !== id) : [id, ...get().favorites]
      set({ favorites })
      write('local', 'damai.favorites', favorites)
    },
    async loadRestaurants() {
      try {
        const r = await api.call<{ items: RestaurantInfo[] }>('restaurants', { session_id: get().current, lang: get().lang })
        set({ restaurants: r.items })
      } catch { /* список загрузится при следующем открытии */ }
    },
    loadMenu: async (p) => (await api.call<{ items: Dish[] }>('menu', { session_id: get().current, ...p })).items,
  }
})
export const useCart = () => useStore((s) => s.session?.cart ?? EMPTY)
export const useQty = (id: string) => useStore((s) => s.session?.cart.groups.flatMap((g) => g.lines).find((l) => l.id === id)?.qty ?? 0)
