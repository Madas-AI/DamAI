import { AnimatePresence, motion } from 'framer-motion'
import { Flame, Heart, Minus, Plus, X } from 'lucide-react'
import { type ButtonHTMLAttributes, type ReactNode, useEffect, useRef } from 'react'
import type { Dish } from '../api/types'
import { useQty, useStore } from '../lib/store'
import { useT } from '../lib/useT'

type Btn = ButtonHTMLAttributes<HTMLButtonElement> & { tone?: 'brand' | 'accent' | 'quiet' | 'ghost' | 'danger' }
const TONE = {
  brand: 'bg-brand text-white hover:bg-brand-strong', accent: 'bg-accent text-[#241102] hover:brightness-105', quiet: 'bg-raised text-ink hover:bg-line',
  ghost: 'text-muted hover:bg-raised hover:text-ink', danger: 'bg-danger-soft text-danger hover:brightness-95',
}
export function Button({ tone = 'brand', className = '', ...p }: Btn) {
  return <button type="button" {...p} className={`inline-flex min-h-11 items-center justify-center gap-2 rounded-xl px-4 text-[15px] font-medium transition active:scale-[.98] disabled:opacity-50 ${TONE[tone]} ${className}`} />
}
export function IconButton({ label, className = '', ...p }: ButtonHTMLAttributes<HTMLButtonElement> & { label: string }) {
  return <button type="button" aria-label={label} title={label} {...p} className={`grid size-11 shrink-0 place-items-center rounded-xl text-muted transition hover:bg-raised hover:text-ink active:scale-95 disabled:opacity-40 ${className}`} />
}

export function Stepper({ dish, compact = false }: { dish: { id: string; name: string }; compact?: boolean }) {
  const qty = useQty(dish.id)
  const cart = useStore((s) => s.cart)
  const { t } = useT()
  const s = compact ? 'size-9' : 'size-10'
  return (
    <div className="inline-flex items-center rounded-xl bg-raised" role="group" aria-label={dish.name}>
      <button type="button" aria-label={`${t('minus')}: ${dish.name}`} onClick={() => cart(qty > 1 ? { op: 'set', dish_id: dish.id, qty: qty - 1 } : { op: 'remove', dish_id: dish.id })} className={`grid ${s} place-items-center rounded-xl text-ink hover:bg-line`}><Minus size={16} /></button>
      <span className="tnum min-w-6 text-center text-[15px] font-semibold" aria-live="polite">{qty}</span>
      <button type="button" aria-label={`${t('plus')}: ${dish.name}`} disabled={qty >= 50} onClick={() => cart({ op: 'set', dish_id: dish.id, qty: qty + 1 })} className={`grid ${s} place-items-center rounded-xl text-ink hover:bg-line disabled:opacity-40`}><Plus size={16} /></button>
    </div>
  )
}
export function AddButton({ dish }: { dish: Dish }) {
  const qty = useQty(dish.id)
  const cart = useStore((s) => s.cart)
  const { t } = useT()
  if (qty) return <Stepper dish={dish} />
  return <Button tone="accent" className="!min-h-10 !px-3.5 text-sm" aria-label={`${t('add')}: ${dish.name}`} onClick={() => cart({ op: 'add', dish_id: dish.id, qty: 1 })}><Plus size={16} />{t('add')}</Button>
}
export function FavButton({ id, className = '' }: { id: string; className?: string }) {
  const on = useStore((s) => s.favorites.includes(id))
  const toggle = useStore((s) => s.toggleFavorite)
  const { t } = useT()
  return <IconButton label={t(on ? 'unfav' : 'fav')} aria-pressed={on} onClick={() => toggle(id)} className={className}><Heart size={18} className={on ? 'fill-accent text-accent' : ''} /></IconButton>
}
export function HeatTag({ heat, always = false }: { heat: Dish['heat']; always?: boolean }) {
  const { t } = useT()
  if (heat === 'mild') return always ? <span className="text-[13px] text-muted">{t('mild')}</span> : null
  return <span className={`inline-flex items-center gap-1 text-[13px] font-medium ${heat === 'hot' ? 'text-danger' : 'text-accent-text'}`}><Flame size={13} />{t(heat)}</span>
}

function useTrap(open: boolean, close: () => void) {
  const ref = useRef<HTMLDivElement>(null)
  const closeRef = useRef(close)
  closeRef.current = close
  useEffect(() => {
    if (!open) return
    const before = document.activeElement as HTMLElement | null
    const items = () => Array.from(ref.current?.querySelectorAll<HTMLElement>('button:not(:disabled),input,textarea,select,a[href]') ?? [])
    ref.current?.focus()
    const key = (e: KeyboardEvent) => {
      if (e.key === 'Escape') { e.stopPropagation(); closeRef.current() }
      if (e.key !== 'Tab') return
      const f = items()
      if (!f.length) return
      const i = f.indexOf(document.activeElement as HTMLElement)
      if (e.shiftKey && i <= 0) { e.preventDefault(); f[f.length - 1].focus() }
      else if (!e.shiftKey && i === f.length - 1) { e.preventDefault(); f[0].focus() }
    }
    document.addEventListener('keydown', key)
    return () => { document.removeEventListener('keydown', key); before?.focus?.() }
  }, [open])
  return ref
}
/** Выдвижная панель: слева меню, справа корзина. */
export function Drawer({ open, side, label, onClose, children }: { open: boolean; side: 'left' | 'right'; label: string; onClose: () => void; children: ReactNode }) {
  const ref = useTrap(open, onClose)
  const x = side === 'left' ? '-100%' : '100%'
  return (
    <AnimatePresence>
      {open && (
        <div className="fixed inset-0 z-40">
          <motion.div className="absolute inset-0 bg-black/45" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} onClick={onClose} />
          <motion.div ref={ref} tabIndex={-1} role="dialog" aria-modal="true" aria-label={label} initial={{ x }} animate={{ x: 0 }} exit={{ x }}
            className={`absolute inset-y-0 flex w-[min(360px,calc(100vw-44px))] flex-col shadow-pop outline-none ${side === 'left' ? 'left-0' : 'right-0'}`}>{children}</motion.div>
        </div>
      )}
    </AnimatePresence>
  )
}
export function Modal({ open, label, onClose, children }: { open: boolean; label: string; onClose: () => void; children: ReactNode }) {
  const ref = useTrap(open, onClose)
  const { t } = useT()
  return (
    <AnimatePresence>
      {open && (
        <div className="fixed inset-0 z-50 flex items-end justify-center sm:items-center sm:p-6">
          <motion.div className="absolute inset-0 bg-black/50" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} onClick={onClose} />
          <motion.div ref={ref} tabIndex={-1} role="dialog" aria-modal="true" aria-label={label} initial={{ y: 40, opacity: 0 }} animate={{ y: 0, opacity: 1 }} exit={{ y: 30, opacity: 0 }}
            className="relative max-h-[90dvh] w-full max-w-[520px] overflow-y-auto rounded-t-3xl bg-surface shadow-pop outline-none sm:rounded-3xl">
            <IconButton label={t('close')} onClick={onClose} className="absolute right-3 top-3 z-10 bg-surface/85"><X size={20} /></IconButton>
            {children}
          </motion.div>
        </div>
      )}
    </AnimatePresence>
  )
}
