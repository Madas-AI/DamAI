import { ArrowLeft, Heart, Search } from 'lucide-react'
import { useEffect, useMemo, useState } from 'react'
import type { Dish } from '../api/types'
import { useStore } from '../lib/store'
import { useT } from '../lib/useT'
import { DishGrid, RestaurantCard } from './Cards'
import { Button, IconButton } from './ui'

const page = 'mx-auto w-full max-w-[1080px] px-4 pb-10 pt-6 sm:px-6'

export function RestaurantsView() {
  const { t } = useT()
  const list = useStore((s) => s.restaurants)
  const selected = useStore((s) => s.restaurant)
  if (selected) return <MenuView name={selected} />
  return (
    <div className="min-h-0 flex-1 overflow-y-auto"><div className={page}>
      <h1 className="mb-5 text-[28px] font-semibold leading-tight">{t('restaurants')}</h1>
      <div className="grid grid-cols-[repeat(auto-fill,minmax(min(100%,280px),1fr))] gap-3">{list.map((r) => <RestaurantCard key={r.name} r={r} />)}</div>
    </div></div>
  )
}

function MenuView({ name }: { name: string }) {
  const { t } = useT()
  const { loadMenu, go, send } = useStore.getState()
  const [items, setItems] = useState<Dish[] | null>(null)
  const [cat, setCat] = useState('')
  const [q, setQ] = useState('')
  const [limit, setLimit] = useState(24)
  useEffect(() => { setItems(null); setCat(''); setQ(''); loadMenu({ restaurant: name }).then(setItems).catch(() => setItems([])) }, [name, loadMenu])
  useEffect(() => setLimit(24), [cat, q])
  const cats = useMemo(() => [...new Set(items?.map((d) => d.category))], [items])
  const shown = items?.filter((d) => (!cat || d.category === cat) && (!q.trim() || `${d.name} ${d.description} ${d.composition}`.toLowerCase().includes(q.trim().toLowerCase())))
  return (
    <div className="min-h-0 flex-1 overflow-y-auto"><div className={page}>
      <div className="flex flex-wrap items-center gap-2"><IconButton label={t('back')} onClick={() => go('restaurants')} className="-ml-2"><ArrowLeft size={20} /></IconButton><h1 className="min-w-0 flex-1 text-[24px] font-semibold leading-tight">{name}</h1><Button onClick={() => send(t('askHereSend').replace('{r}', name))}>{t('askHere')}</Button></div>
      <label className="mt-4 flex items-center gap-2 rounded-xl border border-line bg-surface px-3 focus-within:border-brand"><Search size={18} className="text-muted" /><input id="menu-search" value={q} onChange={(e) => setQ(e.target.value)} placeholder={t('searchDish')} aria-label={t('searchDish')} className="min-h-11 flex-1 bg-transparent text-base outline-none placeholder:text-muted" /></label>
      <div className="no-bar -mx-4 mt-3 flex gap-2 overflow-x-auto px-4 sm:mx-0 sm:flex-wrap sm:px-0">{['', ...cats].map((c) => <button key={c} type="button" aria-pressed={cat === c} onClick={() => setCat(c)} className={`min-h-10 shrink-0 rounded-xl px-3.5 text-sm font-medium transition ${cat === c ? 'bg-brand text-white' : 'bg-raised hover:bg-line'}`}>{c || t('all')}</button>)}</div>
      <div className="mt-4">{!shown ? <p className="text-muted">{t('thinking')}</p> : shown.length ? <DishGrid items={shown.slice(0, limit)} showRestaurant={false} /> : <p className="py-10 text-center text-muted">{t('nothing')}</p>}</div>
      {shown && shown.length > limit && <div className="mt-5 text-center"><Button tone="quiet" onClick={() => setLimit(limit + 24)}>{t('more')}</Button></div>}
    </div></div>
  )
}

export function FavoritesView() {
  const { t } = useT()
  const ids = useStore((s) => s.favorites)
  const loadMenu = useStore((s) => s.loadMenu)
  const [items, setItems] = useState<Dish[]>([])
  const key = ids.join()
  useEffect(() => { if (key) loadMenu({ ids: key.split(',') }).then(setItems).catch(() => {}); else setItems([]) }, [key, loadMenu])
  return (
    <div className="min-h-0 flex-1 overflow-y-auto"><div className={page}>
      <h1 className="mb-5 text-[28px] font-semibold leading-tight">{t('favorites')}</h1>
      {ids.length ? <DishGrid items={items} /> : <div className="flex flex-col items-center py-16 text-center text-muted"><Heart size={32} strokeWidth={1.5} /><p className="mt-3 max-w-[32ch]">{t('favEmpty')}</p></div>}
    </div></div>
  )
}
