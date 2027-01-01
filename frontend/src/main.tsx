import { useEffect, useRef, useState, type FormEvent } from 'react'
import { createRoot } from 'react-dom/client'
import './theme.css'
import './style.css'
import { Connect, type Asking } from './Connect'
import Genie from './Genie'
import { Icon } from './Icon'
import { forget } from './place'
import { byTouch, useBack } from './phone'
import { readTaste, TasteQuestions, type Likes } from './Taste'
import { applyTheme, savedTheme } from './theme'

const cities = ['Bengaluru', 'Chennai', 'Delhi', 'Hyderabad', 'Mumbai', 'Pune']
const diets = { veg: 'Vegetarian', jain: 'Jain', eggetarian: 'Eggetarian', nonveg: 'Non-vegetarian' }
const allergens = { dairy: 'Dairy', egg: 'Egg', gluten: 'Gluten', peanut: 'Peanut', shellfish: 'Shellfish', soy: 'Soy', tree_nut: 'Tree nuts' }

type Profile = {
  address: string
  diet: keyof typeof diets
  budget: number
  city: string
  allergens: string[]
  latitude?: number | null
  longitude?: number | null
  preferences?: Likes
}

/** Set while ChatGPT, Claude or another app waits for an answer on this page. */
const question = location.pathname === '/connect' ? location.hash.slice(1) : ''

const OFFLINE = 'Could not reach Twiggy. Check your connection and try again.'

async function request(path: string, method = 'GET', body?: unknown) {
  const response = await fetch('/api/' + path, {
    method, headers: { 'Content-Type': 'application/json', 'X-Twiggy-Client': 'web' },
    body: JSON.stringify(body)
  }).catch(() => { throw new Error(OFFLINE) })
  if (response.status === 204) return
  const result = await response.json().catch(() => null)
  if (response.status === 401 && path !== 'auth/login') return null
  if (!response.ok) {
    const detail = result?.detail
    throw new Error(Array.isArray(detail) ? detail[0].msg : detail || 'Could not reach Twiggy. Please try again.')
  }
  return result
}

function Preferences({ profile, toTaste }: { profile?: Profile; toTaste: boolean }) {
  return <>
    <section aria-labelledby="food-title">
    <h2 id="food-title">Delivery and food rules</h2>
    <p>Genie never adds a dish that breaks your diet or has an allergen you avoid.</p>
    <label>City<select name="city" defaultValue={profile?.city} required>
      {cities.map(city => <option key={city}>{city}</option>)}
    </select></label>
    <label>Delivery address<input name="address" maxLength={250} required pattern=".*\S.*" autoComplete="street-address" placeholder="Flat, street and locality" defaultValue={profile?.address} /></label>
    <div className="pair">
      <label>Diet<select name="diet" required defaultValue={profile?.diet ?? 'veg'}>
        {Object.entries(diets).map(([id, label]) => <option value={id} key={id}>{label}</option>)}
      </select></label>
      <label>Budget (₹)<input type="number" name="budget" min="1" max="2147483647" defaultValue={profile?.budget ?? 500} required /></label>
    </div>
    <fieldset><legend>Allergens to avoid</legend>
      {Object.entries(allergens).map(([id, label]) => <label className="choice" key={id}>
        <input type="checkbox" name="allergens" value={id} defaultChecked={profile?.allergens.includes(id)} /><Icon name="check" size={16} />{label}
      </label>)}
    </fieldset>
    </section>
    <TasteQuestions likes={profile?.preferences} focus={toTaste} />
    <details className="more"><summary><Icon name="chevron" />Delivery coordinates (optional)</summary>
      <p className="hint">Enter both for a more precise travel estimate. Otherwise we use a city reference point.</p>
      <div className="pair">{(['latitude','longitude'] as const).map((field, index) =>
        <label key={field}>{index ? 'Longitude' : 'Latitude'}<input type="number" step="any" min={index ? -180 : -90} max={index ? 180 : 90} name={field} defaultValue={profile?.[field] ?? ''} /></label>)}</div>
    </details>
  </>
}

/** A password field whose text can be shown, to check it on a small keyboard. */
function Password({ login }: { login: boolean }) {
  const [shown, setShown] = useState(false)
  return <div className="secret">
    <label>Password<input type={shown ? 'text' : 'password'} name="password" autoComplete={login ? 'current-password' : 'new-password'}
      minLength={10} maxLength={128} required aria-describedby={login ? undefined : 'password-hint'} /></label>
    <button type="button" aria-pressed={shown} onClick={() => setShown(s => !s)}>{shown ? 'Hide' : 'Show'}<span className="sr"> password</span></button>
  </div>
}

function App() {
  const [mode, setMode] = useState<'loading'|'login'|'signup'|'profile'|'chat'|'lost'>('loading')
  const [profile, setProfile] = useState<Profile>()
  const [message, setMessage] = useState('')
  const [saved, setSaved] = useState('')
  const [busy, setBusy] = useState<'' | 'demo' | 'form' | 'logout'>('')
  const [toTaste, setToTaste] = useState(false)
  const [asking, setAsking] = useState<Asking>()
  const [ended, setEnded] = useState('')
  const editing = mode === 'profile'
  const toChat = () => { setSaved(''); setMode('chat') }
  useBack(editing && byTouch(), toChat)
  const login = mode === 'login'
  const title = useRef<HTMLHeadingElement>(null)
  const seen = useRef(mode)

  // A new page starts at its title, so the keyboard and a screen reader start there too.
  useEffect(() => {
    if (seen.current !== 'loading' && seen.current !== mode && !toTaste) title.current?.focus()
    seen.current = mode
  }, [mode, toTaste])

  function fail(error: unknown) {
    setMessage(error instanceof Error ? error.message : 'Please try again.')
  }
  function signedOut() {
    forget()
    setMode('login')
    setProfile(undefined)
  }
  useEffect(() => {
    async function start() {
      if (location.pathname === '/connect') {
        const app = question ? await request('connect/' + encodeURIComponent(question)).catch(() => null) : null
        if (!app) return setMode('lost')
        setAsking(app)
      }
      const data = await request('profile')
      if (!data) return signedOut()
      setProfile(data)
      setMode('chat')
    }
    start().catch(error => { signedOut(); fail(error) })
  }, [])

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    const field = (name: string) => String(form.get(name) ?? '')
    const preferences = {
      address: field('address').trim(), city: field('city'), diet: field('diet'),
      budget: Number(field('budget')), allergens: form.getAll('allergens'),
      latitude: field('latitude') ? Number(field('latitude')) : null,
      longitude: field('longitude') ? Number(field('longitude')) : null,
      preferences: login ? undefined : readTaste(form)
    }
    if ((preferences.latitude === null) !== (preferences.longitude === null)) {
      return setMessage('Enter both coordinates or leave both blank.')
    }
    setBusy('form')
    setMessage('')
    try {
      const data = editing
        ? await request('profile', 'PUT', preferences)
        : await request('auth/' + mode, 'POST', {
            email: field('email'), password: field('password'), profile: login ? undefined : preferences
          })
      if (!data) {
        signedOut()
        return setMessage('Session expired. Please sign in again.')
      }
      setProfile(editing ? data : data.profile)
      setMode('chat')
      setSaved(editing ? 'Preferences saved.' : '')
    } catch (error) { fail(error) }
    finally { setBusy('') }
  }

  async function demo() {
    setBusy('demo')
    setMessage('')
    try {
      const data = await request('auth/demo', 'POST')
      setProfile(data.profile)
      setSaved('')
      setMode('chat')
    } catch (error) { fail(error) }
    finally { setBusy('') }
  }

  async function logout() {
    setBusy('logout')
    try {
      await request('auth/logout', 'POST')
      if (!asking) history.replaceState(null, '', location.pathname) // The open chat belongs to this account.
      signedOut()
      setMessage('')
    } catch (error) { fail(error) }
    finally { setBusy('') }
  }

  async function answer(allow: boolean) {
    setBusy('form')
    setMessage('')
    try {
      const data = await request('connect/' + encodeURIComponent(question), 'POST', { allow })
      if (data) return location.replace(data.redirect) // The page is leaving. Back must not return to a used question.
      signedOut()
      setMessage('Your session expired. Please sign in again.')
    } catch (error) { fail(error) }
    setBusy('')
  }

  async function disconnect() {
    setEnded('')
    try {
      await request('connect', 'DELETE')
      setEnded('No app can use your account now.')
    } catch (error) { setEnded(error instanceof Error ? error.message : 'Please try again.') }
  }

  if (mode === 'lost') return <main className="splash">
    <img alt="" src="/tiffin.svg" width="112" height="98" />
    <h1>This request has expired</h1>
    <p>Go back to your app and connect Twiggy again.</p>
    <a href="/">Open Twiggy Genie</a>
  </main>
  if (mode === 'chat' && profile && !asking) return <Genie profile={profile} saved={saved}
    onProfile={taste => { setMessage(''); setToTaste(Boolean(taste)); setMode('profile') }} onLogout={logout}/>
  if (mode === 'loading') return <main className="splash">
    <img alt="" src="/tiffin.svg" width="112" height="98" />
    <p role="status"><span className="spin" />Checking your account…</p>
  </main>
  return <main className={'door door-' + mode}>
    {!editing && <aside>
      <strong className="door-name">Twiggy Genie</strong>
      <img alt="" src="/tiffin.svg" width="320" height="281" />
      <h2>What’s in your dabba?</h2>
      <ul className="door-points">
        <li><Icon name="shield" />Checks every dish for your diet and allergies</li>
        <li><Icon name="check" />Orders only after you say yes</li>
        <li><Icon name="mic" />Type, or talk in 20 languages</li>
      </ul>
    </aside>}
    <article>
        {mode === 'chat' && asking && profile ? <Connect asking={asking} busy={Boolean(busy)} message={message} onSwitch={logout} onAnswer={answer}
          account={`${profile.city}, ${diets[profile.diet]}, up to ₹${profile.budget}`} /> :
        <form key={mode} onSubmit={submit}>
          {asking && <p className="door-ask"><Icon name="shield" />Sign in to connect {asking.app} to Twiggy.</p>}
          {editing && <button type="button" className="link back" onClick={toChat}><Icon name="back" />Back to Genie</button>}
          <h1 ref={title} tabIndex={-1}>{editing ? 'Your food profile' : login ? 'Welcome back' : 'Create your account'}</h1>
          {!editing && <>
            <button type="button" className="big main demo" disabled={Boolean(busy)} onClick={demo}>
              {busy === 'demo' && <span className="spin" />}
              <span>{busy === 'demo' ? 'Setting up your demo…' : 'Try the demo'}<small>One tap. A fresh test account, no email needed.</small></span>
            </button>
            <p className="or">or use your email</p>
            <label>Email<input type="email" name="email" autoComplete="email" required placeholder="you@example.com" /></label>
            <Password login={login} />
            {!login && <p className="hint" id="password-hint">At least 10 characters.</p>}
          </>}
          {!login && <Preferences profile={profile} toTaste={editing && toTaste} />}
          {editing && <section aria-labelledby="apps-title">
            <h2 id="apps-title">Connected apps</h2>
            <p>ChatGPT, Claude or another app that you allowed can use your cart and orders for 7 days.</p>
            <button type="button" className="big" onClick={disconnect}>Disconnect all apps</button>
            <p className="hint" role="status">{ended}</p>
          </section>}
          <div className="door-foot">
            {message && <div className="door-msg" role="alert"><Icon name="alert" />{message}</div>}
            {editing && <p className="hint">A change above “Your taste” clears the cart. Any change cancels a pending checkout confirmation.</p>}
            <button disabled={Boolean(busy)} type="submit" className={editing ? 'big main' : 'big'}>
              {busy === 'form' && <span className="spin" />}
              {busy === 'form' ? 'Please wait…' : editing ? 'Save preferences' : login ? 'Sign in' : 'Create account'}</button>
          </div>
          <button disabled={Boolean(busy)} type="button" className="link" onClick={editing ? logout : () => { setMessage(''); setMode(login ? 'signup' : 'login') }}>
            {editing ? 'Sign out' : login ? 'New here? Create an account' : 'Already registered? Sign in'}
          </button>
        </form>}
    </article>
  </main>
}
applyTheme(savedTheme())
createRoot(document.getElementById('root')!).render(<App />)
