import { FormEvent, useCallback, useEffect, useRef, useState } from 'react'
import './genie.css'
import { GroupOrder } from './GroupOrder'
import { MealPrompts } from './MealPrompts'
import { VoiceInput } from './VoiceInput'
import { useReadAloud } from './useReadAloud'
import { findLanguage, savedLanguage } from './languages'

type CartLine = { dish_id: string; name: string; quantity: number; unit_price: number; subtotal: number }
type Cart = {
  quantities: Record<string, number>
  total: number
  eta_minutes: number
  restaurant_id?: string | null
  lines?: CartLine[]
}
type Order = Cart & { order_id: string; status: string }
type Profile = { city: string; diet: string; budget: number; allergens: string[]; address: string }
type Props = { profile: Profile; onProfile: () => void; onLogout: () => void }

type GenieEvent =
  | { type: 'language'; language: string }
  | { type: 'tool'; name: string; summary: string }
  | { type: 'text'; text: string }
  | { type: 'cart'; cart: Cart }
  | { type: 'preview'; preview_id: string; cart: Cart }
  | { type: 'order'; order: Order }
  | { type: 'error'; text: string }

type Msg = {
  id: number
  role: 'user' | 'genie'
  language?: string
  text: string
  tools: { name: string; summary: string }[]
  preview?: Cart
  order?: Order
  error?: boolean
}

const QUICK = [
  'Suggest spicy food under ₹300',
  'Show me rice',
  'Find a mild dinner',
  'Show my cart',
  'My usual',
  'Track order',
  'Preview order',
]

const money = (n: number) => `₹${n.toLocaleString('en-IN')}`
const label = (s: string) => s.replace(/_/g, ' ').toLowerCase().replace(/^\w/, c => c.toUpperCase())
const isObj = (v: unknown): v is Record<string, unknown> => typeof v === 'object' && v !== null

function parseEvent(line: string): GenieEvent | null {
  let v: unknown
  try { v = JSON.parse(line) } catch { return null }
  if (!isObj(v) || typeof v.type !== 'string') return null
  switch (v.type) {
    case 'language': {
      const lang = findLanguage(v.language)
      return lang && lang.code !== 'auto' ? { type: 'language', language: lang.code } : null
    }
    case 'tool': return typeof v.name === 'string' ? { type: 'tool', name: v.name, summary: String(v.summary ?? '') } : null
    case 'text': return typeof v.text === 'string' ? { type: 'text', text: v.text } : null
    case 'cart': return isObj(v.cart) ? { type: 'cart', cart: v.cart as Cart } : null
    case 'preview': return isObj(v.cart) && typeof v.preview_id === 'string' ? { type: 'preview', preview_id: v.preview_id, cart: v.cart as Cart } : null
    case 'order': return isObj(v.order) ? { type: 'order', order: v.order as Order } : null
    case 'error': return { type: 'error', text: String(v.text ?? 'Something went wrong.') }
    default: return null
  }
}

function cartLines(cart: Cart | null): CartLine[] {
  if (!cart) return []
  if (cart.lines?.length) return cart.lines.filter(l => l.quantity > 0)
  return Object.entries(cart.quantities ?? {})
    .filter(([, q]) => q > 0)
    .map(([id, q]) => ({ dish_id: id, name: id, quantity: q, unit_price: 0, subtotal: 0 }))
}

export default function Genie({ profile, onProfile, onLogout }: Props) {
  const [msgs, setMsgs] = useState<Msg[]>([])
  const [cart, setCart] = useState<Cart | null>(null)
  const [input, setInput] = useState('')
  const [language, setLanguage] = useState(savedLanguage)
  const [typed, setTyped] = useState(0)
  const [voice, setVoice] = useState<{ language?: string; edited: boolean }>()
  const [busy, setBusy] = useState(false)
  const [previewId, setPreviewId] = useState<string | null>(null)
  const [cartOpen, setCartOpen] = useState(false)
  const idRef = useRef(0)
  const previewRef = useRef<string | null>(null)
  const busyRef = useRef(false)
  const endRef = useRef<HTMLDivElement>(null)
  const aliveRef = useRef(true)
  const [tracking, setTracking] = useState('')
  const inputRef = useRef<HTMLInputElement>(null)
  const { supported: canSpeak, on: reading, toggle: toggleReading, speak, hush } = useReadAloud()

  useEffect(() => {
    if (!tracking) return
    const ctl = new AbortController()
    async function watch() {
      const res = await fetch('/api/genie/orders/' + encodeURIComponent(tracking) + '/events', {
        headers: { 'X-Twiggy-Client': 'web' }, signal: ctl.signal
      })
      if (!res.ok || !res.body) return
      const reader = res.body.pipeThrough(new TextDecoderStream()).getReader()
      let pending = ''
      for (;;) {
        const { done, value } = await reader.read()
        if (done) break
        const events = (pending + value).split('\n\n')
        pending = events.pop() ?? ''
        for (const event of events) {
          if (!event.startsWith('data: ')) continue
          const status = event.slice(6).trim()
          setMsgs(all => all.map(m => m.order?.order_id === tracking
            ? {...m, order: {...m.order, status}} : m))
        }
      }
    }
    watch().catch(() => { /* Manual tracking remains available after disconnect. */ })
    return () => ctl.abort()
  }, [tracking])

  useEffect(() => () => { aliveRef.current = false }, [])

  const loadCart = useCallback((signal?: AbortSignal) => {
    fetch('/api/cart', { credentials: 'same-origin', headers: { 'X-Twiggy-Client': 'web' }, signal })
      .then(r => (r.ok ? r.json() : null))
      .then(d => {
        if (!isObj(d)) return
        const c = isObj(d.cart) ? d.cart : d
        if (isObj(c) && isObj(c.quantities)) setCart(c as unknown as Cart)
      })
      .catch(() => {})
  }, [])
  useEffect(() => {
    const ctl = new AbortController()
    loadCart(ctl.signal)
    return () => ctl.abort()
  }, [loadCart])

  // A friend changed the shared cart, so the server has already voided any preview.
  const groupChanged = useCallback(() => {
    previewRef.current = null
    setPreviewId(null)
    loadCart()
  }, [loadCart])
  const draft = useCallback((text: string, language: string | undefined, detected: boolean) => {
    setInput(text)
    setVoice({ language: detected ? language : undefined, edited: false })
    inputRef.current?.focus()
  }, [])

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' })
  }, [msgs, busy])

  const send = useCallback(async (raw: string, detected?: string) => {
    const message = raw.trim()
    if (!message || busyRef.current) return
    busyRef.current = true
    setBusy(true)
    hush()
    let spoken = ''
    let replyLanguage = 'en'
    const messageLanguage = language.code === 'auto' ? detected : language.code
    setInput('')
    setVoice(undefined)
    setCartOpen(false)
    const pid = previewRef.current
    previewRef.current = null
    setPreviewId(null)
    const gid = ++idRef.current + 1
    idRef.current = gid
    const uid = gid - 1
    setMsgs(m => [
      ...m,
      { id: uid, role: 'user', text: message, language: messageLanguage, tools: [] },
      { id: gid, role: 'genie', text: '', tools: [] },
    ])
    const patch = (fn: (m: Msg) => Msg) => {
      if (aliveRef.current) setMsgs(all => all.map(m => (m.id === gid ? fn(m) : m)))
    }
    const handle = (ev: GenieEvent) => {
      if (!aliveRef.current) return
      switch (ev.type) {
        case 'language':
          replyLanguage = ev.language
          patch(m => ({ ...m, language: ev.language }))
          break
        case 'tool': patch(m => ({ ...m, tools: [...m.tools, { name: ev.name, summary: ev.summary }] })); break
        case 'text': spoken += ev.text; patch(m => ({ ...m, text: m.text + ev.text })); break
        case 'cart': setCart(ev.cart); break
        case 'preview':
          previewRef.current = ev.preview_id
          setPreviewId(ev.preview_id)
          setCart(ev.cart)
          patch(m => ({ ...m, preview: ev.cart }))
          break
        case 'order':
          setTracking(['DELIVERED','CANCELLED'].includes(ev.order.status) ? '' : ev.order.order_id)
          previewRef.current = null
          setPreviewId(null)
          setCart(null)
          patch(m => ({ ...m, order: ev.order }))
          break
        case 'error': patch(m => ({ ...m, error: true, text: m.text ? `${m.text}\n${ev.text}` : ev.text })); break
      }
    }
    try {
      const body: { message: string; preview_id?: string; language?: string } = { message }
      if (messageLanguage) body.language = messageLanguage
      if (pid) body.preview_id = pid
      const res = await fetch('/api/genie', {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json', 'X-Twiggy-Client': 'web' },
        body: JSON.stringify(body),
      })
      if (!res.ok || !res.body) {
        handle({ type: 'error', text: res.status === 401 ? 'Your session has expired. Please sign in again.' : `Genie is unavailable (${res.status}).` })
        return
      }
      const reader = res.body.getReader()
      const dec = new TextDecoder()
      let buf = ''
      for (;;) {
        const { done, value } = await reader.read()
        buf += dec.decode(value, { stream: !done })
        const lines = buf.split('\n')
        buf = done ? '' : lines.pop() ?? ''
        for (const l of lines) {
          if (!l.trim()) continue
          const ev = parseEvent(l)
          if (ev) handle(ev)
        }
        if (done) break
      }
    } catch {
      handle({ type: 'error', text: 'Could not reach Genie. Check your connection and try again.' })
    } finally {
      busyRef.current = false
      if (aliveRef.current) {
        setBusy(false)
        speak(spoken, findLanguage(replyLanguage)?.locale)
      }
    }
  }, [hush, speak, language])

  const submit = (e: FormEvent) => { e.preventDefault(); void send(input, voice?.language) }
  const lines = cartLines(cart)
  const count = lines.reduce((n, l) => n + l.quantity, 0)

  return (
    <div className="genie">
      <header className="g-top">
        <div className="g-brand">
          <img src="/tiffin.svg" alt="" className="g-logo" />
          <div>
            <h1>Twiggy Genie</h1>
            <p>{profile.city} · {label(profile.diet)} · up to {money(profile.budget)}</p>
          </div>
        </div>
        <nav className="g-nav" aria-label="Account">
          <button type="button" className="g-ghost g-cartbtn" onClick={() => setCartOpen(o => !o)} aria-expanded={cartOpen}>
            Cart{count > 0 && <span className="g-badge">{count}</span>}
          </button>
          <button type="button" className="g-ghost" onClick={onProfile}>Profile</button>
          <button type="button" className="g-ghost" onClick={onLogout}>Log out</button>
        </nav>
      </header>

      <div className="g-body">
        <section className="g-chat" aria-label="Chat with Genie">
          <div className="g-scroll" role="log" aria-live="polite">
            {msgs.length === 0 && (
              <div className="g-empty">
                <img src="/tiffin.svg" alt="" />
                <h2>What are you hungry for?</h2>
                <p>Ask for ideas, build a cart, then preview and confirm your order.
                  {profile.allergens.length > 0 && ` I'll avoid ${profile.allergens.map(a => a.replace(/_/g, ' ')).join(', ')}.`}</p>
                <MealPrompts onSend={send} busy={busy} />
              </div>
            )}
            {msgs.map((m, i) => {
              const last = i === msgs.length - 1
              const thinking = busy && last && m.role === 'genie' && !m.text
              return (
                <div key={m.id} className={`g-msg g-${m.role}${m.error ? ' g-err' : ''}`}>
                  {m.tools.length > 0 && (
                    <ul className="g-trace" aria-label="Tool activity">
                      {m.tools.map((t, k) => (
                        <li key={k}><span className="g-tool">{t.name.replace(/_/g, ' ')}</span><span>{t.summary}</span></li>
                      ))}
                    </ul>
                  )}
                  {thinking && <div className="g-dots" role="status" aria-label="Genie is thinking"><i /><i /><i /></div>}
                  {m.text && <p className="g-text" dir={m.role === 'genie' && findLanguage(m.language)?.rtl ? 'rtl' : 'auto'} lang={m.language ?? 'en'}>{m.text}</p>}
                  {m.preview && <CartView cart={m.preview} title="Order preview" />}
                  {m.preview && last && previewId && !busy && (
                    <div className="g-confirm" role="group" aria-label="Confirm order">
                      <span>Place this order?</span>
                      <button type="button" className="g-yes" onClick={() => void send('Yes')}>Yes</button>
                      <button type="button" className="g-no" onClick={() => void send('No')}>No</button>
                    </div>
                  )}
                  {m.order && (
                    <div className="g-order">
                      <strong>Order {m.order.order_id}</strong>
                      <span className="g-status">{label(m.order.status)}</span>
                      <CartView cart={m.order} title="" />
                    </div>
                  )}
                </div>
              )
            })}
            <div ref={endRef} />
          </div>

          <div className="g-quick" aria-label="Quick prompts">
            {canSpeak && <button type="button" aria-pressed={reading} onClick={toggleReading}>Read replies aloud: {reading ? 'on' : 'off'}</button>}
            {QUICK.map(q => (
              <button key={q} type="button" disabled={busy} onClick={() => void send(q)}>{q}</button>
            ))}
          </div>
          <form className="g-form" onSubmit={submit}>
            <input ref={inputRef} value={input} dir="auto" onChange={e => {
              setInput(e.target.value)
              setTyped(n => n + 1)
              if (voice) setVoice(e.target.value ? { ...voice, edited: true } : undefined)
            }} placeholder="Ask Genie…" aria-label="Message Genie" maxLength={1000} autoComplete="off" />
            <VoiceInput busy={busy} onDraft={draft} language={language} onLanguage={setLanguage}
              edited={voice?.edited} typed={typed} hush={hush} />
            <button type="submit" className="g-send" disabled={busy || !input.trim()}>{busy ? '…' : 'Send'}</button>
          </form>
        </section>

        <aside className={`g-cart${cartOpen ? ' g-open' : ''}`} aria-label="Your cart">
          <h2>Your cart</h2>
          {lines.length === 0 ? (
            <p className="g-muted">Nothing yet. Ask Genie to add something.</p>
          ) : (
            <>
              <ul className="g-lines">
                {lines.map(l => (
                  <li key={l.dish_id}>
                    <div className="g-lname">{l.name}<small>{l.dish_id}{l.unit_price ? ` · ${money(l.unit_price)} each` : ''}</small></div>
                    <div className="g-step">
                      <button type="button" disabled={busy} aria-label={`Decrease ${l.name}`} onClick={() => void send(l.quantity > 1 ? `set ${l.dish_id} to ${l.quantity - 1}` : `remove ${l.dish_id}`)}>−</button>
                      <span aria-label={`Quantity ${l.quantity}`}>{l.quantity}</span>
                      <button type="button" disabled={busy} aria-label={`Increase ${l.name}`} onClick={() => void send(`set ${l.dish_id} to ${l.quantity + 1}`)}>+</button>
                    </div>
                    <button type="button" className="g-rm" disabled={busy} aria-label={`Remove ${l.name}`} onClick={() => void send(`remove ${l.dish_id}`)}>Remove</button>
                  </li>
                ))}
              </ul>
              <dl className="g-sum">
                <div><dt>Total</dt><dd>{money(cart?.total ?? 0)}</dd></div>
                <div><dt>ETA</dt><dd>{cart?.eta_minutes ?? 0} min</dd></div>
              </dl>
              <button type="button" className="g-primary" disabled={busy} onClick={() => void send('preview order')}>Preview order</button>
            </>
          )}
          <GroupOrder busy={busy} onRefresh={groupChanged} />
        </aside>
      </div>
    </div>
  )
}

function CartView({ cart, title }: { cart: Cart; title: string }) {
  const lines = cartLines(cart)
  return (
    <div className="g-card">
      {title && <h3>{title}</h3>}
      <ul>
        {lines.map(l => (
          <li key={l.dish_id}><span>{l.quantity} × {l.name}</span><span>{l.subtotal ? money(l.subtotal) : ''}</span></li>
        ))}
      </ul>
      <div className="g-card-total"><span>Total · {cart.eta_minutes} min</span><strong>{money(cart.total)}</strong></div>
    </div>
  )
}
