import { useEffect, useState, type FormEvent } from 'react'
import { createRoot } from 'react-dom/client'
import './theme.css'
import './style.css'
import Genie from './Genie'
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

async function request(path: string, method = 'GET', body?: unknown) {
  const response = await fetch('/api/' + path, {
    method, headers: { 'Content-Type': 'application/json', 'X-Twiggy-Client': 'web' },
    body: JSON.stringify(body)
  })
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
    <div className="pair">
      <label>City<select name="city" defaultValue={profile?.city} required>
        {cities.map(city => <option key={city}>{city}</option>)}
      </select></label>
      <label>Budget (₹)<input type="number" name="budget" min="1" max="2147483647" defaultValue={profile?.budget ?? 500} required /></label>
    </div>
    <label>Delivery address<input name="address" maxLength={250} required pattern=".*\S.*" autoComplete="street-address" placeholder="Flat, street and locality" defaultValue={profile?.address} /></label>
    <label>Diet<select name="diet" required defaultValue={profile?.diet ?? 'veg'}>
      {Object.entries(diets).map(([id, label]) => <option value={id} key={id}>{label}</option>)}
    </select></label>
    <fieldset><legend>Allergens to avoid</legend>
      {Object.entries(allergens).map(([id, label]) => <label className="choice" key={id}>
        <input type="checkbox" name="allergens" value={id} defaultChecked={profile?.allergens.includes(id)} />{label}
      </label>)}
    </fieldset>
    <TasteQuestions likes={profile?.preferences} focus={toTaste} />
    <details><summary>Delivery coordinates (optional)</summary>
      <p>Enter both for a more precise travel estimate. Otherwise we use a city reference point.</p>
      <div className="pair">{(['latitude','longitude'] as const).map((field, index) =>
        <label key={field}>{index ? 'Longitude' : 'Latitude'}<input type="number" step="any" min={index ? -180 : -90} max={index ? 180 : 90} name={field} defaultValue={profile?.[field] ?? ''} /></label>)}</div>
    </details>
  </>
}

function App() {
  const [mode, setMode] = useState<'loading'|'login'|'signup'|'profile'|'chat'>('loading')
  const [profile, setProfile] = useState<Profile>()
  const [message, setMessage] = useState('')
  const [busy, setBusy] = useState(false)
  const [toTaste, setToTaste] = useState(false)
  const editing = mode === 'profile'
  const login = mode === 'login'

  function fail(error: unknown) {
    setMessage(error instanceof Error ? error.message : 'Please try again.')
  }
  function signedOut() {
    setMode('login')
    setProfile(undefined)
  }
  useEffect(() => {
    request('profile').then(data => {
      if (!data) return signedOut()
      setProfile(data)
      setMode('chat')
    }).catch(error => { signedOut(); fail(error) })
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
    setBusy(true)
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
      setMessage(editing ? 'Preferences saved.' : '')
    } catch (error) { fail(error) }
    finally { setBusy(false) }
  }

  async function demo() {
    setBusy(true)
    setMessage('')
    try {
      const data = await request('auth/demo', 'POST')
      setProfile(data.profile)
      setMode('chat')
    } catch (error) { fail(error) }
    finally { setBusy(false) }
  }

  async function logout() {
    setBusy(true)
    try {
      await request('auth/logout', 'POST')
      history.replaceState(null, '', location.pathname) // The open chat belongs to this account.
      signedOut()
      setMessage('')
    } catch (error) { fail(error) }
    finally { setBusy(false) }
  }

  if (mode === 'chat' && profile) return <Genie profile={profile} onProfile={taste => { setMessage(''); setToTaste(Boolean(taste)); setMode('profile') }} onLogout={logout}/>
  return <main>
    <aside>
      <strong>Twiggy Genie</strong>
      <img alt="" src="/tiffin.svg" />
      <h2>What’s in your dabba?</h2>
      <p>Set your diet, budget and delivery address for your next meal.</p>
    </aside>
    <article>
      {mode === 'loading' ? <p>Checking your account…</p> :
        <form key={mode} onSubmit={submit}>
          <h1>{editing ? 'Your food profile' : login ? 'Welcome back' : 'Create your account'}</h1>
          {!editing && <>
            <button type="button" className="demo" disabled={busy} onClick={demo}>Try the demo<small>One tap. A fresh test account, no email needed.</small></button>
            <p className="or">or use your email</p>
            <label>Email<input type="email" name="email" autoComplete="email" required placeholder="you@example.com" /></label>
            <label>Password<input type="password" name="password" autoComplete={login ? 'current-password' : 'new-password'} minLength={10} maxLength={128} required placeholder="At least 10 characters" /></label>
          </>}
          {!login && <Preferences profile={profile} toTaste={editing && toTaste} />}
          {editing && <p>A change above “Your taste” clears the cart. Any change cancels a pending checkout confirmation.</p>}
          <div role="status">{message}</div>
          <button disabled={busy} type="submit">{busy ? 'Please wait…' : editing ? 'Save preferences' : login ? 'Sign in' : 'Create account'}</button>
          {editing && <button type="button" className="link" onClick={()=>setMode('chat')}>Back to Genie</button>}
          <button disabled={busy} type="button" className="link" onClick={editing ? logout : () => { setMessage(''); setMode(login ? 'signup' : 'login') }}>
            {editing ? 'Sign out' : login ? 'New here? Create an account' : 'Already registered? Sign in'}
          </button>
        </form>}
    </article>
  </main>
}
applyTheme(savedTheme())
createRoot(document.getElementById('root')!).render(<App />)
