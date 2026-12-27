import { useCallback, useEffect, useId, useRef, useState } from 'react'
import type { ChatRef } from './chats'
import { HandsFree, type HandsStatus } from './handsFree'
import { Icon } from './Icon'
import { findLanguage, type Language } from './languages'
import { record } from './recorder'
import { micError, transcribe } from './speech'
import { DEFAULT_PHRASE, phraseProblem, rememberPhrase, savedPhrase } from './wakePhrase'
import './hands-free.css'

type Props = {
  language: Language
  /** Sends what was said, and returns where the reply is. */
  send: (text: string, heard?: string, read?: string) => Promise<ChatRef | undefined>
  place: () => unknown
  hush: () => void
  onActive: (active: boolean) => void
}

export function HandsFreeBar({ language, send, place, hush, onActive }: Props) {
  const [status, setStatus] = useState<HandsStatus>('off')
  const [note, setNote] = useState('')
  const [phrase, setPhrase] = useState(savedPhrase)
  const [asking, setAsking] = useState(false)
  const session = useRef<HandsFree | null>(null)
  const latest = useRef({ language, send, place })
  useEffect(() => { latest.current = { language, send, place } })
  useEffect(() => () => session.current?.stop(), [])
  const on = status !== 'off'
  useEffect(() => { onActive(on) }, [on, onActive])
  const speaking = status === 'speaking'
  useEffect(() => {
    if (!speaking) return
    const escape = (e: KeyboardEvent) => { if (e.key === 'Escape') session.current?.quiet() }
    document.addEventListener('keydown', escape)
    return () => document.removeEventListener('keydown', escape)
  }, [speaking])

  const start = useCallback((words: string) => {
    hush()
    setAsking(false)
    session.current?.stop()
    const next = session.current = new HandsFree({
      phrase: words,
      language: () => latest.current.language,
      send: (...said) => latest.current.send(...said),
      place: () => latest.current.place(),
      change: (now, why) => {
        if (session.current !== next) return
        setStatus(now)
        setNote(why)
      },
    })
    void next.start()
  }, [hush])

  const says = {
    off: '', starting: 'Allow the microphone…', waiting: `Say “${phrase}”`, listening: 'Listening…',
    thinking: 'One moment…', speaking: 'Speaking. Press Esc to skip.',
  }[status]

  return (
    <div className={'hf' + (on || note ? ' hf-wide' : '') + (on ? ' hf-on' : '')}>
      {on && <span className="hf-live"><Icon name="mic" size={16} />{status === 'starting' ? 'Starting' : 'Mic on'}</span>}
      <p role="status" aria-live="polite">{[says, note].filter(Boolean).join(' ')}</p>
      {speaking && <button type="button" onClick={() => session.current?.quiet()}>Skip</button>}
      {on
        ? <button type="button" className="hf-off" onClick={() => session.current?.stop()}>Turn off</button>
        : <>
          <button type="button" title="Order by voice, without touching the screen" onClick={() => { if (phrase) start(phrase); else setAsking(true) }}><Icon name="wave" />Hands-free</button>
          {phrase && <button type="button" className="hf-edit" aria-label="Change phrase" title="Change phrase" onClick={() => setAsking(true)}><Icon name="edit" /></button>}
        </>}
      {asking && <Setup phrase={phrase || DEFAULT_PHRASE} close={() => setAsking(false)}
        done={words => { rememberPhrase(words); setPhrase(words); start(words) }} />}
    </div>
  )
}

function Setup({ phrase, close, done }: { phrase: string; close: () => void; done: (phrase: string) => void }) {
  const dialog = useRef<HTMLDialogElement>(null)
  const title = useId()
  const [words, setWords] = useState(phrase)
  const [hint, setHint] = useState('')
  const [recording, setRecording] = useState(false)
  const recorder = useRef<{ ctl: AbortController; stop?: () => void } | null>(null)
  const problem = phraseProblem(words)

  useEffect(() => {
    dialog.current?.showModal()
    const cancel = () => {
      recorder.current?.ctl.abort()
      recorder.current = null
    }
    const hide = () => {
      if (!document.hidden || !recorder.current) return
      cancel()
      setRecording(false)
      setHint('Recording stopped because you left this tab.')
    }
    document.addEventListener('visibilitychange', hide)
    return () => {
      document.removeEventListener('visibilitychange', hide)
      cancel()
    }
  }, [])

  async function say() {
    const mine = recorder.current = { ctl: new AbortController() } as { ctl: AbortController; stop?: () => void }
    setRecording(true)
    setHint('Say your phrase now.')
    try {
      const clip = await record(mine.ctl.signal, stop => { mine.stop = stop }, () => {})
      if (mine.ctl.signal.aborted) return
      const { text = '', error } = await transcribe(clip, findLanguage('auto')!, mine.ctl)
      if (recorder.current !== mine || mine.ctl.signal.aborted) return
      const heard = text.replace(/[.!?।]+$/u, '').trim()
      if (heard) setWords(heard.slice(0, 40))
      setHint(heard ? 'Check the spelling, then start.' : error ?? 'Didn’t hear anything. Try again or type it.')
    } catch (error) {
      if (!mine.ctl.signal.aborted) setHint(micError(error))
    } finally { if (recorder.current === mine) { recorder.current = null; setRecording(false) } }
  }

  return (
    <dialog ref={dialog} className="grp-dialog" aria-labelledby={title} onClose={close}>
      <form className="grp-modal" onSubmit={e => { e.preventDefault(); if (!problem && !recording) done(words.trim()) }}>
        <h3 id={title}>Hands-free ordering</h3>
        <p>Say your wake phrase, then talk to Genie without touching the screen. Genie reads its replies aloud.</p>
        <label className="hf-phrase">Wake phrase
          <span>
            <input value={words} maxLength={40} aria-invalid={Boolean(problem)} aria-describedby={title + 'p'}
              onChange={e => { setWords(e.target.value); setHint('') }} />
            <button type="button" className="grp-btn" onClick={() => { if (recording) recorder.current?.stop?.(); else void say() }}>
              {recording ? 'Done' : 'Say it'}</button>
          </span>
        </label>
        <p id={title + 'p'} role="status" className="grp-muted">{recording ? hint : problem || hint || 'Any 2 to 4 words.'}</p>
        <ul className="hf-facts">
          <li>Silence stays on your device. Short clips of speech nearby are sent to our server, and on to Sarvam or Google, to check for the phrase. We don’t save them.</li>
          <li>A spoken “yes” can order up to ₹2,000, after Genie has read the order aloud. Above that you need to tap.</li>
          <li>Keep this tab open. Hands-free turns off when you leave it, and after 10 minutes without use.</li>
          <li>The first start downloads about 17 MB.</li>
        </ul>
        <div className="grp-mfoot">
          <button type="button" className="grp-btn" onClick={() => dialog.current?.close()}>Not now</button>
          <button type="submit" className="grp-btn hf-start" disabled={Boolean(problem) || recording}>Turn on</button>
        </div>
      </form>
    </dialog>
  )
}
