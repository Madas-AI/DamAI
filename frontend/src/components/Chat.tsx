import { motion } from 'framer-motion'
import { ArrowUp, Check, Copy, RotateCcw } from 'lucide-react'
import { type KeyboardEvent, useEffect, useLayoutEffect, useRef, useState } from 'react'
import type { Key } from '../lib/i18n'
import { type Message, useStore } from '../lib/store'
import { useT } from '../lib/useT'
import { Mascot } from './Brand'
import { Blocks } from './Cards'
import { IconButton } from './ui'

function Copier({ text }: { text: string }) {
  const { t } = useT()
  const [state, set] = useState(false)
  const copy = async () => {
    try { await navigator.clipboard.writeText(text) } catch {
      const a = document.createElement('textarea')
      a.value = text
      a.style.cssText = 'position:fixed;opacity:0'
      document.body.append(a)
      a.select()
      document.execCommand('copy')
      a.remove()
    }
    set(true)
    setTimeout(() => set(false), 1600)
  }
  return <IconButton label={t(state ? 'copied' : 'copy')} onClick={copy} className="!size-9">{state ? <Check size={16} className="text-brand-text" /> : <Copy size={16} />}</IconButton>
}

function Bubble({ m, last }: { m: Message; last: boolean }) {
  const { t } = useT()
  const send = useStore((s) => s.send)
  const busy = useStore((s) => s.busy)
  if (m.role === 'user') {
    return (
      <motion.div initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} className="flex flex-col items-end">
        <div className="max-w-[min(85%,560px)] whitespace-pre-wrap rounded-2xl rounded-br-md bg-brand px-4 py-2.5 text-white [overflow-wrap:anywhere]" data-testid="user-message">{m.text}</div>
        {m.status === 'error' && (
          <div role="alert" className="mt-1.5 flex flex-wrap items-center justify-end gap-x-3 text-sm text-danger">
            <span>{t(m.error === 'too_many_requests' ? 'failedLimit' : 'failed')}</span>
            <button type="button" onClick={() => send(m.text, m.id)} className="inline-flex min-h-10 items-center gap-1.5 font-medium underline underline-offset-4"><RotateCcw size={14} />{t('retry')}</button>
          </div>
        )}
      </motion.div>
    )
  }
  return (
    <motion.div initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} data-testid="bot-message">
      <div className="max-w-[68ch] whitespace-pre-line text-base leading-relaxed [overflow-wrap:anywhere]">{m.text}</div>
      {m.reply && <Blocks blocks={m.reply.blocks} />}
      <div className="mt-2 flex flex-wrap items-center gap-2">
        {last && m.reply?.quick.map((q) => (
          <button key={q.send} type="button" disabled={busy} onClick={() => send(q.send)} data-testid="quick"
            className="min-h-10 rounded-xl border border-brand/35 bg-surface px-3.5 text-sm font-medium text-brand-text transition hover:border-brand hover:bg-brand-soft disabled:opacity-50">{q.label}</button>
        ))}
        <Copier text={m.reply?.plain ?? m.text} />
      </div>
    </motion.div>
  )
}

const SCENARIOS: Key[] = ['s1', 's2', 's3', 's4', 's5', 's6']

function Welcome() {
  const { t } = useT()
  const send = useStore((s) => s.send)
  return (
    <div className="mx-auto flex min-h-full w-full max-w-[720px] flex-col items-center justify-center px-4 py-6 text-center">
      <Mascot className="h-auto w-[clamp(168px,34vh,264px)]" />
      <h1 className="mt-3 text-[clamp(30px,5vw,42px)] font-semibold leading-[1.08] tracking-[-0.02em]">{t('heroTitle')}</h1>
      <p className="mt-3 max-w-[52ch] text-base text-muted">{t('heroText')}</p>
      <div className="mt-6 grid w-full grid-cols-2 gap-2.5 md:grid-cols-3">
        {SCENARIOS.map((k) => <button key={k} type="button" onClick={() => send(t(k))} data-testid="scenario" className="min-h-14 rounded-2xl border border-line bg-surface px-4 py-3 text-left text-[15px] font-medium leading-snug shadow-soft transition hover:border-brand hover:bg-brand-soft">{t(k)}</button>)}
      </div>
    </div>
  )
}

function Composer() {
  const { t } = useT()
  const send = useStore((s) => s.send)
  const busy = useStore((s) => s.busy)
  const current = useStore((s) => s.current)
  const [text, setText] = useState('')
  const ref = useRef<HTMLTextAreaElement>(null)
  useLayoutEffect(() => {
    const el = ref.current
    if (!el) return
    el.style.height = 'auto'
    if (text) el.style.height = `${Math.min(el.scrollHeight, 160)}px`
  }, [text])
  useEffect(() => { if (matchMedia('(hover: hover)').matches) ref.current?.focus() }, [current])
  const submit = () => { if (text.trim() && !busy) { void send(text); setText('') } }
  const key = (e: KeyboardEvent) => { if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); submit() } }
  return (
    <form onSubmit={(e) => { e.preventDefault(); submit() }} className="mx-auto w-full max-w-[860px] px-3 pb-[max(10px,env(safe-area-inset-bottom))] pt-2 sm:px-6">
      <div className="flex items-end gap-2 rounded-2xl border border-line bg-surface p-1.5 pl-4 shadow-soft transition focus-within:border-brand">
        <textarea ref={ref} id="message" rows={1} maxLength={1000} value={text} onChange={(e) => setText(e.target.value)} onKeyDown={key} placeholder={t('placeholder')} aria-label={t('placeholder')} enterKeyHint="send"
          className="h-11 max-h-40 min-h-11 flex-1 resize-none bg-transparent py-2.5 text-base leading-6 outline-none placeholder:truncate placeholder:text-muted" />
        <button type="submit" aria-label={t('send')} disabled={!text.trim() || busy} className="grid size-11 shrink-0 place-items-center rounded-xl bg-accent text-[#241102] transition hover:brightness-105 active:scale-95 disabled:bg-raised disabled:text-muted"><ArrowUp size={20} /></button>
      </div>
      <p className="mt-1.5 hidden text-center text-[13px] text-muted sm:block">{t('hint')}. {t('prototype')}</p>
    </form>
  )
}

export function ChatView() {
  const { t } = useT()
  const messages = useStore((s) => s.chats.find((c) => c.id === s.current)?.messages ?? [])
  const current = useStore((s) => s.current)
  const busy = useStore((s) => s.busy)
  const announce = useStore((s) => s.announce)
  const box = useRef<HTMLDivElement>(null)
  const count = messages.length
  // Ответ показываем с начала: прокручиваем к последней реплике гостя, а не к самому низу длинных карточек
  useEffect(() => {
    const el = box.current
    if (!el || !count) return
    const users = el.querySelectorAll<HTMLElement>('[data-turn="user"]')
    const target = messages[count - 1].role === 'bot' ? el.querySelector<HTMLElement>('[data-turn]:last-of-type') : users[users.length - 1]
    const prev = target?.previousElementSibling as HTMLElement | null
    const anchor = messages[count - 1].role === 'bot' && prev?.dataset.turn === 'user' ? prev : target
    if (anchor) el.scrollTo({ top: anchor.offsetTop - 16, behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth' })
  }, [count, current]) // eslint-disable-line
  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div ref={box} className="relative min-h-0 flex-1 overflow-y-auto overflow-x-hidden" data-testid="scroll">
        {count === 0 ? <Welcome /> : (
          <div className="mx-auto w-full max-w-[860px] px-4 py-5 sm:px-6">
            {messages.map((m, i) => <div key={m.id} data-turn={m.role} className="pb-6"><Bubble m={m} last={i === count - 1 && !busy} /></div>)}
            {busy && <div className="flex items-center gap-2 pb-6 text-muted" role="status" data-testid="typing"><span className="flex gap-1">{[0, 1, 2].map((i) => <i key={i} className="dot size-1.5 rounded-full bg-accent" style={{ animationDelay: `${i * 0.15}s` }} />)}</span>{t('thinking')}</div>}
          </div>
        )}
      </div>
      <Composer />
      <div aria-live="polite" className="sr-only">{announce}</div>
    </div>
  )
}
