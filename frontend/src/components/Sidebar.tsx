import { Heart, MessageSquare, Moon, Plus, Settings, Store, Sun, Trash2, X } from 'lucide-react'
import type { ComponentType } from 'react'
import { useStore, type View } from '../lib/store'
import { useT } from '../lib/useT'
import { Logo, Wordmark } from './Brand'

export const isDark = () => {
  const attr = document.documentElement.getAttribute('data-theme')
  return attr ? attr === 'dark' : matchMedia('(prefers-color-scheme: dark)').matches
}
const item = 'flex min-h-11 w-full items-center gap-3 rounded-xl px-3 text-left text-[15px] transition hover:bg-side-hover'

export function Sidebar({ onClose }: { onClose?: () => void }) {
  const { t, lang } = useT()
  const s = useStore()
  const dark = s.theme === 'dark' || (s.theme === 'system' && isDark())
  const nav = (view: View, Icon: ComponentType<{ size?: number; className?: string }>, label: string, badge?: number) => (
    <button type="button" onClick={() => s.go(view)} aria-current={s.view === view ? 'page' : undefined} className={`${item} ${s.view === view ? 'bg-side-hover font-medium' : ''}`}><Icon size={18} className="shrink-0 opacity-80" />{label}{!!badge && <span className="tnum ml-auto text-[13px] opacity-75">{badge}</span>}</button>
  )
  return (
    <nav className="flex h-full flex-col bg-side px-3 pb-[max(12px,env(safe-area-inset-bottom))] text-[#EAF2EC]" aria-label={t('menu')}>
      <div className="flex min-h-16 items-center gap-2.5 px-2"><Logo /><Wordmark />{onClose && <button type="button" onClick={onClose} aria-label={t('close')} className="ml-auto grid size-11 place-items-center rounded-xl hover:bg-side-hover"><X size={20} /></button>}</div>
      <button type="button" onClick={s.createChat} className="mb-3 flex min-h-11 items-center justify-center gap-2 rounded-xl bg-accent font-medium text-[#241102] transition hover:brightness-105 active:scale-[.98]"><Plus size={18} />{t('newChat')}</button>
      {nav('restaurants', Store, t('restaurants'), 8)}
      {nav('favorites', Heart, t('favorites'), s.favorites.length)}
      <button type="button" className={item} onClick={() => s.setPanel('settings')}><Settings size={18} className="shrink-0 opacity-80" />{t('settings')}</button>
      <h2 className="mt-4 px-3 pb-1 font-sans text-[13px] opacity-70">{t('history')}</h2>
      <ul className="no-bar min-h-0 flex-1 overflow-y-auto" data-testid="history">
        {s.chats.map((c) => (
          <li key={c.id} className="group relative">
            <button type="button" onClick={() => s.openChat(c.id)} aria-current={c.id === s.current && s.view === 'chat' ? 'true' : undefined} className={`${item} pr-11 ${c.id === s.current && s.view === 'chat' ? 'bg-side-hover' : ''}`}><MessageSquare size={16} className="shrink-0 opacity-60" /><span className="truncate">{c.title || t('newChat')}</span></button>
            {(c.title || s.chats.length > 1) && <button type="button" aria-label={`${t('deleteChat')}: ${c.title || t('newChat')}`} onClick={() => s.removeChat(c.id)} className="absolute right-0 top-0 grid size-11 place-items-center rounded-xl opacity-60 hover:opacity-100"><Trash2 size={15} /></button>}
          </li>
        ))}
      </ul>
      <div className="mt-2 flex items-center gap-2 border-t border-white/10 pt-3">
        <div className="grid flex-1 grid-cols-2 rounded-xl bg-black/20 p-1" role="radiogroup" aria-label={t('language')}>
          {(['ru', 'kk'] as const).map((l) => <button key={l} type="button" role="radio" aria-checked={lang === l} onClick={() => s.setLang(l)} className={`min-h-9 rounded-lg text-sm font-medium transition ${lang === l ? 'bg-[#F7F3E8] text-[#14211B]' : 'opacity-80 hover:opacity-100'}`}>{l === 'ru' ? 'Рус' : 'Қаз'}</button>)}
        </div>
        <button type="button" onClick={() => s.setTheme(dark ? 'light' : 'dark')} aria-label={`${t('theme')}: ${t(dark ? 'light' : 'dark')}`} title={t('theme')} className="grid size-11 place-items-center rounded-xl bg-black/20 hover:bg-side-hover" data-testid="theme">{dark ? <Sun size={18} /> : <Moon size={18} />}</button>
      </div>
    </nav>
  )
}
