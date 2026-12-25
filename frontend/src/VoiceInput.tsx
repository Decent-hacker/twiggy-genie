import { useCallback, useEffect, useId, useRef, useState } from 'react'
import { findLanguage, languages, rememberLanguage, type Language } from './languages'
import { record, type Listening } from './recorder'
import './voice.css'

export interface VoiceInputProps {
  busy: boolean
  language: Language
  onLanguage: (language: Language) => void
  onDraft: (text: string, language: string | undefined, detected: boolean) => void
  edited?: boolean
  typed: number
  hush: () => void
}

// Minimal local typings: the Web Speech API is not in lib.dom.
interface SpeechAlternativeLike { transcript: string }
interface SpeechResultLike { readonly isFinal: boolean; readonly length: number; [index: number]: SpeechAlternativeLike }
interface SpeechResultEventLike { readonly resultIndex: number; readonly results: { readonly length: number; [index: number]: SpeechResultLike } }
interface SpeechErrorEventLike { readonly error?: string }
interface RecognitionLike {
  lang: string
  continuous: boolean
  interimResults: boolean
  maxAlternatives: number
  onstart: (() => void) | null
  onresult: ((e: SpeechResultEventLike) => void) | null
  onerror: ((e: SpeechErrorEventLike) => void) | null
  onend: (() => void) | null
  start(): void
  stop(): void
  abort(): void
}
type RecognitionCtor = new () => RecognitionLike

function getCtor(): RecognitionCtor | null {
  if (typeof window === 'undefined') return null
  const w = window as unknown as { SpeechRecognition?: RecognitionCtor; webkitSpeechRecognition?: RecognitionCtor }
  return w.SpeechRecognition ?? w.webkitSpeechRecognition ?? null
}

const LONG = 'That clip was too long. Try again in under 30 seconds.'
const QUIET = 'Didn’t hear anything. Tap the mic and try again.'
const RETRY = 'Couldn’t transcribe that. Tap the mic to try again or type instead.'
const FALLBACK = "Our speech service didn't answer. Tap the mic to try your browser's."
const READY = 'Ready. Check it, then press Send'
const phases = {
  starting: 'Allow the microphone',
  listening: 'Listening',
  recognizing: 'Listening',
  writing: 'Writing what you said',
  idle: '',
}

function micError(error: unknown) {
  switch (error instanceof Error ? error.name : error) {
    case 'NotAllowedError':
    case 'SecurityError':
    case 'not-allowed':
    case 'service-not-allowed': return 'Microphone access is blocked. Allow it in site settings or type instead.'
    case 'NotFoundError':
    case 'audio-capture': return 'No microphone found. Connect one or type instead.'
    case 'NotReadableError':
    case 'AbortError': return 'Another app may be using the microphone. Close it and try again.'
    case 'NotSupportedError': return 'This browser can’t record audio. Try another browser or type instead.'
    case 'no-speech': return QUIET
    default: return 'Couldn’t use the microphone. Tap the mic to try again or type instead.'
  }
}

async function recognize(Ctor: RecognitionCtor, locale: string, signal: AbortSignal, listening: Listening) {
  const rec = new Ctor()
  rec.lang = locale
  rec.continuous = false
  rec.interimResults = true
  rec.maxAlternatives = 1
  let heard = ''
  let limit: number | undefined
  try {
    return await new Promise<string>((resolve, reject) => {
      const stop = () => { try { rec.stop() } catch (e) { reject(e) } }
      signal.addEventListener('abort', () => reject(signal.reason), { once: true })
      rec.onstart = () => {
        listening(stop)
        limit = window.setTimeout(stop, 29_000)
      }
      rec.onresult = e => {
        heard = ''
        for (let i = 0; i < e.results.length; i++) heard += e.results[i]?.[0]?.transcript ?? ''
      }
      rec.onerror = e => reject(e.error)
      rec.onend = () => resolve(heard)
      rec.start()
    })
  } finally {
    window.clearTimeout(limit)
    rec.onstart = rec.onresult = rec.onerror = rec.onend = null
    try { rec.abort() } catch { /* Already stopped. */ }
  }
}

async function transcribe(clip: Blob, language: Language, ctl: AbortController) {
  const timer = window.setTimeout(() => ctl.abort(), 15_000)
  try {
    const res = await fetch('/api/voice/transcribe?language=' + language.code, {
      method: 'POST', credentials: 'same-origin', signal: ctl.signal,
      headers: { 'Content-Type': clip.type, 'X-Twiggy-Client': 'web' }, body: clip,
    })
    if (res.status === 401) return { error: 'Your session has expired. Please sign in again.' }
    const data = await res.json()
    if (!res.ok) {
      switch (data?.detail?.code) {
        case 'too_quiet': return { error: QUIET }
        case 'too_long': return { error: LONG }
        case 'busy':
        case 'failed':
        case 'not_configured': return { error: FALLBACK }
        default: return { error: RETRY }
      }
    }
    const detected = language.code === 'auto' && data?.detected ? findLanguage(data.language) : undefined
    return { text: typeof data?.text === 'string' ? data.text : '', detected }
  } catch {
    return { error: FALLBACK }
  } finally {
    window.clearTimeout(timer)
  }
}

type Session = { ctl: AbortController; stop?: () => void; correcting: boolean }

export function VoiceInput({ busy, language, onLanguage, onDraft, edited, typed, hush }: VoiceInputProps) {
  const [phase, setPhase] = useState<keyof typeof phases>('idle')
  const [message, setMessage] = useState('')
  const [heard, setHeard] = useState<Language>()
  const [menu, setMenu] = useState<'choose' | 'change' | null>(null)
  const button = useRef<HTMLButtonElement>(null)
  const meter = useRef<HTMLMeterElement>(null)
  const current = useRef<Session | null>(null)
  const clip = useRef<Blob | null>(null)
  const fallback = useRef(false)
  const active = phase !== 'idle'

  const cancel = useCallback(() => {
    current.current?.ctl.abort()
    current.current = null
    clip.current = null
    setPhase('idle')
    setMessage('')
  }, [])

  useEffect(() => {
    if (!busy) return
    cancel()
    setMenu(null)
    setHeard(undefined)
  }, [busy, cancel])

  // A late transcript must never replace what the user typed since: it could turn
  // a "no" into a "yes".
  useEffect(() => { if (current.current) cancel() }, [typed, cancel])

  useEffect(() => {
    if (edited === false) return
    if (current.current?.correcting) cancel()
    if (edited === undefined) setHeard(undefined)
    setMessage(m => m === READY ? '' : m)
  }, [edited, cancel])

  useEffect(() => {
    const hide = () => { if (document.hidden && current.current) cancel() }
    const escape = (e: KeyboardEvent) => { if (e.key === 'Escape' && current.current) cancel() }
    document.addEventListener('visibilitychange', hide)
    document.addEventListener('keydown', escape)
    return () => {
      document.removeEventListener('visibilitychange', hide)
      document.removeEventListener('keydown', escape)
      current.current?.ctl.abort()
      current.current = null
      clip.current = null
    }
  }, [cancel])

  async function start(choice: Language, reuse?: Blob) {
    if (busy || current.current) return
    if (!window.isSecureContext) {
      setMessage('This page isn’t secure. Open it over HTTPS to use the microphone.')
      return
    }
    hush()
    setMenu(null)
    setMessage('')
    setHeard(undefined)
    const ctl = new AbortController()
    const browser = !reuse && fallback.current && getCtor()
    const session: Session = { ctl, correcting: !!reuse }
    current.current = session
    const listening: Listening = stop => {
      session.stop = stop
      setPhase(browser ? 'recognizing' : 'listening')
    }
    fallback.current = false
    if (!reuse) clip.current = null
    setPhase(reuse ? 'writing' : 'starting')
    try {
      let text: string
      let detected: Language | undefined
      if (browser) {
        text = await recognize(browser, choice.locale, ctl.signal, listening)
      } else {
        const audio = reuse ?? await record(ctl.signal, listening, value => {
          if (meter.current) meter.current.value = value
        })
        if (current.current !== session) return
        if (!audio.size) { setMessage(QUIET); return }
        setPhase('writing')
        const result = await transcribe(audio, choice, ctl)
        if (current.current !== session) return
        if (result.error) {
          fallback.current = result.error === FALLBACK && !!getCtor()
          setMessage(result.error === FALLBACK && !fallback.current ? RETRY : result.error)
          return
        }
        text = result.text ?? ''
        detected = result.detected
        if (detected) clip.current = audio
      }
      if (current.current !== session) return
      const draft = text.replace(/\s+/g, ' ').trim()
      if (!draft) { setMessage(QUIET); return }
      if (draft.length > 1000) { setMessage(LONG); return }
      setHeard(detected)
      onDraft(draft, choice.code === 'auto' ? detected?.code : choice.code, !!detected)
      setMessage(READY)
    } catch (e) {
      if (current.current === session) setMessage(micError(e))
    } finally {
      if (current.current === session) {
        current.current = null
        setPhase('idle')
      }
    }
  }

  function closeMenu() {
    setMenu(null)
    button.current?.focus()
  }

  function choose(choice: Language) {
    closeMenu()
    onLanguage(choice)
    rememberLanguage(choice)
    if (menu === 'change' && clip.current && edited === false) void start(choice, clip.current)
    else setHeard(undefined)
  }

  return (
    <div className="vi">
      <button type="button" className="vi-lang" ref={button} aria-haspopup="listbox"
        aria-expanded={!!menu} aria-label={'Voice language: ' + language.name}
        title={language.name} aria-disabled={active || busy}
        onClick={() => { if (!active && !busy) setMenu(menu ? null : 'choose') }}>
        {language.code === 'auto' ? 'Auto' : language.code.toUpperCase()} ▾
      </button>
      {menu && <LanguageMenu language={language} choose={choose} close={closeMenu} />}
      {!active && (
        <button type="button" className="vi-mic" disabled={busy} aria-label="Speak a message"
          title="Speak a message" onClick={() => void start(language)}>
          <MicIcon />
        </button>
      )}
      {(phase === 'listening' || phase === 'recognizing') && (
        <button type="button" className="vi-mic vi-on" aria-label="Stop and keep draft"
          title="Stop and keep draft" onClick={() => current.current?.stop?.()}>
          <StopIcon />
        </button>
      )}
      {active && (
        <button type="button" className="vi-cancel" aria-label="Cancel voice input" title="Cancel" onClick={cancel}>
          <span aria-hidden="true">✕</span>
        </button>
      )}
      <div className={`vi-msg${message && message !== READY ? ' vi-err' : ''}`} role="status" aria-live="polite">
        {(active || message) && <span>{phases[phase] || message}</span>}
        {phase === 'listening' && <meter aria-hidden="true" ref={meter} />}
        {heard && <div>Heard: <bdi lang={heard.code}>{heard.native}</bdi>{' '}
          <button type="button" onClick={() => setMenu('change')}>Change</button>
        </div>}
      </div>
    </div>
  )
}

type MenuProps = { language: Language; choose: (value: Language) => void; close: () => void }

function LanguageMenu({ language, choose, close }: MenuProps) {
  const [query, setQuery] = useState('')
  const [index, setIndex] = useState(languages.indexOf(language))
  const menu = useRef<HTMLDivElement>(null)
  const id = useId()
  const matches = languages.filter(l => [l.name, l.native].some(name => name.toLowerCase().includes(query.trim().toLowerCase())))
  const highlighted = matches[index]

  useEffect(() => {
    const outside = (e: Event) => {
      if (!menu.current?.parentElement?.contains(e.target as Node)) close()
    }
    document.addEventListener('pointerdown', outside)
    document.addEventListener('focusin', outside)
    return () => {
      document.removeEventListener('pointerdown', outside)
      document.removeEventListener('focusin', outside)
    }
  }, [close])

  useEffect(() => {
    document.getElementById(id + index)?.scrollIntoView({ block: 'nearest' })
  }, [id, index, query])

  return (
    <div className="vi-menu" ref={menu}>
      <input autoFocus role="combobox" aria-label="Search languages" placeholder="Search languages"
        autoComplete="off" aria-autocomplete="list" aria-expanded="true" aria-controls={id}
        aria-activedescendant={highlighted ? id + index : undefined} value={query}
        onChange={e => { setQuery(e.target.value); setIndex(0) }}
        onKeyDown={e => {
          if (e.nativeEvent.isComposing) return
          if (e.key === 'Tab') { close(); return }
          if (!['ArrowDown', 'ArrowUp', 'Enter', 'Escape'].includes(e.key)) return
          e.preventDefault()
          if (e.key === 'Escape') close()
          else if (e.key === 'Enter') { if (highlighted) choose(highlighted) }
          else if (matches.length) setIndex((index + (e.key === 'ArrowDown' ? 1 : -1) + matches.length) % matches.length)
        }} />
      <ul role="listbox" id={id} aria-label="Languages">
        {matches.map((l, i) => (
          <li role="option" key={l.code} id={id + i} aria-selected={i === index} onClick={() => choose(l)}>
            {l.name}
            {l.native !== l.name && <span lang={l.code} dir={l.rtl ? 'rtl' : 'ltr'}>{l.native}</span>}
          </li>
        ))}
      </ul>
      {!matches.length && <p role="status">Try another language name.</p>}
    </div>
  )
}

function MicIcon() {
  return (
    <svg aria-hidden="true" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
      <rect x="9" y="3" width="6" height="11" rx="3" />
      <path d="M5.5 11a6.5 6.5 0 0 0 13 0M12 17.5V21" />
    </svg>
  )
}

function StopIcon() {
  return (
    <svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="currentColor">
      <rect x="6" y="6" width="12" height="12" rx="2.5" />
    </svg>
  )
}
