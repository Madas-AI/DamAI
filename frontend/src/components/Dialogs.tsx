import { TriangleAlert } from 'lucide-react'
import { useEffect, useState } from 'react'
import type { Dish } from '../api/types'
import { money, term } from '../lib/i18n'
import { type Theme, useStore } from '../lib/store'
import { useT } from '../lib/useT'
import { portion } from './Cards'
import { FoodArt } from './FoodArt'
import { AddButton, Button, FavButton, HeatTag, Modal } from './ui'

export function DishDialog() {
  const dish = useStore((s) => s.dish)
  const setDish = useStore((s) => s.setDish)
  const [shown, setShown] = useState<Dish | null>(dish)
  useEffect(() => { if (dish) setShown(dish) }, [dish])
  const { t, lang } = useT()
  const d = dish ?? shown
  return (
    <Modal open={!!dish} label={d?.name ?? ''} onClose={() => setDish(null)}>
      {d && (
        <div data-testid="dish-dialog">
          <FoodArt dish={d} className="h-44 w-full" />
          <div className="p-5">
            <p className="text-[13px] text-muted">{t('art')}</p>
            <div className="mt-1 flex items-start gap-2"><h2 className="min-w-0 flex-1 text-[22px] font-semibold leading-tight [overflow-wrap:anywhere]">{d.name}</h2><FavButton id={d.id} className="-mt-1.5" /></div>
            <p className="text-muted">{d.restaurant}, {d.category.toLowerCase()}</p>
            <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-sm"><HeatTag heat={d.heat} always />{d.portion && <span className="text-muted">{t('portion')}: {portion(d)}</span>}</div>
            {d.issue && <p className="mt-4 flex gap-2 rounded-xl bg-accent-soft p-3 text-sm text-accent-text"><TriangleAlert size={16} className="mt-0.5 shrink-0" /><span><b className="font-semibold">{t('issue')}.</b> {d.issue} {t('clarify')}.</span></p>}
            <h3 className="mt-4 font-sans text-sm font-semibold">{t(d.composition ? 'composition' : 'description')}</h3>
            <p className="mt-1 [overflow-wrap:anywhere]">{d.composition || d.description || t('noDesc')}</p>
            {d.allergens.length > 0 && <p className="mt-3 text-sm"><span className="text-muted">{t('mentioned')}:</span> {d.allergens.map((a) => term(lang, a)).join(', ')}</p>}
            <p className="mt-3 text-[13px] leading-snug text-muted">{t('notFull')}</p>
            <div className="mt-5 flex items-center justify-between gap-3 border-t border-line pt-4"><span className="tnum font-display text-2xl font-semibold">{money(d.price)}</span><AddButton dish={d} /></div>
          </div>
        </div>
      )}
    </Modal>
  )
}

function Segments<T extends string>({ label, value, options, onChange }: { label: string; value: T; options: [T, string][]; onChange: (v: T) => void }) {
  return (
    <div className="mt-4"><p className="mb-1.5 text-sm font-medium">{label}</p>
      <div className="flex rounded-xl bg-raised p-1" role="radiogroup" aria-label={label}>{options.map(([v, name]) => <button key={v} type="button" role="radio" aria-checked={value === v} onClick={() => onChange(v)} className={`min-h-10 flex-1 rounded-lg px-2 text-sm font-medium transition ${value === v ? 'bg-surface shadow-soft' : 'text-muted'}`}>{name}</button>)}</div>
    </div>
  )
}

export function SettingsDialog() {
  const s = useStore()
  const { t, lang } = useT()
  const [time, setTime] = useState('')
  useEffect(() => { if (s.panel === 'settings') setTime((s.session?.now ?? '').slice(0, 16)) }, [s.panel]) // eslint-disable-line
  return (
    <Modal open={s.panel === 'settings'} label={t('settings')} onClose={() => s.setPanel(null)}>
      <div className="p-5 pb-7">
        <h2 className="text-[22px] font-semibold">{t('settings')}</h2>
        <Segments label={t('language')} value={lang} options={[['ru', 'Русский'], ['kk', 'Қазақша']]} onChange={s.setLang} />
        <Segments<Theme> label={t('theme')} value={s.theme} options={[['system', t('system')], ['light', t('light')], ['dark', t('dark')]]} onChange={s.setTheme} />
        <Segments label={t('zone')} value={s.session?.zone ?? 'city'} options={[['city', t('inCity')], ['suburb', t('suburb')]]} onChange={(zone) => s.settings({ zone })} />
        <div className="mt-5 border-t border-line pt-4">
          <label htmlFor="test-time" className="text-sm font-medium">{t('testTime')}</label>
          <p className="mt-0.5 text-[13px] text-muted">{t('testTimeText')}</p>
          <div className="mt-2 flex flex-wrap gap-2"><input id="test-time" type="datetime-local" value={time} onChange={(e) => setTime(e.target.value)} className="min-h-11 min-w-0 flex-1 rounded-xl border border-line bg-bg px-3 text-base" /><Button disabled={!time} onClick={() => s.settings({ now_override: time }).then(() => s.setPanel(null))}>{t('apply')}</Button></div>
          {s.session?.now_override && <Button tone="ghost" className="mt-2 !px-2 text-sm" onClick={() => s.settings({ reset_time: true })}>{t('realTime')}</Button>}
        </div>
        <div className="mt-5 border-t border-line pt-4"><h3 className="font-sans text-sm font-semibold">{t('about')}</h3><p className="mt-1 text-sm text-muted">{t('aboutText')}</p></div>
      </div>
    </Modal>
  )
}
