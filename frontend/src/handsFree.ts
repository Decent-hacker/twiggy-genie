import type { MicVAD } from '@ricky0123/vad-web'
import { request, type ChatRef } from './chats'
import { findLanguage, type Language } from './languages'
import { micError, transcribe } from './speech'
import { afterPhrase, voiceCommand } from './wakePhrase'

export type HandsStatus = 'off' | 'starting' | 'waiting' | 'listening' | 'thinking' | 'speaking'
type Options = {
  phrase: string
  language: () => Language
  /**
   * Sends a message, and returns where the reply is once it has finished.
   * `read` is the turn that was read out to its end just before this was said.
   */
  send: (text: string, heard?: string, read?: string) => Promise<ChatRef | undefined>
  /** The chat on screen. Another one means that what was said before no longer counts. */
  place: () => unknown
  change: (status: HandsStatus, note: string) => void
}
type Speech = { turn: string; text: string; language: string; audio: string | null }

const RATE = 16_000
const FILES = '/assets/vad/'
const ANSWER = 8_000        // How long Genie listens for an answer.
const FRESH = 12_000        // A yes counts this long after the reading ended.
const UNUSED = 10 * 60_000  // Turns off after this long without the wake phrase.
const CHECKS = 12           // Wake checks a minute.
const AGAIN = 'I didn’t catch that. Please say it again.'

/**
 * Hands-free mode. A small model on the device finds speech, so silence is never sent.
 * Short clips are checked for the wake phrase on the server and then dropped.
 */
export class HandsFree {
  private status: HandsStatus = 'starting'
  private ctl = new AbortController()
  private context = new AudioContext()
  private vad?: MicVAD
  private wav?: (samples: Float32Array) => ArrayBuffer
  private stream?: MediaStream
  private answer = 0
  private unused = 0
  private checks: number[] = []
  private last?: Speech
  private endSpeech?: () => void
  private skipped = false
  private read?: { turn: string; at: number }  // The reply that was read to its end.

  constructor(private options: Options) {}

  async start() {
    this.set('starting')
    document.addEventListener('visibilitychange', this.hidden)
    try {
      if (!await this.onlyTab()) return this.stop('Hands-free is already on in another tab.')
      const { MicVAD, utils } = await import('@ricky0123/vad-web')
      if (this.off) return
      this.wav = samples => utils.encodeWAV(samples, 1, RATE, 1, 16)
      this.stream = await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 },
      })
      if (this.off) return this.release()
      // The user, the browser or another app can take the microphone away.
      this.stream.getTracks().forEach(track => { track.onended = () => this.stop('The microphone was turned off.') })
      this.vad = await MicVAD.new({
        model: 'v5', baseAssetPath: FILES, onnxWASMBasePath: FILES, startOnLoad: false, audioContext: this.context,
        getStream: async () => this.stream!,
        pauseStream: async () => {},
        resumeStream: async () => this.stream!,
        ortConfig: ort => { ort.env.wasm.numThreads = 1; ort.env.logLevel = 'error' },
        preSpeechPadMs: 250, minSpeechMs: 200,
        onSpeechStart: () => { if (this.status === 'listening') window.clearTimeout(this.answer) },
        onVADMisfire: () => { if (this.status === 'listening') this.listen() },
        onSpeechEnd: samples => void this.heard(samples),
      })
      if (this.off) return this.release()
      await this.context.resume()
      await this.vad.start()
      if (this.off) return this.release()
      this.used()
      this.wait()
    } catch (error) {
      if (!this.off) this.stop(error instanceof DOMException ? micError(error) : 'Hands-free could not start. The microphone button still works.')
    }
  }

  stop(note = '') {
    if (this.off) return
    this.set('off', note)
    this.ctl.abort()
    this.release()
  }

  /** Ends the spoken reply. Genie listens for an answer straight away. */
  quiet() {
    this.skipped = true
    this.endSpeech?.()
  }

  private get off() { return this.status === 'off' }
  private set(status: HandsStatus, note = '') {
    this.status = status
    this.options.change(status, note)
  }
  private hidden = () => { if (document.hidden) this.stop('Hands-free turned off because you left this tab.') }

  private release() {
    document.removeEventListener('visibilitychange', this.hidden)
    window.clearTimeout(this.answer)
    window.clearTimeout(this.unused)
    this.endSpeech?.()
    this.stream?.getTracks().forEach(track => { track.onended = null; track.stop() })
    const closing = this.vad?.destroy() ?? Promise.resolve()
    void closing.catch(() => {}).finally(() => { if (this.context.state !== 'closed') void this.context.close() })
    this.vad = undefined
  }

  private onlyTab() {
    if (!navigator.locks) return Promise.resolve(true)
    const { signal } = this.ctl
    return new Promise<boolean>((resolve, reject) => {
      navigator.locks.request('twiggy-hands-free', { ifAvailable: true }, lock => {
        resolve(Boolean(lock))
        // Held until this session stops.
        if (lock && !signal.aborted) return new Promise<void>(done => signal.addEventListener('abort', () => done()))
      }).catch(reject)
    })
  }

  private used() {
    window.clearTimeout(this.unused)
    this.unused = window.setTimeout(() => this.stop('Hands-free turned off after 10 minutes without use.'), UNUSED)
  }

  private wait(note = '') {
    if (this.off) return
    window.clearTimeout(this.answer)
    this.read = undefined
    this.vad?.setOptions({ redemptionMs: 600 })
    this.set('waiting', note)
  }

  private listen(note = '') {
    if (this.off) return
    window.clearTimeout(this.answer)
    this.vad?.setOptions({ redemptionMs: 1100 })
    this.set('listening', note)
    this.answer = window.setTimeout(() => this.wait(), ANSWER)
  }

  private async heard(samples: Float32Array) {
    const seconds = samples.length / RATE
    if (this.status === 'waiting') await this.wake(samples, seconds)
    else if (this.status === 'listening') await this.command(samples, seconds)
  }

  private async write(samples: Float32Array, language: Language, purpose: 'wake' | 'dictation') {
    const ctl = new AbortController()
    const abort = () => ctl.abort()
    this.ctl.signal.addEventListener('abort', abort)
    try {
      return await transcribe(new Blob([this.wav!(samples)], { type: 'audio/wav' }), language, ctl, purpose)
    } finally { this.ctl.signal.removeEventListener('abort', abort) }
  }

  private async wake(samples: Float32Array, seconds: number) {
    if (seconds < 0.4 || seconds > 3.4) return
    const now = performance.now()
    this.checks = this.checks.filter(at => now - at < 60_000)
    if (this.checks.length >= CHECKS) return
    this.checks.push(now)
    // "Hey Genie" must come back in the letters that the user typed it in.
    const latin = /^[\p{Script=Latin}\P{L}]+$/u.test(this.options.phrase)
    const language = latin ? findLanguage('en')! : this.options.language()
    const place = this.options.place()
    const { text = '', stop } = await this.write(samples, language, 'wake')
    if (stop) return this.stop('Hands-free has reached its limit for now. The microphone button still works.')
    if (this.status !== 'waiting' || place !== this.options.place()) return
    const rest = afterPhrase(text, this.options.phrase)
    if (rest === null) return
    this.used()
    this.chime()
    if (rest.includes(' ')) await this.send(rest)
    else this.listen()
  }

  private async command(samples: Float32Array, seconds: number) {
    window.clearTimeout(this.answer)
    if (seconds > 29) return this.listen('That was too long. Please say it in under 30 seconds.')
    this.set('thinking')
    const read = this.read && performance.now() - this.read.at < FRESH ? this.read.turn : undefined
    const place = this.options.place()
    const language = this.options.language()
    const { text = '', detected, error, stop } = await this.write(samples, language, 'dictation')
    if (this.off) return
    if (stop) return this.stop(error)
    if (place !== this.options.place()) return this.wait()
    const said = text.replace(/\s+/g, ' ').trim()
    if (!said || said.length > 1000) return this.listen(AGAIN)
    this.used()
    switch (voiceCommand(said)) {
      case 'off': return this.stop()
      case 'stop': return this.wait()
      case 'repeat': return this.last ? this.say(this.last) : this.listen()
      default: await this.send(said, detected?.code, read)
    }
  }

  private async send(text: string, heard?: string, read?: string) {
    this.set('thinking')
    this.last = this.read = undefined  // "Repeat" must never read an older order.
    const reply = await this.options.send(text, heard, read)
    if (this.off) return
    if (!reply) return this.listen('Please check the screen.')
    try {
      const response = await request('voice/speak', 'POST', { chat_id: reply.chat, turn_id: reply.turn }, this.ctl.signal)
      this.last = { ...await response.json(), turn: reply.turn } as Speech
    } catch {
      return this.listen('I couldn’t read that aloud. It is on the screen.')
    }
    await this.say(this.last)
  }

  /** Reads a reply. The microphone is not used meanwhile, so Genie never hears itself. */
  private async say(speech: Speech) {
    if (this.off) return
    this.set('speaking')
    this.skipped = false
    this.read = undefined
    await this.vad?.pause()
    const done = (speech.audio !== null && await this.play(speech.audio)) || await this.browserVoice(speech)
    this.endSpeech = undefined
    if (done && !this.skipped) this.read = { turn: speech.turn, at: performance.now() }
    if (this.off) return
    await this.vad?.start()
    this.listen()
  }

  private async play(audio: string) {
    try {
      const bytes = Uint8Array.from(atob(audio), c => c.charCodeAt(0))
      const buffer = await this.context.decodeAudioData(bytes.buffer)
      if (this.off) return true
      const source = this.context.createBufferSource()
      source.buffer = buffer
      source.connect(this.context.destination)
      await new Promise<void>(done => {
        source.onended = () => done()
        this.endSpeech = () => { source.stop(); done() }
        source.start()
      })
      return true
    } catch { return false }
  }

  /** Returns true if the browser says that it read everything. */
  private async browserVoice({ text, language }: Speech) {
    if (!('speechSynthesis' in window)) return false
    const words = new SpeechSynthesisUtterance(text.replace(/₹\s?([\d,]+)/g, language === 'en' ? '$1 rupees' : '$1'))
    words.lang = findLanguage(language)?.locale ?? 'en-IN'
    return new Promise<boolean>(resolve => {
      const finish = (read: boolean) => { window.clearTimeout(limit); window.speechSynthesis.cancel(); resolve(read) }
      // Some browsers never say that they finished.
      const limit = window.setTimeout(() => finish(false), 4_000 + text.length * 120)
      words.onend = () => finish(true)
      words.onerror = () => finish(false)
      this.endSpeech = () => finish(false)
      window.speechSynthesis.speak(words)
    })
  }

  private chime() {
    const tone = this.context.createOscillator()
    const volume = this.context.createGain()
    const now = this.context.currentTime
    tone.frequency.setValueAtTime(660, now)
    tone.frequency.setValueAtTime(880, now + 0.09)
    volume.gain.setValueAtTime(0.12, now)
    volume.gain.exponentialRampToValueAtTime(0.001, now + 0.22)
    tone.connect(volume).connect(this.context.destination)
    tone.start(now)
    tone.stop(now + 0.24)
  }
}
