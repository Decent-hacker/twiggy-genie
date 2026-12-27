import { useCallback, useEffect, useId, useRef, useState, type ReactNode } from 'react'
import { Icon } from './Icon'
import './group.css'

export interface GroupOrderProps {
  busy: boolean
  onRefresh: () => void
}

type CartLine = { dish_id: string; name: string; quantity: number; unit_price: number; subtotal: number; taste?: string }
type Cart = { quantities: Record<string, number>; total: number; eta_minutes: number; lines?: CartLine[] }
type Dish = { id: string; name: string; veg_type?: string; spice_level?: number; price: number }
type Menu = { name: string; dishes: Dish[] }
type Shared = { cart: Cart; menu: Menu }

const POLL_MS = 5000
const MAX_QTY = 10
const ENDED = new Set([403, 404, 410])
// Invite tokens travel in a request header, so keep to a conservative header-safe alphabet.
const TOKEN = /^[A-Za-z0-9._~-]{8,512}$/
const SIGNED_OUT = 'Your session has expired. Please sign in again.'

const money = (n: number) => `₹${n.toLocaleString('en-IN')}`
const label = (s: string) => s.replace(/_/g, ' ').toLowerCase().replace(/^\w/, c => c.toUpperCase())
const isObj = (v: unknown): v is Record<string, unknown> => typeof v === 'object' && v !== null

class ApiError extends Error {
  status: number
  constructor(status: number, message: string) { super(message); this.status = status }
}

// Errors are rethrown with server text only; request bodies, headers and tokens are never logged.
async function api(path: string, opts: { method?: string; body?: unknown; invite?: string; signal?: AbortSignal } = {}): Promise<unknown> {
  const headers: Record<string, string> = { 'X-Twiggy-Client': 'web' }
  if (opts.body !== undefined) headers['Content-Type'] = 'application/json'
  if (opts.invite) headers['X-Twiggy-Invite'] = opts.invite
  const res = await fetch('/api/' + path, {
    method: opts.method ?? 'GET', credentials: 'same-origin', headers, signal: opts.signal,
    body: opts.body === undefined ? undefined : JSON.stringify(opts.body),
  })
  if (res.status === 204) return undefined
  const data: unknown = await res.json().catch(() => null)
  if (!res.ok) {
    const detail = isObj(data) ? data.detail : undefined
    const text = typeof detail === 'string' ? detail
      : Array.isArray(detail) && isObj(detail[0]) && typeof detail[0].msg === 'string' ? detail[0].msg
      : res.status === 401 ? SIGNED_OUT : 'Group ordering is unavailable right now. Please try again.'
    throw new ApiError(res.status, text)
  }
  return data
}

const aborted = (e: unknown) => e instanceof DOMException && e.name === 'AbortError'
const fail = (e: unknown) => e instanceof Error ? e.message : 'Something went wrong. Please try again.'

function asCart(v: unknown): Cart | null {
  return isObj(v) && isObj(v.quantities) && typeof v.total === 'number' ? v as unknown as Cart : null
}
function asShared(v: unknown): Shared | null {
  if (!isObj(v)) return null
  const cart = asCart(v.cart)
  if (!cart || !isObj(v.menu)) return null
  const dishes = Array.isArray(v.menu.dishes) ? v.menu.dishes.filter(d => isObj(d) && typeof d.id === 'string' && typeof d.name === 'string') as Dish[] : []
  return { cart, menu: { name: typeof v.menu.name === 'string' ? v.menu.name : 'Menu', dishes } }
}
function cartLines(cart: Cart | null): CartLine[] {
  if (!cart) return []
  if (cart.lines?.length) return cart.lines.filter(l => l.quantity > 0)
  return Object.entries(cart.quantities).filter(([, q]) => q > 0)
    .map(([id, q]) => ({ dish_id: id, name: id, quantity: q, unit_price: 0, subtotal: 0 }))
}
const signature = (cart: Cart | null) =>
  JSON.stringify([Object.entries(cart?.quantities ?? {}).filter(([, q]) => q > 0).sort(([a], [b]) => a < b ? -1 : 1), cart?.total ?? 0])

// The invite lives in memory only: it is taken out of the URL fragment immediately and never
// written to storage, logs or history. Module scope survives a remount of the component.
let heldInvite: string | null = null
function takeInviteFromHash(): { token: string | null; invalid: boolean } {
  const params = new URLSearchParams(window.location.hash.replace(/^#/, ''))
  if (params.has('group')) {
    const value = params.get('group') ?? ''
    window.history.replaceState(null, '', window.location.pathname + window.location.search)
    if (TOKEN.test(value)) heldInvite = value
    else return { token: heldInvite, invalid: true }
  }
  return { token: heldInvite, invalid: false }
}

function CartList({ cart, empty }: { cart: Cart | null; empty: string }) {
  const lines = cartLines(cart)
  if (!lines.length) return <p className="grp-muted">{empty}</p>
  return <>
    <ul className="grp-lines">
      {lines.map(l => <li key={l.dish_id}><span>{l.quantity} × {l.name}{l.taste && ` (${l.taste})`}</span><span>{l.subtotal ? money(l.subtotal) : ''}</span></li>)}
    </ul>
    <p className="grp-total"><span>Total · {cart?.eta_minutes ?? 0} min</span><strong>{money(cart?.total ?? 0)}</strong></p>
  </>
}

function Modal({ titleId, onClose, children }: { titleId: string; onClose: () => void; children: ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    const dialog = ref.current
    if (!dialog) return
    if (typeof dialog.showModal === 'function') { if (!dialog.open) dialog.showModal() }
    else dialog.setAttribute('open', '')
    return () => { if (typeof dialog.close === 'function' && dialog.open) dialog.close() }
  }, [])
  return (
    <dialog ref={ref} className="grp-dialog" aria-labelledby={titleId}
      onCancel={e => { e.preventDefault(); onClose() }}
      onClick={e => { if (e.target === e.currentTarget) onClose() }}>
      <div className="grp-modal">{children}</div>
    </dialog>
  )
}

export function GroupOrder({ busy, onRefresh }: GroupOrderProps) {
  const uid = useId()
  const titleId = uid + '-title'

  // ---- Host (owner) ----
  const [hostState, setHostState] = useState<'loading' | 'ready' | 'out' | 'error'>('loading')
  const [active, setActive] = useState(false)
  const [cart, setCart] = useState<Cart | null>(null)
  const [invite, setInvite] = useState<{ token: string; expiresAt: number } | null>(null)
  const [now, setNow] = useState(() => Date.now())
  const [hostMsg, setHostMsg] = useState('')
  const [hostErr, setHostErr] = useState('')
  const [pending, setPending] = useState(false)
  const activeRef = useRef(false)
  const sigRef = useRef<string | null>(null)
  const refreshRef = useRef(onRefresh)
  const linkRef = useRef<HTMLInputElement>(null)
  refreshRef.current = onRefresh

  const load = useCallback(async (notify: boolean, signal?: AbortSignal) => {
    try {
      const data = await api('group', { signal })
      if (signal?.aborted) return
      if (!isObj(data) || typeof data.active !== 'boolean') throw new ApiError(500, 'Group ordering is unavailable right now. Please try again.')
      const active = data.active
      const next = asCart(data.cart)
      const wasActive = activeRef.current
      const prevSig = sigRef.current
      const sig = signature(next)
      activeRef.current = active
      sigRef.current = sig
      setActive(active)
      setCart(next)
      setHostState('ready')
      setHostErr('')
      if (wasActive && !active) {
        setInvite(null)
        setHostMsg('Group order ended. The invite link no longer works.')
      }
      if (notify && ((wasActive && !active) || (active && prevSig !== null && prevSig !== sig))) refreshRef.current()
    } catch (e) {
      if (aborted(e)) return
      if (e instanceof ApiError && e.status === 401) {
        activeRef.current = false
        setActive(false); setInvite(null); setHostState('out')
        return
      }
      if (!notify) { setHostState(s => s === 'loading' ? 'error' : s); setHostErr(fail(e)) }
    }
  }, [])

  // Initial load, and again whenever Genie finishes a turn (the cart may have changed).
  const wasBusy = useRef(busy)
  useEffect(() => {
    const ctl = new AbortController()
    void load(false, ctl.signal)
    return () => ctl.abort()
  }, [load])
  useEffect(() => {
    if (wasBusy.current && !busy) void load(false)
    wasBusy.current = busy
  }, [busy, load])

  // Poll only while a group is active; pause while the tab is hidden.
  useEffect(() => {
    if (!active) return
    const ctl = new AbortController()
    let timer: number | undefined
    let inflight = false
    const tick = async () => {
      if (inflight || ctl.signal.aborted) return
      inflight = true
      try { if (!document.hidden) await load(true, ctl.signal) } finally { inflight = false }
      if (!ctl.signal.aborted) timer = window.setTimeout(tick, POLL_MS)
    }
    const onVisible = () => { if (!document.hidden) { window.clearTimeout(timer); void tick() } }
    timer = window.setTimeout(tick, POLL_MS)
    document.addEventListener('visibilitychange', onVisible)
    return () => { ctl.abort(); window.clearTimeout(timer); document.removeEventListener('visibilitychange', onVisible) }
  }, [active, load])

  useEffect(() => {
    if (!invite) return
    const id = window.setInterval(() => setNow(Date.now()), 30_000)
    return () => window.clearInterval(id)
  }, [invite])

  async function create() {
    setPending(true); setHostMsg(''); setHostErr('')
    try {
      const data = await api('group', { method: 'POST' })
      const token = isObj(data) && typeof data.invite === 'string' ? data.invite : ''
      if (!token) throw new Error('Could not create the group link. Please try again.')
      const seconds = isObj(data) && typeof data.expires_in_seconds === 'number' ? data.expires_in_seconds : 3600
      activeRef.current = true
      setNow(Date.now())
      setInvite({ token, expiresAt: Date.now() + seconds * 1000 })
      setActive(true)
      setHostMsg('Group link created. Share it with someone in your city.')
      void load(false)
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) { setHostState('out'); return }
      await load(false) // The link may exist all the same.
      setHostErr(fail(e))
    } finally { setPending(false) }
  }

  async function revoke() {
    setPending(true); setHostMsg(''); setHostErr('')
    try {
      await api('group', { method: 'DELETE' })
      activeRef.current = false
      setActive(false); setInvite(null)
      setHostMsg('Group link revoked.')
      void load(false)
    } catch (e) { setHostErr(fail(e)) }
    finally { setPending(false) }
  }

  const shareUrl = invite ? `${window.location.origin}${window.location.pathname}#group=${invite.token}` : ''
  async function copy() {
    setHostErr('')
    try {
      await navigator.clipboard.writeText(shareUrl)
      setHostMsg('Link copied.')
    } catch {
      linkRef.current?.select()
      setHostMsg('Press Ctrl+C (or long-press) to copy the selected link.')
    }
  }

  // ---- Guest ----
  const [token, setToken] = useState<string | null>(null)
  const [open, setOpen] = useState(false)
  const [shared, setShared] = useState<Shared | null>(null)
  const [guestState, setGuestState] = useState<'idle' | 'loading' | 'ready' | 'ended'>('idle')
  const [guestMsg, setGuestMsg] = useState('')
  const [guestErr, setGuestErr] = useState('')
  const [adding, setAdding] = useState(false)
  const [qty, setQty] = useState<Record<string, number>>({})

  const adopt = useCallback(() => {
    const { token: found, invalid } = takeInviteFromHash()
    if (invalid) setGuestErr('That group link is not valid. Ask the host for a new one.')
    if (found) { setToken(found); setOpen(true); setGuestState(s => s === 'idle' ? 'loading' : s) }
  }, [])
  useEffect(() => {
    adopt()
    window.addEventListener('hashchange', adopt)
    return () => window.removeEventListener('hashchange', adopt)
  }, [adopt])

  const loadShared = useCallback(async (signal: AbortSignal, first: boolean) => {
    if (!token) return
    try {
      const data = asShared(await api('group/shared', { invite: token, signal }))
      if (signal.aborted) return
      if (!data) throw new Error('Could not read the group order. Please try again.')
      setShared(data); setGuestState('ready'); setGuestErr('')
    } catch (e) {
      if (aborted(e)) return
      if (e instanceof ApiError && ENDED.has(e.status)) {
        setGuestState('ended'); setGuestErr('This group link has expired or was revoked. Ask the host for a new one.')
        return
      }
      if (first || (e instanceof ApiError && e.status === 401)) {
        setGuestErr(fail(e))
        if (first) setGuestState(s => s === 'ready' ? s : 'ended')
      }
    }
  }, [token])

  useEffect(() => {
    if (!token) return
    const ctl = new AbortController()
    void loadShared(ctl.signal, true)
    return () => ctl.abort()
  }, [token, loadShared])

  // Keep the shared cart fresh (and notice revocation) while the dialog is open.
  useEffect(() => {
    if (!token || !open || guestState !== 'ready') return
    const ctl = new AbortController()
    const id = window.setInterval(() => { if (!document.hidden && !adding) void loadShared(ctl.signal, false) }, POLL_MS)
    return () => { ctl.abort(); window.clearInterval(id) }
  }, [token, open, guestState, adding, loadShared])

  async function add(dish: Dish) {
    if (!token || adding) return
    const quantity = qty[dish.id] ?? 1
    setAdding(true); setGuestMsg(''); setGuestErr('')
    try {
      const data = asCart(await api('group/shared/items', { method: 'POST', invite: token, body: { dish_id: dish.id, quantity } }))
      if (!data) throw new Error('Could not add that item. Please try again.')
      setShared(s => s && { ...s, cart: data })
      setGuestMsg(`Added ${quantity} × ${dish.name} to the shared cart.`)
    } catch (e) {
      // It may have reached the host's cart all the same, so show how that stands before the next try.
      // Only a failed read of the invite ends the session; a dish can be unavailable on its own.
      await loadShared(new AbortController().signal, false)
      setGuestErr(now => now || fail(e))
    } finally { setAdding(false) }
  }

  function leave() {
    heldInvite = null
    setToken(null); setOpen(false); setShared(null); setGuestState('idle')
    setGuestMsg(''); setGuestErr(''); setQty({})
  }

  const step = (id: string, delta: number) =>
    setQty(q => ({ ...q, [id]: Math.min(MAX_QTY, Math.max(1, (q[id] ?? 1) + delta)) }))

  const minutes = invite ? Math.max(0, Math.ceil((invite.expiresAt - now) / 60000)) : 0
  const hasItems = cartLines(cart).length > 0

  return <>
    {hostState !== 'out' && (
      <section className="grp" aria-labelledby={uid + '-host'}>
        <h3 id={uid + '-host'} className="grp-h"><Icon name="group" />Group order</h3>
        {hostState === 'loading' ? <p className="grp-muted">Checking group order…</p> : <>
          {!active && <p className="grp-muted">Let someone in your city add dishes to your cart. Only you can check out.</p>}
          {active && invite && <>
            <p className="grp-muted">Anyone with this link can add items. Expires in about {minutes} min or when you check out.</p>
            <input ref={linkRef} className="grp-link" readOnly value={shareUrl} aria-label="Group invite link" onFocus={e => e.currentTarget.select()} />
          </>}
          {active && !invite && <p className="grp-muted">A group link is active. For safety it can’t be shown again; revoke it to make a new one.</p>}
          <div className="grp-actions">
            {!active && <button type="button" className="grp-btn grp-main" disabled={busy || pending || !hasItems} onClick={() => void create()}>{pending && <span className="spin" />}Start group order</button>}
            {active && invite && <button type="button" className="grp-btn grp-main" disabled={pending} onClick={() => void copy()}><Icon name="copy" />Copy link</button>}
            {active && <button type="button" className="grp-btn" disabled={pending} onClick={() => void revoke()}>Revoke link</button>}
          </div>
          {!active && !hasItems && <p className="grp-muted">Add something to your cart to start a group order.</p>}
        </>}
        <p className="grp-note" aria-live="polite">{hostMsg}</p>
        {(hostErr || hostState === 'error') && <p className="grp-err" role="alert">{hostErr || 'Group ordering is unavailable right now.'}</p>}
        {hostState === 'error' && <div className="grp-actions"><button type="button" className="grp-btn" onClick={() => void load(false)}>Reload group order</button></div>}
      </section>
    )}

    {token && !open && (
      <section className="grp grp-guest" aria-label="Group order you joined">
        <h3 className="grp-h">Joined group order</h3>
        <p className="grp-muted">Items you add go to the host’s cart, not yours.</p>
        <div className="grp-actions">
          <button type="button" className="grp-btn grp-main" onClick={() => setOpen(true)}>Open group order</button>
          <button type="button" className="grp-btn" onClick={leave}>Leave</button>
        </div>
      </section>
    )}
    {!token && guestErr && <p className="grp-err" role="alert">{guestErr}</p>}

    {token && open && (
      <Modal titleId={titleId} onClose={() => setOpen(false)}>
        <header className="grp-mhead">
          <h2 id={titleId} className="grp-title">Group order</h2>
          <button type="button" className="grp-btn grp-x" aria-label="Close group order" title="Close" onClick={() => setOpen(false)}><Icon name="close" /></button>
        </header>
        <p className="grp-note">You’re adding to the host’s cart, not your own. You can add items but not remove them. Invite links expire after 1 hour.</p>
        {guestState === 'loading' && <p className="grp-muted">Loading the group order…</p>}
        {guestState === 'ended' && <p className="grp-err" role="alert">{guestErr || 'This group link has expired or was revoked.'}</p>}
        {guestState === 'ready' && shared && <>
          <h3 className="grp-h">Shared cart</h3>
          <CartList cart={shared.cart} empty="Nothing in the shared cart yet." />
          <h3 className="grp-h">Menu · {shared.menu.name}</h3>
          {shared.menu.dishes.length === 0 ? <p className="grp-muted">No dishes are available for this group.</p> :
            <ul className="grp-menu">
              {shared.menu.dishes.map(d => {
                const q = qty[d.id] ?? 1
                return (
                  <li key={d.id}>
                    <div className="grp-dish">
                      <span className="grp-dname">{d.name}</span>
                      <small>{[d.id, d.veg_type && label(d.veg_type), typeof d.spice_level === 'number' ? `spice ${d.spice_level}` : '', money(d.price)].filter(Boolean).join(' · ')}</small>
                    </div>
                    <div className="grp-step" role="group" aria-label={`Quantity for ${d.name}`}>
                      <button type="button" className="grp-btn" disabled={q <= 1} aria-label={`Decrease quantity of ${d.name}`} onClick={() => step(d.id, -1)}><Icon name="minus" size={16} /></button>
                      <span aria-live="polite">{q}</span>
                      <button type="button" className="grp-btn" disabled={q >= MAX_QTY} aria-label={`Increase quantity of ${d.name}`} onClick={() => step(d.id, 1)}><Icon name="plus" size={16} /></button>
                    </div>
                    <button type="button" className="grp-btn grp-main grp-add" disabled={adding} aria-label={`Add ${q} ${d.name} to group cart`} onClick={() => void add(d)}>{adding ? '…' : 'Add'}</button>
                  </li>
                )
              })}
            </ul>}
          <p className="grp-note" aria-live="polite">{guestMsg}</p>
          {guestErr && <p className="grp-err" role="alert">{guestErr}</p>}
        </>}
        <footer className="grp-mfoot">
          <button type="button" className="grp-btn" onClick={() => setOpen(false)}>Close</button>
          <button type="button" className="grp-btn" onClick={leave}>Leave group</button>
        </footer>
      </Modal>
    )}
  </>
}
