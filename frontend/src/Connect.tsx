import { useEffect, useRef } from 'react'
import { Icon } from './Icon'

/** Another app that asks to use this account. The server names it by its address. */
export type Asking = { app: string; host: string }
type Props = { asking: Asking; account: string; busy: boolean; message: string; onAnswer: (allow: boolean) => void; onSwitch: () => void }

/** The question between ChatGPT or Claude and the user's account. Only a click on Allow connects them. */
export function Connect({ asking: { app, host }, account, busy, message, onAnswer, onSwitch }: Props) {
  const here = app.startsWith('an app')
  const title = useRef<HTMLHeadingElement>(null)
  useEffect(() => title.current?.focus(), [])
  return (
    <form onSubmit={e => { e.preventDefault(); onAnswer(true) }}>
      <h1 tabIndex={-1} ref={title}>Connect {app}?</h1>
      <p>It will use your Twiggy account ({account}).</p>
      <section aria-labelledby="can-title">
        <h2 id="can-title">It will be able to</h2>
        <ul className="can">
          <li><Icon name="check" />Search restaurants and menus</li>
          <li><Icon name="check" />See and change your cart</li>
          <li><Icon name="check" />Place, track and cancel simulated orders</li>
        </ul>
        <p className="hint">It cannot change your diet, allergens or budget, and Twiggy still checks every dish against them.
          It is told to show you the total and wait for your yes. Twiggy cannot see if it does.</p>
      </section>
      <p className="hint">You will go back to <strong>{host}</strong>.{here && ' Allow this only if you started it yourself.'} The access
        ends after 7 days. You can end it sooner in your Twiggy profile.</p>
      {message && <div className="door-msg" role="alert"><Icon name="alert" />{message}</div>}
      <button type="submit" className="big main" disabled={busy}>{busy && <span className="spin" />}Allow</button>
      <button type="button" className="big" disabled={busy} onClick={() => onAnswer(false)}>Cancel</button>
      <button type="button" className="link" disabled={busy} onClick={onSwitch}>Use another account</button>
    </form>
  )
}
