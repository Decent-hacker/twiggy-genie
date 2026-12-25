import { useCallback, useEffect, useRef, useState } from 'react'

const supported = typeof window !== 'undefined' && 'speechSynthesis' in window

/** Opt-in spoken replies using the browser's own voice. Off until the user turns it on. */
export function useReadAloud() {
  const [on, setOn] = useState(false)
  const onRef = useRef(false)

  const hush = useCallback(() => { if (supported) window.speechSynthesis.cancel() }, [])
  const toggle = useCallback(() => {
    onRef.current = !onRef.current
    setOn(onRef.current)
    hush()
  }, [hush])
  const speak = useCallback((text: string, locale = 'en-IN') => {
    if (!supported || !onRef.current || !text.trim()) return
    hush()
    const words = new SpeechSynthesisUtterance(text.replace(/₹\s?([\d,]+)/g, '$1 rupees').replace(/·/g, ','))
    words.lang = locale
    window.speechSynthesis.speak(words)
  }, [hush])

  useEffect(() => hush, [hush])
  return { supported, on, toggle, speak, hush }
}
