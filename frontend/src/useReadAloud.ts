import { useCallback, useEffect, useRef, useState } from 'react'

const supported = typeof window !== 'undefined' && 'speechSynthesis' in window

/** Spoken replies using the browser's own voice: one reply at a time, or every new one. */
export function useReadAloud() {
  const [on, setOn] = useState(false)
  const [playing, setPlaying] = useState('')
  const onRef = useRef(false)

  const hush = useCallback(() => {
    if (supported) window.speechSynthesis.cancel()
    setPlaying('')
  }, [])
  const toggle = useCallback(() => {
    onRef.current = !onRef.current
    setOn(onRef.current)
    hush()
  }, [hush])
  const play = useCallback((id: string, text: string, locale = 'en-IN') => {
    if (!supported || !text.trim()) return
    hush()
    const words = new SpeechSynthesisUtterance(text.replace(/₹\s?([\d,]+)/g, '$1 rupees').replace(/·/g, ','))
    words.lang = locale
    words.onend = words.onerror = () => setPlaying(now => now === id ? '' : now)
    setPlaying(id)
    window.speechSynthesis.speak(words)
  }, [hush])
  const speak = useCallback((id: string, text: string, locale?: string) => {
    if (onRef.current) play(id, text, locale)
  }, [play])

  useEffect(() => hush, [hush])
  return { supported, on, playing, toggle, play, speak, hush }
}
