import { useEffect, useRef } from 'react'

/** Too new for TypeScript's own list of browser features. */
declare class CloseWatcher extends EventTarget {
  onclose: (() => void) | null
  destroy(): void
}

/** A finger is the main pointer, so the keyboard is usually the one on the screen. */
export const byTouch = () => matchMedia('(pointer: coarse)').matches

/** The Back button of an Android phone closes what is open, instead of leaving the app. Browsers without this ignore it. */
export function useBack(open: boolean, close: () => void) {
  const latest = useRef(close)
  useEffect(() => { latest.current = close })
  useEffect(() => {
    if (!open || !('CloseWatcher' in window)) return
    const watcher = new CloseWatcher()
    watcher.onclose = () => latest.current()
    return () => watcher.destroy()
  }, [open])
}

/**
 * Keeps the message box above the keyboard of an iPhone, which covers the page without making it smaller.
 * Android makes the page smaller by itself, so there is nothing to do.
 */
export function useKeyboardRoom() {
  useEffect(() => {
    const view = window.visualViewport
    if (!view) return
    const root = document.documentElement
    const fit = () => {
      // A page that is zoomed in is also partly out of view, but that is what the user wants.
      const covered = view.scale < 1.05 && root.clientHeight - view.height > 120
      if (covered) {
        root.style.setProperty('--seen', view.height + 'px')
        window.scrollTo(0, 0)
      } else root.style.removeProperty('--seen')
    }
    view.addEventListener('resize', fit)
    return () => {
      view.removeEventListener('resize', fit)
      root.style.removeProperty('--seen')
    }
  }, [])
}
