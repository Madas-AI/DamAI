import { AnimatePresence, motion } from 'framer-motion'
import { ShoppingBag, Trash2, X } from 'lucide-react'
import type { Zone } from '../api/types'
import { fromMoney, money, positions } from '../lib/i18n'
import { useCart, useStore } from '../lib/store'
import { useT } from '../lib/useT'
import { LimitRow } from './Cards'
import { FoodArt } from './FoodArt'
import { Button, IconButton, Stepper } from './ui'

export function CartPanel({ onClose }: { onClose?: () => void }) {
  const { t, lang } = useT()
  const q = useCart()
  const session = useStore((s) => s.session)
  const { cart, settings, send } = useStore.getState()
  const zone: Zone = session?.zone ?? 'city'
  const pickup = session?.method === 'pickup'
  const sug = session?.suggestion
  return (
    <aside className="flex h-full min-h-0 flex-col bg-surface" aria-label={t('cart')} data-testid="cart">
      <header className="flex min-h-16 items-center justify-between gap-2 pl-5 pr-3">
        <h2 className="font-display text-lg font-semibold">{t('cart')}{q.count > 0 && <span className="tnum ml-2 text-sm font-normal text-muted">{positions(lang, q.count)}</span>}</h2>
        <div className="flex">
          {q.count > 0 && <IconButton label={t('clearCart')} onClick={() => cart({ op: 'clear' })}><Trash2 size={18} /></IconButton>}
          {onClose && <IconButton label={t('close')} onClick={onClose}><X size={20} /></IconButton>}
        </div>
      </header>
      {q.count === 0 ? (
        <div className="flex flex-1 flex-col items-center justify-center px-8 text-center text-muted"><ShoppingBag size={32} strokeWidth={1.5} /><p className="mt-3 font-display text-base font-medium text-ink">{t('cartEmpty')}</p><p className="mt-1 text-sm">{t('cartEmptyText')}</p></div>
      ) : (
        <>
          <div className="min-h-0 flex-1 overflow-y-auto px-5 pb-4">
            {q.groups.map((g) => (
              <section key={g.restaurant} className="mb-5">
                <div className="flex items-baseline justify-between gap-3 border-b border-line pb-2"><h3 className="font-display text-[15px] font-semibold">{g.restaurant}</h3><span className="tnum text-sm text-muted">{money(g.subtotal)}</span></div>
                <ul>
                  <AnimatePresence initial={false}>
                    {g.lines.map((l) => (
                      <motion.li key={l.id} layout initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} className="border-b border-line py-3" data-testid="cart-line">
                        <div className="flex justify-between gap-3"><span className="min-w-0 text-[15px] leading-snug [overflow-wrap:anywhere]">{l.name}</span><span className="tnum shrink-0 text-[15px] font-medium">{money(l.sum)}</span></div>
                        {session?.issues?.[l.id] && <p className={`mt-1 text-[13px] leading-snug ${session.issues[l.id].level === 'conflict' ? 'font-medium text-danger' : 'text-accent-text'}`} data-testid="cart-issue">{session.issues[l.id].text}</p>}
                        <div className="mt-2 flex items-center justify-between"><Stepper dish={l} compact /><IconButton label={`${t('remove')}: ${l.name}`} className="!size-9" onClick={() => cart({ op: 'remove', dish_id: l.id })}><Trash2 size={16} /></IconButton></div>
                      </motion.li>
                    ))}
                  </AnimatePresence>
                </ul>
                {g.delivery && (
                  <div className="pt-3 text-sm" data-testid="delivery">
                    <div className="mb-1.5 flex justify-between gap-3"><span className={g.delivery.free ? 'font-medium text-brand-text' : 'text-muted'}>{t(g.delivery.free ? 'freeReached' : 'toFree')}</span>{!g.delivery.free && <span className="tnum font-medium">{money(g.delivery.gap)}</span>}</div>
                    <div className="h-1.5 overflow-hidden rounded-full bg-raised"><motion.div className={`h-full rounded-full ${g.delivery.free ? 'bg-brand' : 'bg-accent'}`} animate={{ width: `${Math.min(100, (g.subtotal / g.delivery.threshold) * 100)}%` }} initial={false} /></div>
                  </div>
                )}
              </section>
            ))}
            {sug && (
              <section className="rounded-2xl bg-accent-soft p-3.5" data-testid="suggestion">
                <p className="text-[13px] font-medium text-accent-text">{sug.reason === 'pair' ? t('suggest') : `${t('suggestFree')} ${money(sug.gap)}`}</p>
                <div className="mt-2 flex items-center gap-3"><FoodArt dish={sug.dish} className="size-12 rounded-xl" /><div className="min-w-0 flex-1 text-[15px] leading-snug"><span className="[overflow-wrap:anywhere]">{sug.dish.name}</span><br /><span className="tnum font-medium">{money(sug.dish.price)}</span></div></div>
                {sug.over > 0 && <p className="mt-2 text-[13px] text-accent-text">{t('total')} {money(sug.new_total)}, {t('overBudget')} {money(sug.over)}</p>}
                {!sug.over && sug.with_delivery && session?.limit.limit && sug.with_delivery > session.limit.limit && <p className="tnum mt-2 text-[13px] text-accent-text">{t(zone === 'suburb' ? 'withDeliverySuburb' : 'withDeliveryCity')} {fromMoney(lang, sug.with_delivery)}, {t('limit').toLowerCase()} {money(session.limit.limit)}</p>}
                <div className="mt-3 flex gap-2"><Button tone="accent" className="!min-h-10 flex-1 text-sm" onClick={() => cart({ op: 'add', dish_id: sug.dish.id, qty: 1 })}>{t('yesAdd')}</Button><Button tone="ghost" className="!min-h-10 text-sm" onClick={() => cart({ op: 'decline_suggestion' })}>{t('noThanks')}</Button></div>
              </section>
            )}
          </div>
          <footer className="border-t border-line px-5 pb-[max(16px,env(safe-area-inset-bottom))] pt-4">
            {!pickup && (
              <div className="mb-3 grid grid-cols-2 rounded-xl bg-raised p-1" role="radiogroup" aria-label={t('zone')}>
                {(['city', 'suburb'] as const).map((z) => <button key={z} type="button" role="radio" aria-checked={zone === z} onClick={() => settings({ zone: z })} className={`min-h-9 rounded-lg text-sm font-medium transition ${zone === z ? 'bg-surface shadow-soft' : 'text-muted'}`}>{t(z === 'city' ? 'inCity' : 'suburb')}</button>)}
              </div>
            )}
            <dl className="tnum grid gap-1 text-[15px]">
              <div className="flex justify-between"><dt className="text-muted">{t('dishes')}</dt><dd>{money(q.subtotal)}</dd></div>
              <div className="flex justify-between"><dt className="text-muted">{t(pickup ? 'pickup' : 'delivery')}</dt><dd>{q.delivery_from ? fromMoney(lang, q.delivery_from) : t('free')}</dd></div>
              <div className="mt-1 flex items-baseline justify-between"><dt className="font-medium">{t('prelim')}</dt><dd className="font-display text-xl font-semibold" data-testid="cart-total">{q.exact ? money(q.total_from) : fromMoney(lang, q.total_from)}</dd></div>
            </dl>
            <div className="mt-2"><LimitRow info={session?.limit} /></div>
            <p className="mt-2 text-[13px] leading-snug text-muted">{q.groups.length > 1 && `${t('separate')} `}{t('operatorNote')}</p>
            <Button tone="brand" className="mt-3 w-full" onClick={() => { onClose?.(); void send(lang === 'kk' ? 'Тапсырысты рәсімдеу' : 'Оформить заказ') }}>{t('checkout')}</Button>
          </footer>
        </>
      )}
    </aside>
  )
}
