import { useCallback, useEffect, useRef, useState } from 'react'
import './voice.css'

export interface VoiceInputProps {
  busy: boolean
  /** Receives the recognised text as an editable draft. Never sends anything. */
  onDraft: (text: string) => void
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

type Lang = 'en-IN' | 'hi-IN'
type Phase = 'idle' | 'starting' | 'listening'

const LISTEN_LIMIT_MS = 20_000
const MESSAGE_MS = 8_000
const MAX_DRAFT = 1000 // matches the Genie message input maxLength

const UNSUPPORTED = 'Voice input isn\u2019t supported in this browser. Please type instead.'

function getCtor(): RecognitionCtor | null {
  if (typeof window === 'undefined') return null
  const w = window as unknown as { SpeechRecognition?: RecognitionCtor; webkitSpeechRecognition?: RecognitionCtor }
  return w.SpeechRecognition ?? w.webkitSpeechRecognition ?? null
}

function errorMessage(code: string | undefined): string | null {
  switch (code) {
    case 'aborted': return null
    case 'not-allowed':
    case 'service-not-allowed': return 'Microphone access was blocked. Allow it in your browser\u2019s site settings, or type instead.'
    case 'no-speech': return 'Didn\u2019t hear anything. Tap the mic and try again.'
    case 'audio-capture': return 'No microphone found.'
    case 'network': return 'Speech service unreachable. Please type instead.'
    case 'language-not-supported': return 'This language isn\u2019t supported for voice here.'
    default: return 'Voice input failed. Please try again or type.'
  }
}

export function VoiceInput({ busy, onDraft }: VoiceInputProps) {
  const [lang, setLang] = useState<Lang>('en-IN')
  const [phase, setPhase] = useState<Phase>('idle')
  const [message, setMessage] = useState<{ text: string; error: boolean } | null>(null)
  const supported = getCtor() !== null

  const recRef = useRef<RecognitionLike | null>(null)
  const sessionRef = useRef(0) // bumped on every start/stop/cancel/unmount; callbacks compare to it
  const limitTimer = useRef<number | undefined>(undefined)
  const msgTimer = useRef<number | undefined>(undefined)
  const onDraftRef = useRef(onDraft)
  const busyRef = useRef(busy)
  onDraftRef.current = onDraft
  busyRef.current = busy

  const showMessage = useCallback((text: string | null, error = false) => {
    window.clearTimeout(msgTimer.current)
    if (!text) { setMessage(null); return }
    setMessage({ text, error })
    msgTimer.current = window.setTimeout(() => setMessage(null), MESSAGE_MS)
  }, [])

  /** Detach and abort the current recogniser; makes any pending callbacks stale. */
  const teardown = useCallback(() => {
    sessionRef.current += 1
    window.clearTimeout(limitTimer.current)
    const rec = recRef.current
    recRef.current = null
    if (rec) {
      rec.onstart = null
      rec.onresult = null
      rec.onerror = null
      rec.onend = null
      try { rec.abort() } catch { /* already stopped */ }
    }
  }, [])

  const cancel = useCallback((note?: string) => {
    teardown()
    setPhase('idle')
    showMessage(note ?? null)
  }, [teardown, showMessage])

  const start = useCallback(() => {
    const Ctor = getCtor()
    if (!Ctor) { showMessage(UNSUPPORTED, true); return }
    if (busyRef.current || recRef.current) return
    teardown()
    showMessage(null)
    window.speechSynthesis?.cancel() // don't transcribe a reply being read aloud

    const id = sessionRef.current
    let heard = ''
    let failed = false
    let rec: RecognitionLike
    try {
      rec = new Ctor()
    } catch {
      showMessage(UNSUPPORTED, true)
      return
    }
    rec.lang = lang
    rec.continuous = false
    rec.interimResults = true
    rec.maxAlternatives = 1

    const stale = () => sessionRef.current !== id

    rec.onstart = () => {
      if (stale()) return
      setPhase('listening')
    }
    rec.onresult = e => {
      if (stale()) return
      let text = ''
      for (let i = 0; i < e.results.length; i++) {
        const alt = e.results[i]?.[0]
        if (alt) text += alt.transcript
      }
      heard = text
    }
    rec.onerror = e => {
      if (stale()) return
      failed = true
      const msg = errorMessage(e.error)
      if (msg) showMessage(msg, true)
    }
    rec.onend = () => {
      if (stale()) return
      window.clearTimeout(limitTimer.current)
      recRef.current = null
      rec.onstart = rec.onresult = rec.onerror = rec.onend = null
      sessionRef.current += 1
      setPhase('idle')
      const text = heard.replace(/\s+/g, ' ').trim().slice(0, MAX_DRAFT)
      if (text && !failed && !busyRef.current) {
        onDraftRef.current(text)
        showMessage('Draft ready \u2014 review it, then press Send.')
      } else if (!text && !failed) {
        showMessage('Didn\u2019t hear anything. Tap the mic and try again.', true)
      }
    }

    recRef.current = rec
    setPhase('starting')
    try {
      rec.start()
    } catch {
      teardown()
      setPhase('idle')
      showMessage('Couldn\u2019t start the microphone. Please try again.', true)
      return
    }
    limitTimer.current = window.setTimeout(() => {
      if (sessionRef.current !== id) return
      showMessage(`Stopped after ${LISTEN_LIMIT_MS / 1000} seconds.`)
      try { rec.stop() } catch { cancel() }
    }, LISTEN_LIMIT_MS)
  }, [lang, teardown, cancel, showMessage])

  /** Stop listening and keep what was heard as a draft. */
  const stop = useCallback(() => {
    const rec = recRef.current
    if (!rec) return
    try { rec.stop() } catch { cancel() }
  }, [cancel])

  // Genie started working or the tab went to the background: discard, don't capture.
  useEffect(() => {
    if (!busy) return
    if (recRef.current) cancel()
    else showMessage(null)
  }, [busy, cancel, showMessage])

  useEffect(() => {
    const onHide = () => { if (document.hidden && recRef.current) cancel('Voice input cancelled.') }
    document.addEventListener('visibilitychange', onHide)
    return () => document.removeEventListener('visibilitychange', onHide)
  }, [cancel])

  // Unmount: abort the recogniser and clear timers.
  useEffect(() => () => {
    teardown()
    window.clearTimeout(msgTimer.current)
  }, [teardown])

  const active = phase !== 'idle'

  if (!supported) {
    return (
      <div className="vi">
        <button
          type="button"
          className="vi-mic vi-off"
          aria-disabled="true"
          aria-label="Voice input unavailable"
          title="Voice input isn’t supported in this browser"
          onClick={() => showMessage(UNSUPPORTED, true)}
        >
          <MicIcon off />
        </button>
        {message && <p className="vi-msg vi-err" role="alert">{message.text}</p>}
      </div>
    )
  }

  return (
    <div
      className="vi"
      onKeyDown={e => { if (e.key === 'Escape' && active) { e.stopPropagation(); cancel() } }}
    >
      <select
        className="vi-lang"
        aria-label="Voice language"
        value={lang}
        disabled={active}
        onChange={e => setLang(e.target.value as Lang)}
      >
        <option value="en-IN">EN</option>
        <option value="hi-IN">हिं</option>
      </select>

      {active ? (
        <>
          <button type="button" className="vi-mic vi-on" aria-label="Stop and keep draft" title="Stop and keep draft" onClick={stop}>
            <StopIcon />
          </button>
          <button type="button" className="vi-cancel" aria-label="Cancel voice input" title="Cancel" onClick={() => cancel()}>
            <span aria-hidden="true">✕</span>
          </button>
        </>
      ) : (
        <button
          type="button"
          className="vi-mic"
          disabled={busy}
          aria-label={lang === 'hi-IN' ? 'Speak a message in Hindi' : 'Speak a message in English'}
          title="Speak a message"
          onClick={start}
        >
          <MicIcon />
        </button>
      )}

      {phase === 'listening' && !message && <p className="vi-msg" role="status">Listening… tap stop when done.</p>}
      {message && <p className={`vi-msg${message.error ? ' vi-err' : ''}`} role={message.error ? 'alert' : 'status'}>{message.text}</p>}
    </div>
  )
}

function MicIcon({ off = false }: { off?: boolean }) {
  return (
    <svg aria-hidden="true" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
      <rect x="9" y="3" width="6" height="11" rx="3" />
      <path d="M5.5 11a6.5 6.5 0 0 0 13 0M12 17.5V21" />
      {off && <path d="M4 4l16 16" />}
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
