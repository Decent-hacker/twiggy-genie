import { useState } from 'react'
import { cartLines, kitchenNote, label, levels, money, type Cart, type Dish, type Turn } from './chats'
import { Icon } from './Icon'
import { findLanguage } from './languages'
import { TextBox } from './TextBox'

type Props = {
  turn: Turn
  /** The message with dish names in place of codes such as D0001. */
  shown: string
  last: boolean
  busy: boolean
  canConfirm: boolean
  chips: { label: string; text: string }[]
  playing: string
  onPlay?: (id: string, text: string, locale?: string) => void
  onSend: (text: string) => void
  onEdit: (turn: Turn, text: string) => void
  onRewind: (turn: Turn) => void
}

const SPICE = ['Not spicy', 'Very mild', 'Mild', 'Medium', 'Hot', 'Very hot']
const DIET: Record<string, string> = { veg: 'Veg', jain: 'Jain', egg: 'Egg', eggetarian: 'Egg', nonveg: 'Non-veg' }

export function Message({ turn, shown, last, busy, canConfirm, chips, playing, onPlay, onSend, onEdit, onRewind }: Props) {
  const [draft, setDraft] = useState<string>()
  const [copied, setCopied] = useState(false)
  const [sure, setSure] = useState(false)
  const language = findLanguage(turn.language)
  const thinking = busy && last && !turn.text
  const ready = turn.id && !(busy && last)
  // The dishes are shown as cards below, so their numbered lines are not repeated.
  const text = turn.cards ? turn.text.replace(/^[\u2066-\u2069]*[1-3]\. .*₹.*$\n?/gm, '').trim() : turn.text

  function copy() {
    navigator.clipboard.writeText(turn.text).then(() => {
      setCopied(true)
      setTimeout(() => setCopied(false), 1500)
    }, () => { /* The browser refused. The text can still be selected. */ })
  }
  function save() {
    const message = draft?.trim()
    if (!message || busy) return
    setDraft(undefined)
    onEdit(turn, message)
  }

  return <>
    <div className="g-msg g-user">
      {draft === undefined ? <>
        <p className="g-text" dir="auto">{shown}</p>
        {turn.id && !sure && <div className="g-tools">
          {/* This one also works while Genie is answering, because it stops the reply first. */}
          <button type="button" className="g-icon" aria-label="Rewind to here"
            title={'Rewind to here\nStops Genie and takes this message and everything after it out of the chat.'}
            onClick={() => last ? onRewind(turn) : setSure(true)}><Icon name="rewind" /></button>
          <button type="button" className="g-icon" aria-label="Edit message" title="Edit message" disabled={busy}
            onClick={() => setDraft(turn.message)}><Icon name="edit" /></button>
        </div>}
        {sure && <div className="g-edit" role="group" aria-label="Rewind to here"
          onKeyDown={e => { if (e.key === 'Escape') setSure(false) }}>
          <p className="g-note">This message and everything after it will be taken out, and your cart goes back to this point. Placed orders stay.</p>
          <div className="g-row">
            <button type="button" onClick={() => setSure(false)}>Cancel</button>
            <button type="button" className="g-primary" autoFocus onClick={() => { setSure(false); onRewind(turn) }}>Rewind</button>
          </div>
        </div>}
      </> : (
        <form className="g-edit" onSubmit={e => { e.preventDefault(); save() }}>
          <TextBox autoFocus aria-label="Edit your message" value={draft} onChange={e => setDraft(e.target.value)}
            onSubmit={save} onKeyDown={e => { if (e.key === 'Escape') setDraft(undefined) }} />
          <p className="g-note">Later messages will be removed and your cart goes back to this point. Placed orders stay.</p>
          <div className="g-row">
            <button type="button" onClick={() => setDraft(undefined)}>Cancel</button>
            <button type="submit" className="g-primary" disabled={busy || !draft.trim()}>Send</button>
          </div>
        </form>
      )}
    </div>

    <div className={'g-msg g-genie' + (turn.error ? ' g-err' : '')}>
      {turn.notes.map(note => <p className="g-note" key={note} dir="auto" lang={turn.language}>{note}</p>)}
      {turn.orders.filter(o => o.kept).map(o => <OrderCard key={o.order_id} order={o} />)}
      {turn.tools.length > 0 && (
        <ul className="g-trace" aria-label="Tool activity">
          {turn.tools.map((t, k) => (
            <li key={k}><span className="g-tool">{t.name.replace(/_/g, ' ')}</span><span>{t.summary}</span></li>
          ))}
        </ul>
      )}
      {thinking && <div className="g-dots" role="status" aria-label="Genie is thinking"><i /><i /><i /></div>}
      {text && <p className="g-text" dir={language?.rtl ? 'rtl' : 'auto'} lang={turn.language ?? 'en'}>{text}</p>}
      {turn.cards && (
        <ul className="g-dishes" aria-label="Dishes">
          {turn.cards.dishes.map((dish, i) => (
            <DishCard key={dish.id} dish={dish} busy={busy} action={turn.cards?.swap ? 'Swap' : 'Add'}
              onPick={() => onSend(last ? `option ${i + 1}` : `add ${dish.id}`)} />
          ))}
        </ul>
      )}
      {turn.preview && <CartCard cart={turn.preview} title="Order preview" />}
      {canConfirm && (
        <div className="g-confirm" role="group" aria-label="Confirm order">
          <span>Place this order?</span>
          <button type="button" className="g-yes" onClick={() => onSend('Yes')}>Yes</button>
          <button type="button" className="g-no" onClick={() => onSend('No')}>No</button>
        </div>
      )}
      {turn.orders.filter(o => !o.kept).map((o, i) => <OrderCard key={i} order={o} />)}
      {turn.stopped && <p className="g-note">Stopped</p>}
      {ready && turn.text && (
        <div className="g-tools">
          <button type="button" className="g-icon" aria-label={copied ? 'Copied' : 'Copy reply'} title="Copy" onClick={copy}>
            <Icon name="copy" />{copied && <span>Copied</span>}</button>
          {/* Trying a placed order again would only ask for a new preview. */}
          {!turn.orders.some(o => !o.kept) && <button type="button" className="g-icon" aria-label="Try again" title="Try again"
            disabled={busy} onClick={() => onEdit(turn, turn.message)}><Icon name="retry" /></button>}
          {onPlay && <button type="button" className="g-icon" title="Read aloud" aria-label={playing === turn.id ? 'Stop reading' : 'Read aloud'}
            aria-pressed={playing === turn.id} onClick={() => onPlay(turn.id!, turn.text, language?.locale)}><Icon name="sound" /></button>}
        </div>
      )}
      {ready && last && turn.taste && !turn.stopped && (
        <div className="g-quick g-tastes" role="group" aria-label={`How ${turn.taste.kind} should ${turn.taste.dish} be?`}>
          {Object.values(levels(turn.taste.kind)).map(answer => (
            <button key={answer} type="button" disabled={busy} onClick={() => onSend(answer)}>{answer}</button>
          ))}
        </div>
      )}
      {ready && last && turn.seasoned && !turn.stopped && <Seasoned {...turn.seasoned} busy={busy} onSend={onSend} />}
      {ready && last && !turn.taste && chips.length > 0 && (
        <div className="g-quick" role="group" aria-label="Suggested next steps">
          {chips.map(c => <button key={c.label} type="button" disabled={busy} onClick={() => onSend(c.text)}>{c.label}</button>)}
        </div>
      )}
    </div>
  </>
}

/** Says that the answer came from the profile, and offers the other two for this dish. */
function Seasoned({ kind, dish, level, busy, onSend }: NonNullable<Turn['seasoned']> & Pick<Props, 'busy' | 'onSend'>) {
  const answers = levels(kind)
  return (
    <div className="g-quick g-tastes" role="group" aria-label={`Change how ${kind} ${dish} should be`}>
      <span className="g-muted">{answers[level]}, from your profile. Only this time:</span>
      {Object.values(answers).filter(answer => answer !== answers[level]).map(answer => (
        <button key={answer} type="button" disabled={busy} onClick={() => onSend(answer)}>{answer}</button>
      ))}
    </div>
  )
}

function DishCard({ dish, action, busy, onPick }: { dish: Dish; action: string; busy: boolean; onPick: () => void }) {
  return (
    <li className="g-dish">
      <span className={'g-diet' + (dish.diet === 'nonveg' ? ' g-nonveg' : dish.diet.startsWith('egg') ? ' g-egg' : '')}>{DIET[dish.diet] ?? label(dish.diet)}</span>
      <strong>{dish.name}</strong>
      <span className="g-muted">{dish.restaurant}</span>
      {dish.favourite && <span className="g-fav">Food you like</span>}
      <span className="g-facts">{money(dish.price)} · {dish.eta_minutes} min</span>
      <span className="g-spice">{SPICE[dish.spice_level]}<span aria-hidden="true">{'●'.repeat(dish.spice_level)}{'○'.repeat(5 - dish.spice_level)}</span></span>
      <button type="button" className="g-primary" disabled={busy} aria-label={`${action} ${dish.name}`} onClick={onPick}>{action}</button>
    </li>
  )
}

function OrderCard({ order }: { order: Turn['orders'][number] }) {
  return (
    <div className="g-order">
      <strong>Order {order.order_id}</strong>
      <span className="g-row">
        <span className="g-status">{label(order.status)}</span>
        {order.kept && order.status !== 'CANCELLED' && <span className="g-kept">Still placed</span>}
      </span>
      <CartCard cart={order} />
    </div>
  )
}

function CartCard({ cart, title }: { cart: Cart; title?: string }) {
  return (
    <div className="g-card">
      {title && <h3>{title}</h3>}
      <ul>
        {cartLines(cart).map(l => (
          <li key={l.dish_id}><span>{l.quantity} × {l.name}{l.taste && <small className="g-taste">{label(l.taste)}</small>}</span><span>{l.subtotal ? money(l.subtotal) : ''}</span></li>
        ))}
      </ul>
      {kitchenNote(cart) && <p className="g-taste">{kitchenNote(cart)}</p>}
      <div className="g-card-total"><span>Total · {cart.eta_minutes} min</span><strong>{money(cart.total)}</strong></div>
    </div>
  )
}
