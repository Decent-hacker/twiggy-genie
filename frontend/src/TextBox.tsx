import { useLayoutEffect, useRef, type ComponentProps } from 'react'

type Props = Omit<ComponentProps<'textarea'>, 'onSubmit'> & { value: string; onSubmit: () => void }

/** Grows with its text. Enter sends, Shift+Enter starts a new line. */
export function TextBox({ onSubmit, onKeyDown, ref, ...props }: Props) {
  const own = useRef<HTMLTextAreaElement>(null)
  const box = (ref as typeof own | undefined) ?? own
  useLayoutEffect(() => {
    const el = box.current
    if (!el) return
    el.style.height = 'auto'
    el.style.height = el.scrollHeight + el.offsetHeight - el.clientHeight + 'px'
  }, [box, props.value])
  return <textarea {...props} ref={box} rows={1} dir="auto" maxLength={1000} onKeyDown={e => {
    onKeyDown?.(e)
    // Enter also accepts a suggestion while typing in Hindi or Japanese.
    if (e.key !== 'Enter' || e.shiftKey || e.nativeEvent.isComposing) return
    e.preventDefault()
    onSubmit()
  }} />
}
