import { Check, ClipboardCheck, Clock, MapPin, Plus, TriangleAlert } from 'lucide-react'
import { useState } from 'react'
import type { Block, Dish, LimitInfo, OrderInfo, RestaurantInfo, SetOption } from '../api/types'
import { fromMoney, money } from '../lib/i18n'
import { useStore } from '../lib/store'
import { useT } from '../lib/useT'
import { FoodArt } from './FoodArt'
import { AddButton, Button, FavButton, HeatTag } from './ui'

const portion = (d: Dish) => d.portion.replace(/(\d)\s*(гр|мл|литр)/gi, (_, n, u) => `${n}\u00a0${u === 'гр' ? 'г' : u === 'литр' ? 'л' : u}`)

export function DishCard({ dish, showRestaurant = true }: { dish: Dish; showRestaurant?: boolean }) {
  const { t } = useT()
  const open = useStore((s) => s.setDish)
  const conflict = dish.issue_level === 'conflict'
  return (
    <article className="flex flex-col overflow-hidden rounded-2xl border border-line bg-surface shadow-soft" data-testid="dish-card">
      <div className="flex gap-3 p-3">
        <button type="button" onClick={() => open(dish)} aria-label={`${t('details')}: ${dish.name}`} className="shrink-0 rounded-xl"><FoodArt dish={dish} className="size-[84px] rounded-xl" /></button>
        <div className="flex min-w-0 flex-1 flex-col">
          <div className="flex items-start gap-1">
            <button type="button" onClick={() => open(dish)} className="min-w-0 flex-1 pt-0.5 text-left font-display text-[15px] font-medium leading-snug [overflow-wrap:anywhere] hover:underline">{dish.name}</button>
            <FavButton id={dish.id} className="-mb-3 -mr-2 -mt-2" />
          </div>
          <p className="truncate text-[13px] text-muted">{showRestaurant ? `${dish.restaurant}, ${dish.category.toLowerCase()}` : dish.category}{dish.portion && ` · ${portion(dish)}`}</p>
          <HeatTag heat={dish.heat} />
          {dish.limit && <span className="mt-0.5 inline-flex items-start gap-1 text-[13px] font-medium leading-snug text-danger" data-testid="dish-limit"><TriangleAlert size={13} className="mt-0.5 shrink-0" />{dish.limit}</span>}
          {conflict && <span className="mt-0.5 inline-flex items-center gap-1 text-[13px] font-medium text-accent-text"><TriangleAlert size={13} />{t('clarify')}</span>}
        </div>
      </div>
      <p className="line-clamp-2 px-3 text-[13px] leading-snug text-muted">{dish.composition || dish.description || t('noDesc')}</p>
      <div className="mt-auto flex flex-wrap items-center justify-between gap-2 p-3">
        <span className="tnum font-display text-[17px] font-semibold">{money(dish.price)}{dish.old_price && <s className="ml-2 text-[13px] font-normal text-muted" title={t('oldPrice')}>{money(dish.old_price)}</s>}</span>
        <AddButton dish={dish} />
      </div>
    </article>
  )
}

export function DishGrid({ items, showRestaurant }: { items: Dish[]; showRestaurant?: boolean }) {
  return <div className="grid grid-cols-[repeat(auto-fill,minmax(min(100%,272px),1fr))] gap-3">{items.map((d) => <DishCard key={d.id} dish={d} showRestaurant={showRestaurant} />)}</div>
}

function SetCard({ option, number }: { option: SetOption; number: number | null }) {
  const { t, lang } = useT()
  const cart = useStore((s) => s.cart)
  const open = useStore((s) => s.setDish)
  const [done, setDone] = useState(false)
  const people = option.people ?? 1
  const fee = option.quote.delivery_from
  const zone = t(option.quote.zone === 'suburb' ? 'withDeliverySuburb' : 'withDeliveryCity')
  const full = option.with_delivery
  const overFull = option.basis === 'food' && option.budget && full && full > option.budget ? full - option.budget : 0
  return (
    <article className="flex flex-col overflow-hidden rounded-2xl border border-line bg-surface shadow-soft" data-testid="set-card">
      <header className="flex items-start justify-between gap-3 px-4 pb-2 pt-4">
        <div className="min-w-0">
          <h3 className="font-display text-base font-semibold leading-tight [overflow-wrap:anywhere]">{option.restaurants.join(' + ')}</h3>
          {option.restaurants.length === 1 && <p className="mt-0.5 text-[13px] text-muted">{option.cuisine}</p>}
        </div>
        {number && <span className="shrink-0 rounded-lg bg-raised px-2 py-1 text-[13px] text-muted">{t('variant')} {number}</span>}
      </header>
      <ul className="px-2">
        {option.lines.map((l) => (
          <li key={l.id}>
            <button type="button" onClick={() => open(l)} className="flex w-full items-center gap-3 rounded-xl p-2 text-left hover:bg-raised">
              <FoodArt dish={l} className="size-11 rounded-lg" />
              <span className="min-w-0 flex-1">
                <span className="block text-[15px] leading-snug [overflow-wrap:anywhere]">{l.name}</span>
                <span className="tnum flex flex-wrap items-center gap-x-2 text-[13px] text-muted">{l.qty > 1 && <span>{l.qty} × {money(l.price)}</span>}{l.portion && <span>{portion(l)}</span>}<HeatTag heat={l.heat} /></span>
              </span>
              <span className="tnum shrink-0 text-[15px] font-medium">{money(l.sum)}</span>
            </button>
          </li>
        ))}
      </ul>
      <div className="mx-4 mt-2 border-t border-line pt-3">
        <div className="flex items-baseline justify-between gap-3"><span className="text-muted">{t(full ? 'dishes' : 'total')}</span><span className="tnum font-display text-xl font-semibold">{money(option.total)}</span></div>
        {full != null && <div className="tnum flex items-baseline justify-between gap-3 text-[15px]" data-testid="set-full"><span className="text-muted">{zone}</span><span className="font-medium">{full === option.total ? money(full) : fromMoney(lang, full)}</span></div>}
        <div className="tnum flex flex-wrap justify-between gap-x-3 text-[13px] text-muted">
          <span>{people > 1 && `${money(Math.floor(option.total / people))} ${t('perPerson')}`}</span>
          {option.left != null && (option.left >= 0 ? <span data-testid="set-left">{t('left')} {option.basis === 'full' && !option.quote.exact && `${t('upTo')} `}{money(option.left)}{option.basis === 'food' && full ? ` ${t('beforeDelivery')}` : ''}</span> : <span className="font-medium text-danger">{t('over')} {money(-option.left)}</span>)}
        </div>
        {overFull > 0 && <p className="tnum text-[13px] font-medium text-danger" data-testid="set-over">{t('overWithDelivery')} {money(overFull)}</p>}
      </div>
      <p className="mx-4 mt-2 flex items-start gap-1.5 text-[13px] text-muted">
        <Clock size={14} className="mt-0.5 shrink-0" />
        <span>{option.service === 'now' ? t('nowOk') : option.service === 'pickup' ? t('pickupOnly') : `${t('later')}: ${option.earliest ?? ''}`}. {t('delivery')}: {fee ? fromMoney(lang, fee) : t('free')}.</span>
      </p>
      <div className="mt-auto p-4 pt-3">
        <Button tone={number && number > 1 ? 'quiet' : 'accent'} className="w-full" disabled={done} onClick={async () => { setDone(true); await cart({ op: 'add_set', lines: Object.fromEntries(option.lines.map((l) => [l.id, l.qty])) }); setTimeout(() => setDone(false), 2500) }}>
          {done ? <><Check size={18} />{t('added')}</> : <><Plus size={18} />{t('addSet')}</>}
        </Button>
      </div>
    </article>
  )
}

export function RestaurantCard({ r }: { r: RestaurantInfo }) {
  const { t } = useT()
  const go = useStore((s) => s.go)
  return (
    <button type="button" onClick={() => go('restaurants', r.name)} className="flex flex-col rounded-2xl border border-line bg-surface p-4 text-left shadow-soft transition hover:border-brand" data-testid="restaurant-card">
      <span className="flex w-full items-start justify-between gap-2">
        <span className="font-display text-base font-semibold leading-tight">{r.name}</span>
        <span className={`shrink-0 rounded-lg px-2 py-0.5 text-[13px] font-medium ${r.open ? 'bg-brand-soft text-brand-text' : 'bg-raised text-muted'}`}>{t(r.open ? 'open' : 'closed')}</span>
      </span>
      <span className="mt-1 text-sm text-muted">{r.cuisine}</span>
      <span className="mt-3 grid gap-1 text-[13px] text-muted">{r.branches.map((b) => <span key={b.address} className="flex gap-1.5"><MapPin size={14} className="mt-0.5 shrink-0" /><span>{b.address}<br /><span className="tnum text-ink">{b.opens}–{b.closes}</span></span></span>)}</span>
      {!r.delivery_now && <span className="mt-2 text-[13px] text-accent-text">{t('nearest')}: {r.earliest_delivery}</span>}
    </button>
  )
}

/** Остаток или превышение лимита: одни и те же числа в корзине, на карточке и в подтверждении. */
export function LimitRow({ info }: { info?: LimitInfo | null }) {
  const { t } = useT()
  if (!info?.limit || info.left == null) return null
  const hidden = info.basis === 'food' && info.with_delivery && info.with_delivery > info.limit ? info.with_delivery - info.limit : 0
  return (
    <div className="tnum -mt-1 grid gap-0.5 text-[13px]" data-testid="limit">
      <div className="flex justify-between gap-3 text-muted"><span className="whitespace-nowrap">{t('limit')} {money(info.limit)}</span>
        {info.left >= 0 ? <span>{t('left')} {info.basis === 'full' && !info.exact && `${t('upTo')} `}{money(info.left)}{info.basis === 'food' && ` ${t('beforeDelivery')}`}</span>
          : <span className="font-medium text-danger">{t(info.exact ? 'overBy' : 'overLeast')} {money(-info.left)}</span>}</div>
      {hidden > 0 && info.left >= 0 && <span className="font-medium text-danger">{t('overWithDelivery')} {money(hidden)}</span>}
    </div>
  )
}

function OrderCard({ order, placed }: { order: OrderInfo; placed: boolean }) {
  const { t, lang } = useT()
  const q = order.quote
  const rows: [string, string | null][] = [
    [t('address'), order.method === 'delivery' ? order.address : order.pickup_addresses.map((x) => x.address).join('; ') || null],
    [t('time'), order.time_text], [t('payment'), order.payment_text],
  ]
  return (
    <article className="max-w-[480px] overflow-hidden rounded-2xl border border-line bg-surface shadow-soft" data-testid={placed ? 'order-card' : 'summary-card'}>
      <header className={`flex items-center gap-3 px-4 py-3 ${placed ? 'bg-brand text-white' : 'bg-raised'}`}>
        <ClipboardCheck size={20} className="shrink-0" />
        <div><h3 className="font-display text-base font-semibold leading-tight">{placed ? `${t('orderNo')} ${order.number}` : t('yourOrder')}</h3>{placed && <p className="text-[13px] opacity-90">{t('orderSent')}</p>}</div>
      </header>
      <div className="tnum grid gap-3 p-4 text-[15px]">
        {q.groups.map((g) => (
          <section key={g.restaurant}>
            <h4 className="mb-1 text-sm font-semibold">{g.restaurant}</h4>
            {g.lines.map((l) => <div key={l.id} className="flex justify-between gap-3 py-0.5"><span className="min-w-0 [overflow-wrap:anywhere]">{l.name}{l.qty > 1 && ` × ${l.qty}`}</span><span className="shrink-0">{money(l.sum)}</span></div>)}
            {order.method === 'delivery' && g.delivery && <div className="flex justify-between gap-3 py-0.5 text-muted"><span>{t('delivery')}</span><span>{g.delivery.free ? t('free') : fromMoney(lang, g.delivery.fee_from)}</span></div>}
          </section>
        ))}
        <div className="flex items-baseline justify-between gap-3 border-t border-line pt-3"><span>{t('total')}</span><span className="font-display text-xl font-semibold">{q.exact ? money(q.total_from) : fromMoney(lang, q.total_from)}</span></div>
        <LimitRow info={order.limit} />
        <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">{rows.filter(([, v]) => v).map(([k, v]) => <div key={k} className="contents"><dt className="text-muted">{k}</dt><dd className="[overflow-wrap:anywhere]">{v}</dd></div>)}</dl>
        {order.notes.length > 0 && <div className="rounded-xl bg-accent-soft p-3 text-[13px] text-accent-text"><b className="font-semibold">{t('forOperator')}:</b> {order.notes.join(' ')}</div>}
      </div>
    </article>
  )
}

export function Blocks({ blocks }: { blocks: Block[] }) {
  return (
    <div className="mt-3 grid gap-3">
      {blocks.map((b, i) => {
        if (b.type === 'dishes') return b.items.length ? <DishGrid key={i} items={b.items} /> : null
        if (b.type === 'sets') return b.options.length ? <div key={i} className={`grid gap-3 ${b.options.length > 1 ? 'grid-cols-[repeat(auto-fit,minmax(min(100%,290px),1fr))]' : 'max-w-[440px]'}`}>{b.options.map((o, n) => <SetCard key={o.index} option={o} number={b.options.length > 1 ? n + 1 : null} />)}</div> : null
        if (b.type === 'restaurants') return <div key={i} className="grid grid-cols-[repeat(auto-fill,minmax(min(100%,250px),1fr))] gap-3">{b.items.map((r) => <RestaurantCard key={r.name} r={r} />)}</div>
        return <OrderCard key={i} order={b} placed={b.type === 'order'} />
      })}
    </div>
  )
}
export { portion }
