import { useEffect, useRef } from 'react'
import { cartLines, kitchenNote, label, money, type Cart } from './chats'
import { GroupOrder } from './GroupOrder'
import { Icon } from './Icon'

type Props = {
  cart: Cart | null
  busy: boolean
  /** On a phone the cart is a sheet that opens from the bottom. */
  sheet: boolean
  open: boolean
  onClose: () => void
  onSend: (text: string) => void
  onRefresh: () => void
}

export function CartPanel({ cart, busy, sheet, open, onClose, onSend, onRefresh }: Props) {
  const lines = cartLines(cart)
  const close = useRef<HTMLButtonElement>(null)
  useEffect(() => { if (sheet && open) close.current?.focus({ preventScroll: true }) }, [sheet, open])

  return (
    <aside className={'g-cart' + (open ? ' g-open' : '')} aria-label="Your cart" role={sheet ? 'dialog' : undefined}>
      <div className="g-cart-head">
        <h2>Your cart</h2>
        <button ref={close} type="button" className="g-icon g-sheet-only" aria-label="Close cart" onClick={onClose}><Icon name="close" /></button>
      </div>
      {lines.length === 0 ? (
        <p className="g-muted">Nothing yet. Ask Genie to add something.</p>
      ) : (
        <>
          <ul className="g-lines">
            {lines.map(l => (
              <li key={l.dish_id}>
                <div className="g-lname">{l.name}<small>{l.dish_id}{l.unit_price ? ` · ${money(l.unit_price)} each` : ''}</small>
                  {l.taste && <small className="g-taste">{label(l.taste)}</small>}</div>
                <div className="g-step">
                  <button type="button" disabled={busy} aria-label={`Decrease ${l.name}`} onClick={() => onSend(l.quantity > 1 ? `set ${l.dish_id} to ${l.quantity - 1}` : `remove ${l.dish_id}`)}>−</button>
                  <span aria-label={`Quantity ${l.quantity}`}>{l.quantity}</span>
                  <button type="button" disabled={busy} aria-label={`Increase ${l.name}`} onClick={() => onSend(`set ${l.dish_id} to ${l.quantity + 1}`)}>+</button>
                </div>
                <button type="button" className="g-rm" disabled={busy} aria-label={`Remove ${l.name}`} onClick={() => onSend(`remove ${l.dish_id}`)}>Remove</button>
              </li>
            ))}
          </ul>
          {kitchenNote(cart) && <p className="g-taste">{kitchenNote(cart)}</p>}
          <dl className="g-sum">
            <div><dt>Total</dt><dd>{money(cart?.total ?? 0)}</dd></div>
            <div><dt>ETA</dt><dd>{cart?.eta_minutes ?? 0} min</dd></div>
          </dl>
          <button type="button" className="g-primary" disabled={busy} onClick={() => { onClose(); onSend('preview order') }}>Preview order</button>
        </>
      )}
      <GroupOrder busy={busy} onRefresh={onRefresh} />
    </aside>
  )
}
