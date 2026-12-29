import { AnimatePresence, motion } from 'framer-motion'
import { Clock, Eraser, Menu, ShoppingBag } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Logo, Wordmark } from './components/Brand'
import { CartPanel } from './components/Cart'
import { ChatView } from './components/Chat'
import { DishDialog, SettingsDialog } from './components/Dialogs'
import { Sidebar } from './components/Sidebar'
import { Button, Drawer, IconButton, Modal } from './components/ui'
import { FavoritesView, RestaurantsView } from './components/Views'
import { money, shortTime } from './lib/i18n'
import { useCart, useStore } from './lib/store'
import { useT } from './lib/useT'

function useWide(px: number) {
  const q = `(min-width: ${px}px)`
  const [on, set] = useState(() => matchMedia(q).matches)
  useEffect(() => { const m = matchMedia(q); const f = () => set(m.matches); m.addEventListener('change', f); return () => m.removeEventListener('change', f) }, [q])
  return on
}

function Boot() {
  const { t } = useT()
  const { boot, bootError, start } = useStore()
  return (
    <div className="flex h-full flex-col items-center justify-center gap-4 px-6 text-center">
      <Logo size={64} />
      {bootError ? <><p role="alert">{t('loadFail')}</p><Button onClick={start}>{t('tryAgain')}</Button></> : <><p className="text-muted">{t('loading')}</p><div className="h-1.5 w-56 overflow-hidden rounded-full bg-raised" role="progressbar" aria-valuenow={Math.round(boot * 100)}><div className="h-full rounded-full bg-accent transition-all duration-500" style={{ width: `${boot * 100}%` }} /></div></>}
    </div>
  )
}

export function App() {
  const { t, lang } = useT()
  const s = useStore()
  const cart = useCart()
  const wideMenu = useWide(1024)
  const wideCart = useWide(1280)
  const [confirm, setConfirm] = useState(false)
  const hasMessages = s.chats.find((c) => c.id === s.current)?.messages.length
  useEffect(() => { void s.start() }, []) // eslint-disable-line
  if (!s.session) return <Boot />
  const now = s.session.now_override ? shortTime(lang, s.session.now) : null
  return (
    <div className="flex h-dvh overflow-hidden">
      {wideMenu && <div className="w-[260px] shrink-0"><Sidebar /></div>}
      <main className="flex min-w-0 flex-1 flex-col">
        <header className="flex min-h-14 items-center gap-1 px-2 pt-[env(safe-area-inset-top)] sm:px-4">
          {!wideMenu && <><IconButton label={t('menu')} onClick={() => s.setPanel('menu')}><Menu size={22} /></IconButton><button type="button" onClick={() => s.go('chat')} className="flex min-h-11 items-center gap-2 rounded-xl px-1" aria-label="DәмAI"><Logo size={30} /><Wordmark className="max-[380px]:hidden" /></button></>}
          {now && <button type="button" onClick={() => s.setPanel('settings')} title={t('testTimeOn')} className="tnum ml-1 inline-flex min-h-9 items-center gap-1.5 truncate rounded-lg bg-accent-soft px-2.5 text-[13px] font-medium text-accent-text"><Clock size={14} className="shrink-0" />{now}</button>}
          <div className="ml-auto flex items-center gap-1">
            {s.view === 'chat' && !!hasMessages && <IconButton label={t('clear')} onClick={() => setConfirm(true)}><Eraser size={19} /></IconButton>}
            {!(wideCart && cart.count > 0) && (
              <button type="button" onClick={() => s.setPanel('cart')} aria-label={`${t('cart')}: ${cart.count}`} data-testid="cart-button" className={`relative inline-flex min-h-11 items-center gap-2 rounded-xl px-3 font-medium transition ${cart.count ? 'bg-brand text-white' : 'text-muted hover:bg-raised'}`}>
                <ShoppingBag size={19} />{cart.count > 0 && <motion.span key={cart.subtotal} initial={{ scale: 0.85 }} animate={{ scale: 1 }} className="tnum text-[15px]">{money(cart.subtotal)}</motion.span>}
              </button>
            )}
          </div>
        </header>
        {s.view === 'chat' ? <ChatView /> : s.view === 'restaurants' ? <RestaurantsView /> : <FavoritesView />}
      </main>
      <AnimatePresence initial={false}>
        {wideCart && cart.count > 0 && <motion.div initial={{ width: 0 }} animate={{ width: 344 }} exit={{ width: 0 }} className="shrink-0 overflow-hidden border-l border-line"><div className="h-full w-[343px]"><CartPanel /></div></motion.div>}
      </AnimatePresence>
      {!wideMenu && <Drawer open={s.panel === 'menu'} side="left" label={t('menu')} onClose={() => s.setPanel(null)}><Sidebar onClose={() => s.setPanel(null)} /></Drawer>}
      {!(wideCart && cart.count > 0) && <Drawer open={s.panel === 'cart'} side="right" label={t('cart')} onClose={() => s.setPanel(null)}><CartPanel onClose={() => s.setPanel(null)} /></Drawer>}
      <DishDialog />
      <SettingsDialog />
      <Modal open={confirm} label={t('clear')} onClose={() => setConfirm(false)}><div className="p-6 pr-16"><p className="font-display text-lg font-medium">{t('clearConfirm')}</p><div className="mt-5 flex gap-2"><Button tone="danger" onClick={() => { setConfirm(false); void s.clearChat() }}>{t('yes')}</Button><Button tone="quiet" onClick={() => setConfirm(false)}>{t('cancel')}</Button></div></div></Modal>
    </div>
  )
}
