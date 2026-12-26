import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import './genie.css'
import { CartPanel } from './CartPanel'
import {
  api, applyEvent, cartLines, chatPath, displayMessages, fromHash, label, money, newTurn, readStream, request, RequestError,
  restore, trackingId, type Cart, type Chat, type ChatItem, type ChatRef, type GenieEvent, type Rewound, type Turn
} from './chats'
import { HandsFreeBar } from './HandsFreeBar'
import { Icon } from './Icon'
import { MealPrompts } from './MealPrompts'
import { Message } from './Message'
import { Sidebar } from './Sidebar'
import { hasTaste, type Likes } from './Taste'
import { TextBox } from './TextBox'
import { useMedia } from './useMedia'
import { VoiceInput } from './VoiceInput'
import { useReadAloud } from './useReadAloud'
import { findLanguage, savedLanguage } from './languages'

type Profile = { city: string; diet: string; budget: number; allergens: string[]; address: string; preferences?: Likes }
type Props = { profile: Profile; onProfile: (taste?: boolean) => void; onLogout: () => Promise<void> }
/** The chat on screen. A reply holds on to its own, so it can never write into another chat. */
type View = { id: string; busy: boolean }

const wait = (ms: number) => new Promise(done => setTimeout(done, ms))
const reason = (error: unknown) => error instanceof RequestError ? error.message : 'Could not reach Genie. Check your connection and try again.'

export default function Genie({ profile, onProfile, onLogout }: Props) {
  const [turns, setTurns] = useState<Turn[]>([])
  const [chatId, setChatId] = useState(fromHash)
  const [cart, setCart] = useState<Cart | null>(null)
  const [previewId, setPreviewId] = useState('')
  const [busy, setBusy] = useState(false)
  const [loading, setLoading] = useState(false)
  const [notice, setNotice] = useState('')
  const [kept, setKept] = useState('')
  const [input, setInput] = useState('')
  const [language, setLanguage] = useState(savedLanguage)
  const [typed, setTyped] = useState(0)
  const [voice, setVoice] = useState<{ language?: string; edited: boolean }>()
  const [cartOpen, setCartOpen] = useState(false)
  const [listOpen, setListOpen] = useState(false)
  const [listHidden, setListHidden] = useState(false)
  const [version, setVersion] = useState(0)
  const [announce, setAnnounce] = useState(false)
  const [away, setAway] = useState(false)
  const [handsFree, setHandsFree] = useState(false)
  const [leaving, setLeaving] = useState(false)
  const narrow = useMedia('(max-width: 1100px)')
  const phone = useMedia('(max-width: 820px)')
  const view = useRef<View>({ id: '', busy: false })
  const boxRef = useRef<HTMLTextAreaElement>(null)
  const scrollRef = useRef<HTMLDivElement>(null)
  const stick = useRef(true)
  const lastTop = useRef(0)
  const cartButton = useRef<HTMLButtonElement>(null)
  const listButton = useRef<HTMLButtonElement>(null)
  const listRef = useRef<HTMLElement>(null)
  const { supported: canSpeak, on: reading, playing, toggle: toggleReading, play, speak, hush } = useReadAloud()
  const tracking = trackingId(turns)
  const sheetOpen = phone && cartOpen
  const drawerOpen = narrow && listOpen

  const loadCart = useCallback(() => {
    api<Cart>('cart').then(setCart, () => { /* The next reply brings the cart again. */ })
  }, [])

  const open = useCallback(async (id: string, message = '') => {
    const here: View = view.current = { id, busy: false }
    const current = () => view.current === here
    hush()
    setChatId(id)
    setTurns([])
    setPreviewId('')
    setBusy(false)
    setAnnounce(false)
    setNotice(message)
    setKept('')
    setLoading(Boolean(id))
    stick.current = true
    if (fromHash() !== id) history.pushState(null, '', id ? '#c=' + id : location.pathname)
    try {
      while (id && current()) {
        const chat = await api<Chat>(chatPath(id))
        if (!current()) return
        here.busy = chat.running
        setTurns(restore(chat))
        setBusy(chat.running)
        setLoading(false)
        if (!chat.running) break
        await wait(1500)
      }
      if (current()) loadCart()
    } catch (error) {
      if (!current()) return
      if (error instanceof RequestError && (error.status === 404 || error.status === 422)) {
        return void open('', message || 'That chat no longer exists. This is a new one.')
      }
      here.busy = false
      setBusy(false)
      setLoading(false)
      setNotice(reason(error))
    }
  }, [hush, loadCart])

  useEffect(() => {
    void open(fromHash())
    const moved = (event: HashChangeEvent) => {
      // A group link is read and removed by the group panel. The chat stays open.
      if (event.newURL.includes('group=')) {
        if (view.current.id) history.replaceState(null, '', '#c=' + view.current.id)
      } else if (fromHash() !== view.current.id) void open(fromHash())
    }
    window.addEventListener('hashchange', moved)
    return () => {
      window.removeEventListener('hashchange', moved)
      view.current = { id: '', busy: false }
    }
  }, [open])

  useEffect(() => {
    if (!tracking) return
    const ctl = new AbortController()
    request('genie/orders/' + encodeURIComponent(tracking) + '/events', 'GET', undefined, ctl.signal)
      .then(res => readStream(res, '\n\n', event => {
        if (!event.startsWith('data: ')) return
        const status = event.slice(6).trim()
        setTurns(all => withStatus(all, tracking, status))
      }))
      .catch(() => { /* "Track order" still works without the live stream. */ })
    return () => ctl.abort()
  }, [tracking])

  // A friend changed the shared cart, so the server has already voided any preview.
  const groupChanged = useCallback(() => {
    setPreviewId('')
    loadCart()
  }, [loadCart])
  const draft = useCallback((text: string, language: string | undefined, detected: boolean) => {
    setInput(text)
    setVoice({ language: detected ? language : undefined, edited: false })
    boxRef.current?.focus()
  }, [])

  const toEnd = useCallback(() => {
    const el = scrollRef.current
    if (!el) return
    stick.current = true
    el.scrollTop = el.scrollHeight
    setAway(false)
  }, [])
  const scrolled = useCallback(() => {
    const el = scrollRef.current
    if (!el) return
    const gap = el.scrollHeight - el.scrollTop - el.clientHeight
    if (gap < 80) stick.current = true
    else if (el.scrollTop < lastTop.current) stick.current = false
    lastTop.current = el.scrollTop
    setAway(!stick.current)
  }, [])
  useLayoutEffect(() => { if (stick.current) toEnd() }, [turns, busy, previewId, toEnd])
  useEffect(() => {
    const el = scrollRef.current
    if (!el) return
    const watcher = new ResizeObserver(() => { if (stick.current) toEnd() })
    watcher.observe(el)
    return () => watcher.disconnect()
  }, [toEnd])

  useEffect(() => { if (drawerOpen) listRef.current?.querySelector('button')?.focus({ preventScroll: true }) }, [drawerOpen])
  function closePanels() {
    if (sheetOpen) cartButton.current?.focus()
    else if (drawerOpen) listButton.current?.focus()
    setCartOpen(false)
    setListOpen(false)
  }

  /** Returns where the reply is saved, once it is complete and still on screen. */
  async function send(raw: string, { heard, edit, spoken: aloud, read }: { heard?: string; edit?: Turn; spoken?: boolean; read?: string } = {}): Promise<ChatRef | undefined> {
    const here = view.current
    const message = raw.trim()
    if (!message || here.busy || loading) return
    here.busy = true
    hush()
    const before = turns
    const asked = language.code === 'auto' ? heard : language.code
    // An approval belongs to the newest preview only, never to an edited message.
    const approval = edit ? '' : previewId
    const current = () => view.current === here
    let turnId = ''
    let spoken = ''
    let replyLanguage = 'en'
    setBusy(true)
    setAnnounce(true)
    setNotice('')
    setKept('')
    setPreviewId('')
    if (!edit) {
      setInput('')
      setVoice(undefined)
    }
    setTurns([...(edit ? turns.slice(0, turns.indexOf(edit)) : turns), newTurn(message, asked)])
    stick.current = true

    function handle(event: GenieEvent) {
      if (event.type === 'cart' || event.type === 'preview') setCart(event.cart)
      if (!current()) return
      if (event.type === 'language') replyLanguage = event.language
      if (event.type === 'text') spoken += event.text
      if (event.type === 'preview') setPreviewId(event.preview_id ?? '')
      if (event.type === 'stopped' || event.type === 'error' || (event.type === 'order' && !event.kept)) setPreviewId('')
      setTurns(all => {
        const next = [...all.slice(0, -1), applyEvent(all[all.length - 1], event)]
        return event.type === 'order' ? withStatus(next, event.order.order_id, event.order.status) : next
      })
    }

    try {
      if (!here.id) {
        const chat: ChatItem = await (await request('chats', 'POST', {})).json()
        here.id = chat.id
        if (current()) {
          setChatId(chat.id)
          history.replaceState(null, '', '#c=' + chat.id)
        }
      }
      const res = await request('genie', 'POST', {
        message, chat_id: here.id, edit_turn_id: edit?.id, language: asked, preview_id: approval || undefined,
        input: aloud ? 'voice' : undefined, read_turn_id: read, ask_taste: true
      })
      await readStream(res, '\n', line => {
        const event: GenieEvent = JSON.parse(line)
        // Refused before it was saved, for example because another tab changed this message.
        if (event.type === 'error' && !turnId) throw new RequestError(409, event.text)
        if (event.type === 'turn') turnId = event.turn_id
        handle(event)
      })
      here.busy = false
      loadCart()
      if (!current()) return
      setBusy(false)
      if (aloud) return { chat: here.id, turn: turnId }
      speak(turnId, spoken, findLanguage(replyLanguage)?.locale)
    } catch (error) {
      here.busy = false
      if (!current()) return
      if (turnId) { void open(here.id); return } // The server is still answering, or has finished.
      setBusy(false)
      setTurns(before)
      setNotice(reason(error))
      if (!edit) setInput(now => now || message)
      if (here.id && error instanceof RequestError && [404, 409].includes(error.status)) void open(here.id, error.message)
    } finally { setVersion(n => n + 1) }
  }

  async function stop() {
    const here = view.current
    const stopped = request(chatPath(here.id) + '/stop', 'POST').catch(() => null)
    await Promise.all([stopped, wait(3000)])
    // The reply should have ended by now. If not, ask the server how it stands.
    if (view.current === here && here.busy) void open(here.id)
  }

  /** Stops Genie, takes this message and everything after it out, and hands the text back. */
  async function rewind(turn: Turn) {
    const { id } = view.current
    // A reply that is still running no longer belongs to this view.
    const here: View = view.current = { id, busy: true }
    hush()
    setBusy(true)
    setNotice('')
    setKept('')
    setPreviewId('')
    try {
      const chat: Rewound = await (await request(chatPath(id) + '/rewind', 'POST', { turn_id: turn.id })).json()
      here.busy = false
      loadCart()
      if (view.current !== here) return
      setTurns(restore(chat))
      setBusy(false)
      setKept(chat.notes.join(' '))
      setInput(now => now || turn.message)
      boxRef.current?.focus()
    } catch (error) {
      here.busy = false
      if (view.current === here) void open(id, reason(error))
    } finally { setVersion(n => n + 1) }
  }

  const submit = () => void send(input, { heard: voice?.language })
  const lines = cartLines(cart)
  const count = lines.reduce((n, l) => n + l.quantity, 0)
  const shown = displayMessages(turns, cart)
  const only = previewId && lines.length === 1 && lines[0].quantity === 1 ? lines[0] : null
  const chips = [
    ...(only ? [{ label: 'Make it two', text: `set ${only.dish_id} to 2` }] : []),
    ...(tracking ? [{ label: 'Track order', text: 'Track order' }] : []),
    ...(lines.length
      ? [...(previewId ? [] : [{ label: 'Preview order', text: 'Preview order' }]), { label: 'Show my cart', text: 'Show my cart' }]
      : [{ label: 'Suggest for now', text: 'suggest for now' }, { label: 'My usual', text: 'My usual' }]),
  ]

  return (
    <div className="genie" onKeyDown={e => { if (e.key === 'Escape' && !e.defaultPrevented) closePanels() }}>
      <header className="g-top">
        <div className="g-brand">
          <button ref={listButton} type="button" className="g-icon" aria-label="Your chats" aria-expanded={narrow ? listOpen : !listHidden}
            onClick={() => { if (narrow) { setListOpen(o => !o); setCartOpen(false) } else setListHidden(h => !h) }}><Icon name="menu" /></button>
          <img src="/tiffin.svg" alt="" className="g-logo" />
          <div>
            <h1>Twiggy Genie</h1>
            <p>{profile.city} · {label(profile.diet)} · up to {money(profile.budget)}</p>
          </div>
        </div>
        <nav className="g-nav" aria-label="Account">
          <button ref={cartButton} type="button" className="g-ghost g-cartbtn" aria-expanded={cartOpen}
            onClick={() => { setCartOpen(o => !o); setListOpen(false) }}>
            Cart{count > 0 && <span className="g-badge">{count}</span>}
          </button>
          <button type="button" className="g-ghost" onClick={() => onProfile()}>Profile</button>
          <button type="button" className="g-ghost" onClick={async () => { setLeaving(true); await onLogout(); setLeaving(false) }}>Log out</button>
        </nav>
      </header>

      <div className={'g-body' + (listHidden ? ' g-wide' : '')}>
        {(sheetOpen || drawerOpen) && <div className="g-shade" onClick={closePanels} />}
        <nav ref={listRef} className={'g-side' + (listOpen ? ' g-open' : '')} aria-label="Your chats" inert={sheetOpen}>
          <Sidebar current={chatId} version={version}
            onOpen={id => { setListOpen(false); void open(id); boxRef.current?.focus() }}
            onDeleted={id => { if (id === view.current.id) void open('') }}
            reading={canSpeak ? { on: reading, toggle: toggleReading } : undefined} />
        </nav>

        <section className="g-chat" aria-label="Chat with Genie" inert={sheetOpen || drawerOpen}>
          <div className="g-scroll" role="log" aria-live={announce ? 'polite' : 'off'} aria-busy={loading} ref={scrollRef} onScroll={scrolled}>
            {loading && <p className="g-muted" role="status">Opening your chat…</p>}
            {turns.length === 0 && !loading && (
              <div className="g-empty">
                <img src="/tiffin.svg" alt="" />
                <h2>What are you hungry for?</h2>
                <p>Ask for ideas, build a cart, then preview and confirm your order.
                  {profile.allergens.length > 0 && ` I'll avoid ${profile.allergens.map(a => a.replace(/_/g, ' ')).join(', ')}.`}</p>
                <MealPrompts onSend={text => void send(text)} busy={busy} />
                {!hasTaste(profile.preferences) && <button type="button" className="g-tell" onClick={() => onProfile(true)}>Tell Genie your taste</button>}
              </div>
            )}
            {turns.map((turn, i) => {
              const last = i === turns.length - 1
              return <Message key={turn.key} turn={turn} shown={shown[i]} last={last} busy={busy}
                canConfirm={last && !busy && Boolean(turn.preview && previewId)} chips={last ? chips : []}
                playing={playing} onPlay={canSpeak ? (id, text, locale) => playing === id ? hush() : play(id, text, locale) : undefined}
                onSend={text => void send(text)} onEdit={(edit, text) => void send(text, { edit })} onRewind={back => void rewind(back)} />
            })}
          </div>
          {away && <button type="button" className="g-latest" onClick={() => { toEnd(); boxRef.current?.focus() }}><Icon name="down" />Latest</button>}
          {notice && <p className="g-notice" role="alert" dir="auto">{notice}</p>}
          {kept && <p className="g-notice g-info" role="status" dir="auto">{kept}</p>}
          {!leaving && <HandsFreeBar language={language} hush={hush} onActive={setHandsFree}
            send={(text, heard, read) => send(text, { heard, read, spoken: true })} place={() => view.current} />}
          <form className="g-form" onSubmit={e => { e.preventDefault(); submit() }}>
            <TextBox ref={boxRef} value={input} placeholder="Ask Genie…" aria-label="Message Genie" autoComplete="off" onSubmit={submit}
              onChange={e => {
                setInput(e.target.value)
                setTyped(n => n + 1)
                if (voice) setVoice(e.target.value ? { ...voice, edited: true } : undefined)
              }} />
            <VoiceInput busy={busy || handsFree} onDraft={draft} language={language} onLanguage={setLanguage}
              edited={voice?.edited} typed={typed} hush={hush} />
            {/* Before the server has saved the message there is nothing to stop. */}
            {busy
              ? <button type="button" className="g-stop" aria-label="Stop reply" disabled={!turns[turns.length - 1]?.id} onClick={() => void stop()}><Icon name="stop" />Stop</button>
              : <button type="submit" className="g-send" disabled={!input.trim() || loading}>Send</button>}
          </form>
        </section>

        <CartPanel cart={cart} busy={busy} sheet={phone} open={cartOpen} onClose={closePanels}
          onSend={text => void send(text)} onRefresh={groupChanged} />
      </div>
    </div>
  )
}

function withStatus(turns: Turn[], id: string, status: string) {
  return turns.map(t => t.orders.some(o => o.order_id === id)
    ? { ...t, orders: t.orders.map(o => o.order_id === id ? { ...o, status } : o) } : t)
}
