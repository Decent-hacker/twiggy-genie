import { useCallback, useEffect, useLayoutEffect, useRef, useState, type ReactNode } from 'react'
import { flushSync } from 'react-dom'
import './genie.css'
import { CartPanel } from './CartPanel'
import {
  api, applyEvent, cartLines, chatPath, displayMessages, fromHash, label, money, newTurn, readStream, request, RequestError,
  restore, trackingId, type Cart, type Chat, type ChatItem, type ChatRef, type GenieEvent, type Rewound, type Turn
} from './chats'
import { HandsFreeBar } from './HandsFreeBar'
import { Icon, type IconName } from './Icon'
import { MealPrompts } from './MealPrompts'
import { Message } from './Message'
import { place } from './place'
import { Sidebar } from './Sidebar'
import { hasTaste, type Likes } from './Taste'
import { TextBox } from './TextBox'
import { byTouch, useBack, useKeyboardRoom } from './phone'
import { useMedia } from './useMedia'
import { VoiceInput } from './VoiceInput'
import { useReadAloud } from './useReadAloud'
import { findLanguage, savedLanguage } from './languages'

type Profile = { city: string; diet: string; budget: number; allergens: string[]; address: string; preferences?: Likes }
type Props = { profile: Profile; saved?: string; onProfile: (taste?: boolean) => void; onLogout: () => Promise<void> }
/** The chat on screen. A reply holds on to its own, so it can never write into another chat. */
type View = { id: string; busy: boolean }

const wait = (ms: number) => new Promise(done => setTimeout(done, ms))
const reason = (error: unknown) => error instanceof RequestError ? error.message : 'Could not reach Genie. Check your connection and try again.'

export default function Genie({ profile, saved, onProfile, onLogout }: Props) {
  const [turns, setTurns] = useState<Turn[]>([])
  const [chatId, setChatId] = useState(fromHash)
  const [cart, setCart] = useState<Cart | null>(null)
  const [cartFailed, setCartFailed] = useState(false)
  const [previewId, setPreviewId] = useState('')
  const [busy, setBusy] = useState(false)
  const [loading, setLoading] = useState(false)
  const [notice, setNotice] = useState('')
  const [kept, setKept] = useState('')
  const [input, setInput] = useState(place.draft)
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
  const [offline, setOffline] = useState(!navigator.onLine)
  const narrow = useMedia('(max-width: 1100px)')
  const phone = useMedia('(max-width: 820px)')
  const view = useRef<View>({ id: '', busy: false })
  const boxRef = useRef<HTMLTextAreaElement>(null)
  const scrollRef = useRef<HTMLDivElement>(null)
  const stick = useRef(true)
  const lastTop = useRef(0)
  const returnTo = useRef<number>(undefined)
  const cartButton = useRef<HTMLButtonElement>(null)
  const cartOpener = useRef<HTMLButtonElement>(null)
  const listButton = useRef<HTMLButtonElement>(null)
  const listRef = useRef<HTMLElement>(null)
  const { supported: canSpeak, on: reading, playing, toggle: toggleReading, play, speak, hush } = useReadAloud()
  const tracking = trackingId(turns)
  const sheetOpen = phone && cartOpen
  const drawerOpen = narrow && listOpen

  const loadCart = useCallback(() => {
    api<Cart>('cart').then(now => { setCart(now); setCartFailed(false) }, () => setCartFailed(true)) // The next reply brings it again.
  }, [])

  /** Remembers how far this chat was scrolled, unless it was at the end. */
  const leave = useCallback(() => {
    const { id } = view.current
    if (id && !stick.current) place.tops.set(id, lastTop.current)
    else place.tops.delete(id)
  }, [])

  const open = useCallback(async (id: string, message = '') => {
    leave()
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
    returnTo.current = undefined
    if (fromHash() !== id) history.pushState(null, '', id ? '#c=' + id : location.pathname)
    try {
      while (id && current()) {
        const chat = await api<Chat>(chatPath(id))
        if (!current()) return
        here.busy = chat.running
        if (!chat.running && stick.current) returnTo.current = place.tops.get(id)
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
  }, [hush, leave, loadCart])

  useEffect(() => {
    void open(fromHash())
    if (saved) setKept(saved)
    const moved = (event: HashChangeEvent) => {
      // A group link is read and removed by the group panel. The chat stays open.
      if (event.newURL.includes('group=')) {
        if (view.current.id) history.replaceState(null, '', '#c=' + view.current.id)
      } else if (fromHash() !== view.current.id) void open(fromHash())
    }
    window.addEventListener('hashchange', moved)
    return () => {
      window.removeEventListener('hashchange', moved)
      leave()
      view.current = { id: '', busy: false }
    }
  }, [open, leave, saved])

  useEffect(() => { place.draft = input }, [input])

  useEffect(() => {
    const changed = () => {
      setOffline(!navigator.onLine)
      if (navigator.onLine) loadCart()
    }
    window.addEventListener('online', changed)
    window.addEventListener('offline', changed)
    return () => {
      window.removeEventListener('online', changed)
      window.removeEventListener('offline', changed)
    }
  }, [loadCart])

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
  const started = turns.length > 0
  useLayoutEffect(() => {
    const el = scrollRef.current
    if (el && started && returnTo.current !== undefined) {
      stick.current = false
      el.scrollTop = lastTop.current = returnTo.current
      returnTo.current = undefined
      setAway(true)
    } else if (stick.current && started) toEnd()
  }, [turns, started, busy, previewId, toEnd])
  useEffect(() => {
    const el = scrollRef.current
    if (!el || !started) return
    const watcher = new ResizeObserver(() => { if (stick.current) toEnd() })
    watcher.observe(el)
    return () => watcher.disconnect()
  }, [started, toEnd])

  useEffect(() => { if (drawerOpen) listRef.current?.querySelector('button')?.focus({ preventScroll: true }) }, [drawerOpen])
  /** On a phone, focus in the box would open the keyboard over the chat. */
  const toBox = () => { if (!phone) boxRef.current?.focus() }
  function openCart(from: HTMLButtonElement) {
    cartOpener.current = from
    setCartOpen(true)
    setListOpen(false)
  }
  function closePanels() {
    // The bar above the message box goes away when a preview is waiting for an answer.
    const opener = sheetOpen ? (cartOpener.current?.isConnected ? cartOpener : cartButton) : drawerOpen ? listButton : null
    // The chat behind the panel cannot take the focus until the panel is gone.
    flushSync(() => { setCartOpen(false); setListOpen(false) })
    opener?.current?.focus()
  }
  useBack(sheetOpen || drawerOpen, closePanels)
  useKeyboardRoom()
  function onKey(e: KeyboardEvent) {
    // The group order and hands-free dialogs look after their own keys.
    if (e.defaultPrevented || (e.target as Element).closest('dialog')) return
    if (e.key === 'Escape') closePanels()
    // While a panel covers the chat, Tab goes round inside it.
    if (e.key !== 'Tab') return
    const stops = [...document.querySelectorAll<HTMLElement>(sheetOpen ? '.g-cart :is(button, input)' : '.g-side :is(button, input)')]
      .filter(el => el.checkVisibility() && !el.matches(':disabled'))
    const at = stops.indexOf(document.activeElement as HTMLElement)
    if (at > 0 && at < stops.length - 1 || at === (e.shiftKey ? stops.length - 1 : 0) && stops.length > 1) return
    e.preventDefault()
    stops.at(e.shiftKey ? -1 : 0)?.focus()
  }
  // On the document, because the focus can be nowhere while Genie changes the cart.
  useEffect(() => {
    if (!sheetOpen && !drawerOpen) return
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  })

  /** Returns where the reply is saved, once it is complete and still on screen. */
  async function send(raw: string, { heard, edit, spoken: aloud, read, stay }: { heard?: string; edit?: Turn; spoken?: boolean; read?: string; stay?: boolean } = {}): Promise<ChatRef | undefined> {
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
    if (!stay) stick.current = true

    function handle(event: GenieEvent) {
      if (event.type === 'cart' || event.type === 'preview') setCart(event.cart)
      if (event.type === 'order' && !event.kept) loadCart()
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
      // The line can also break after the message arrived. It must not go in twice, so look at the saved chat first.
      const unsure = here.id && !turnId && !(error instanceof RequestError)
      const saved = unsure ? await api<Chat>(chatPath(here.id)).catch(() => null) : null
      const newest = saved?.turns[saved.turns.length - 1]?.id
      here.busy = false
      if (!current()) return
      // The server is still answering, or has finished.
      if (turnId || newest && !before.some(t => t.id === newest)) { void open(here.id); return }
      setBusy(false)
      setTurns(before)
      setNotice(reason(error) + (edit || boxRef.current?.value ? '' : ' Your message is back in the box.')
        + (unsure && !saved ? ' It may have arrived, so open this chat again before you send it.' : ''))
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

  function submit() {
    // The answer needs the room that the keyboard takes.
    if (byTouch() && input.trim() && !busy) boxRef.current?.blur()
    void send(input, { heard: voice?.language })
  }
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
    <div className="genie">
      <header className="g-top">
        <div className="g-brand">
          <button ref={listButton} type="button" className="g-icon" aria-label="Your chats" title="Your chats" aria-expanded={narrow ? listOpen : !listHidden}
            onClick={() => { if (narrow) { setListOpen(o => !o); setCartOpen(false) } else setListHidden(h => !h) }}><Icon name="menu" size={20} /></button>
          <img src="/tiffin.svg" alt="" className="g-logo" width="46" height="40" />
          <div>
            <h1>Twiggy Genie</h1>
            <p><span className="g-city">{profile.city}</span><span> · {label(profile.diet)} · <span className="g-upto">up to </span>{money(profile.budget)}</span></p>
          </div>
        </div>
        <nav className="g-nav" aria-label="Account">
          <button ref={cartButton} type="button" className="g-ghost g-cartbtn" title="Cart" aria-expanded={cartOpen}
            onClick={e => { if (cartOpen) setCartOpen(false); else openCart(e.currentTarget) }}>
            <Icon name="cart" size={20} /><span className="g-word">Cart</span>{count > 0 && <span className="g-badge" key={count}>{count}</span>}
          </button>
          <button type="button" className="g-ghost" title="Profile" onClick={() => onProfile()}><Icon name="user" size={20} /><span className="g-word">Profile</span></button>
          <button type="button" className="g-ghost" title="Log out" disabled={leaving} onClick={async () => { setLeaving(true); await onLogout(); setLeaving(false) }}>
            {leaving ? <span className="spin" /> : <Icon name="exit" size={20} />}<span className="g-word">Log out</span></button>
        </nav>
      </header>

      <div className={'g-body' + (listHidden ? ' g-wide' : '')}>
        {(sheetOpen || drawerOpen) && <div className="g-shade" onClick={closePanels} />}
        <nav ref={listRef} className={'g-side' + (listOpen ? ' g-open' : '')} aria-label="Your chats" inert={sheetOpen}>
          <Sidebar current={chatId} version={version}
            onOpen={id => { setListOpen(false); void open(id); if (phone) listButton.current?.focus(); else toBox() }}
            onDeleted={id => { if (id === view.current.id) void open('') }}
            reading={canSpeak ? { on: reading, toggle: toggleReading } : undefined} />
        </nav>

        <section className="g-chat" aria-label="Chat with Genie" inert={sheetOpen || drawerOpen}>
          <div className="g-scroll" role="log" aria-live={announce ? 'polite' : 'off'} aria-busy={loading} ref={scrollRef} onScroll={scrolled}>
            {loading && <div className="g-loading" role="status"><span className="sr">Opening your chat…</span>
              <span className="skel" /><span className="skel" /><span className="skel" /><span className="skel" /></div>}
            {turns.length === 0 && !loading && (
              <div className="g-empty">
                <img src="/tiffin.svg" alt="" width="137" height="120" />
                <h2>What are you hungry for?</h2>
                <p>Ask for ideas, build a cart, then preview and confirm your order.
                  {profile.allergens.length > 0 && ` I'll avoid ${profile.allergens.map(a => a.replace(/_/g, ' ')).join(', ')}.`}</p>
                <MealPrompts onSend={text => void send(text)} busy={busy} />
                {!hasTaste(profile.preferences) && <button type="button" className="g-tell" onClick={() => onProfile(true)}><Icon name="heart" />Tell Genie your taste</button>}
              </div>
            )}
            {turns.map((turn, i) => {
              const last = i === turns.length - 1
              return <Message key={turn.key} turn={turn} shown={shown[i]} last={last} busy={busy}
                canConfirm={last && !busy && Boolean(turn.preview && previewId)} chips={last ? chips : []}
                address={`${profile.address}, ${profile.city}`} tracking={tracking}
                playing={playing} onPlay={canSpeak ? (id, text, locale) => playing === id ? hush() : play(id, text, locale) : undefined}
                onSend={text => { void send(text); toBox() }} onEdit={(edit, text) => void send(text, { edit })} onRewind={back => void rewind(back)} />
            })}
          </div>
          <div className="g-foot">
            {away && <button type="button" className="g-latest" onClick={() => { toEnd(); toBox() }}><Icon name="down" />Latest</button>}
            {offline && <Notice icon="alert" role="status">You are offline. Your chat and cart are safe.</Notice>}
            {notice && <Notice icon="alert" role="alert" onClose={() => setNotice('')}
              action={!turns.length && chatId && !busy && !loading ? { label: 'Reload chat', run: () => void open(chatId) } : undefined}>{notice}</Notice>}
            {kept && <Notice icon="check" role="status" onClose={() => setKept('')}>{kept}</Notice>}
            {phone && count > 0 && !previewId && <button type="button" className="g-cartbar" onClick={e => openCart(e.currentTarget)}>
              <span>{count} {count === 1 ? 'item' : 'items'} · {money(cart?.total ?? 0)}</span><span>View cart<Icon name="cart" /></span></button>}
            <div className="g-dock">
              <form className="g-form" id="g-form" onSubmit={e => { e.preventDefault(); submit() }}>
                <TextBox ref={boxRef} value={input} placeholder="Ask Genie…" aria-label="Message Genie" autoComplete="off" enterKeyHint="send" onSubmit={submit}
                  onChange={e => {
                    setInput(e.target.value)
                    setTyped(n => n + 1)
                    if (voice) setVoice(e.target.value ? { ...voice, edited: true } : undefined)
                  }} />
                <VoiceInput busy={busy || handsFree} onDraft={draft} language={language} onLanguage={setLanguage}
                  edited={voice?.edited} typed={typed} hush={() => { hush(); setNotice('') }} />
              </form>
              {!leaving && <HandsFreeBar language={language} hush={hush} onActive={setHandsFree}
                send={(text, heard, read) => send(text, { heard, read, spoken: true })} place={() => view.current} />}
              {/* Before the server has saved the message there is nothing to stop. */}
              {busy
                ? <button type="button" className="g-stop" aria-label="Stop reply" title="Stop reply" disabled={!turns[turns.length - 1]?.id} onClick={() => void stop()}><Icon name="stop" size={20} /></button>
                : <button type="submit" form="g-form" className="g-send" aria-label="Send" title="Send" disabled={!input.trim() || loading}><Icon name="send" size={20} /></button>}
            </div>
          </div>
        </section>

        <CartPanel cart={cart} failed={cartFailed} busy={busy} sheet={phone} open={cartOpen} onClose={closePanels}
          onChange={text => void send(text, { stay: true })}
          onPreview={() => { cartOpener.current = cartButton.current; closePanels(); void send('preview order') }}
          onReload={loadCart} onRefresh={groupChanged} />
      </div>
    </div>
  )
}

type NoticeProps = { icon: IconName; role: 'alert' | 'status'; children: ReactNode; onClose?: () => void; action?: { label: string; run: () => void } }

/** Stays until the user closes it or does the next thing. */
function Notice({ icon, role, children, onClose, action }: NoticeProps) {
  return (
    <div className={'g-notice' + (role === 'status' ? ' g-info' : '')}>
      <Icon name={icon} />
      <p role={role} dir="auto">{children}</p>
      {action && <button type="button" onClick={action.run}>{action.label}</button>}
      {onClose && <button type="button" className="g-icon" aria-label="Dismiss" title="Dismiss" onClick={onClose}><Icon name="close" /></button>}
    </div>
  )
}

function withStatus(turns: Turn[], id: string, status: string) {
  return turns.map(t => t.orders.some(o => o.order_id === id)
    ? { ...t, orders: t.orders.map(o => o.order_id === id ? { ...o, status } : o) } : t)
}
