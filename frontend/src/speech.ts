import { findLanguage, type Language } from './languages'

export type Heard = { text?: string; detected?: Language; error?: string; stop?: boolean }

export const LONG = 'That clip was too long. Try again in under 30 seconds.'
export const QUIET = 'Didn’t hear anything. Tap the mic and try again.'
export const RETRY = 'Couldn’t transcribe that. Tap the mic to try again or type instead.'
export const FALLBACK = "Our speech service didn't answer. Tap the mic to try your browser's."

const BLOCKED = 'Microphone access is blocked. Allow it in site settings or type instead.'
const MISSING = 'No microphone found. Connect one or type instead.'
const UNSUPPORTED = 'This browser can’t record audio. Try another browser or type instead.'
/** Trying again at once cannot help with these. */
export const NO_RETRY = [BLOCKED, MISSING, UNSUPPORTED]

export function micError(error: unknown) {
  switch (error instanceof Error ? error.name : error) {
    case 'NotAllowedError':
    case 'SecurityError':
    case 'not-allowed':
    case 'service-not-allowed': return BLOCKED
    case 'NotFoundError':
    case 'audio-capture': return MISSING
    case 'NotReadableError':
    case 'AbortError': return 'Another app may be using the microphone. Close it and try again.'
    case 'NotSupportedError': return UNSUPPORTED
    case 'no-speech': return QUIET
    default: return 'Couldn’t use the microphone. Tap the mic to try again or type instead.'
  }
}

export async function transcribe(clip: Blob, language: Language, ctl: AbortController, purpose: 'dictation' | 'wake' = 'dictation'): Promise<Heard> {
  const timer = window.setTimeout(() => ctl.abort(), 15_000)
  try {
    const res = await fetch(`/api/voice/transcribe?language=${language.code}&purpose=${purpose}`, {
      method: 'POST', credentials: 'same-origin', signal: ctl.signal,
      headers: { 'Content-Type': clip.type, 'X-Twiggy-Client': 'web' }, body: clip,
    })
    if (res.status === 401) return { error: 'Your session has expired. Please sign in again.', stop: true }
    const data = await res.json()
    if (!res.ok) {
      // More than a few minutes means that today's share is used up.
      const stop = Number(res.headers.get('Retry-After')) > 300
      switch (data?.detail?.code) {
        case 'too_quiet': return { error: QUIET }
        case 'too_long': return { error: LONG }
        case 'busy':
        case 'failed':
        case 'not_configured': return { error: FALLBACK, stop }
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
