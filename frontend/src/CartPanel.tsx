import { useEffect, useRef, type TouchEvent } from 'react'
import { cartLines, kitchenNote, label, money, type Cart } from './chats'
import { GroupOrder } from './GroupOrder'
import { Icon } from './Icon'

type Props = {
  cart: Cart | null
  /** The cart could not be loaded. Only shown while there is none. */
  failed: boolean
  busy: boolean
  /** On a phone the cart is a sheet that opens from the bottom. */
  sheet: boolean
  open: boolean
  onClose: () => void
  /** Changes the cart. The chat stays where the user is reading. */
  onChange: (text: string) => void
  onPreview: () => void
  onReload: () => void
  onRefresh: () => void
}

export function CartPanel({ cart, failed, busy, sheet, open, onClose, onChange, onPreview, onReload, onRefresh }: Props) {
  const lines = cartLines(cart)
  const count = lines.reduce((n, l) => n + l.quantity, 0)
  const close = useRef<HTMLButtonElement>(null)
  useEffect(() => { if (sheet && open) close.current?.focus({ preventScroll: true }) }, [sheet, open])
  // The buttons are off while Genie changes the cart. After that, the focus goes back to the one that was pressed.
  const pressed = useRef<HTMLButtonElement>(null)
  useEffect(() => {
    if (busy || !pressed.current) return
    const back = pressed.current.isConnected ? pressed.current : close.current
    pressed.current = null
    if (document.activeElement === document.body) back?.focus({ preventScroll: true })
  }, [busy])

  // A finger that pulls the sheet down closes it. Its content still scrolls, so the pull starts only at its top.
  const pull = useRef<{ from: number; by: number } | null>(null)
  function pullStart(e: TouchEvent<HTMLElement>) {
    const free = sheet && e.touches.length === 1 && e.currentTarget.scrollTop <= 0 && !(e.target as Element).closest('dialog, input')
    pull.current = free ? { from: e.touches[0].clientY, by: 0 } : null
  }
  function pullMove(e: TouchEvent<HTMLElement>) {
    const panel = e.currentTarget
    if (!pull.current) return
    pull.current.by = panel.scrollTop > 0 ? 0 : Math.max(0, e.touches[0].clientY - pull.current.from)
    panel.style.transition = 'none'
    panel.style.transform = `translateY(${pull.current.by}px)`
  }
  function pullEnd(e: TouchEvent<HTMLElement>) {
    const far = e.type === 'touchend' && (pull.current?.by ?? 0) > 80
    pull.current = null
    e.currentTarget.style.transition = e.currentTarget.style.transform = ''
    if (far) onClose()
  }

  return (
    <aside className={'g-cart' + (open ? ' g-open' : '')} aria-label="Your cart" aria-busy={busy} role={sheet ? 'dialog' : undefined} aria-modal={sheet && open || undefined}
      onTouchStart={pullStart} onTouchMove={pullMove} onTouchEnd={pullEnd} onTouchCancel={pullEnd}>
      <div className="g-cart-head">
        <h2>Your cart</h2>{count > 0 && <span className="g-count">{count} {count === 1 ? 'item' : 'items'}</span>}
        <button ref={close} type="button" className="g-icon g-sheet-only" aria-label="Close cart" title="Close cart" onClick={onClose}><Icon name="close" /></button>
      </div>
      {!cart ? failed
        ? <div className="g-nocart"><p role="alert">Could not load your cart.</p><button type="button" onClick={onReload}>Reload cart</button></div>
        : <div className="g-cart-wait" role="status"><span className="sr">Loading your cart…</span><span className="skel" /><span className="skel" /></div>
      : lines.length === 0 ? (
        <div className="g-nocart"><Icon name="cart" size={30} /><p className="g-muted">Nothing yet. Ask Genie to add something.</p></div>
      ) : (
        <div className="g-slip">
          <ul className="g-lines" onClick={e => { pressed.current = (e.target as Element).closest('button') }}>
            {lines.map(l => (
              <li key={l.dish_id}>
                <div className="g-lname">{l.name}<small>{l.dish_id}{l.unit_price ? ` · ${money(l.unit_price)} each` : ''}</small>
                  {l.taste && <small className="g-taste">{label(l.taste)}</small>}</div>
                <span className="g-lsum">{l.subtotal ? money(l.subtotal) : ''}</span>
                <div className="g-step">
                  <button type="button" disabled={busy} aria-label={`Decrease ${l.name}`} onClick={() => onChange(l.quantity > 1 ? `set ${l.dish_id} to ${l.quantity - 1}` : `remove ${l.dish_id}`)}><Icon name="minus" size={16} /></button>
                  <span aria-label={`Quantity ${l.quantity}`}>{l.quantity}</span>
                  <button type="button" disabled={busy} aria-label={`Increase ${l.name}`} onClick={() => onChange(`set ${l.dish_id} to ${l.quantity + 1}`)}><Icon name="plus" size={16} /></button>
                </div>
                <button type="button" className="g-rm" disabled={busy} aria-label={`Remove ${l.name}`} onClick={() => onChange(`remove ${l.dish_id}`)}>Remove</button>
              </li>
            ))}
          </ul>
          {kitchenNote(cart) && <p className="g-taste">{kitchenNote(cart)}</p>}
          <div className="g-checkout">
            <dl className="g-sum">
              <div><dt>Total</dt><dd>{money(cart.total)}</dd></div>
              <div><dt>Arrives in about</dt><dd>{cart.eta_minutes} min</dd></div>
            </dl>
            <button type="button" className="g-primary" disabled={busy} onClick={onPreview}>Preview order</button>
            <p>Nothing is ordered until you say yes.</p>
          </div>
        </div>
      )}
      <GroupOrder busy={busy} onRefresh={onRefresh} />
    </aside>
  )
}
