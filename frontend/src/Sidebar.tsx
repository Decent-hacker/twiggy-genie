import { useEffect, useRef, useState, type ReactNode } from 'react'
import { api, chatPath, request, type ChatItem } from './chats'
import { Icon } from './Icon'
import { changeTheme, savedTheme } from './theme'

const THEMES = { system: 'screen', light: 'sun', dark: 'moon' } as const

function dayOf(chat: ChatItem) {
  const midnight = new Date().setHours(0, 0, 0, 0)
  const time = chat.updated_at * 1000
  return time >= midnight ? 'Today' : time >= midnight - 86_400_000 ? 'Yesterday' : 'Earlier'
}

type Props = {
  current: string
  /** Changes whenever the list on the server may have changed. */
  version: number
  onOpen: (id: string) => void
  onDeleted: (id: string) => void
  reading?: { on: boolean; toggle: () => void }
}

export function Sidebar({ current, version, onOpen, onDeleted, reading }: Props) {
  const [chats, setChats] = useState<ChatItem[]>()
  const [query, setQuery] = useState('')
  const [renaming, setRenaming] = useState('')
  const [deleting, setDeleting] = useState('')
  const [error, setError] = useState('')
  const [changed, setChanged] = useState(0)
  const [theme, setTheme] = useState(savedTheme)
  const q = query.trim()

  useEffect(() => {
    const ctl = new AbortController()
    const timer = setTimeout(() => {
      api<{ chats: ChatItem[] }>('chats?q=' + encodeURIComponent(q), ctl.signal)
        .then(found => { setChats(found.chats); setError('') })
        .catch(() => { if (!ctl.signal.aborted) setError('Could not load your chats.') })
    }, q ? 250 : 0)
    return () => { clearTimeout(timer); ctl.abort() }
  }, [q, version, changed])

  async function change(id: string, method: 'PATCH' | 'DELETE', body?: unknown) {
    try {
      await request(chatPath(id), method, body)
      setError('')
      if (method === 'DELETE') onDeleted(id)
    } catch (e) { setError(e instanceof Error ? e.message : 'Please try again.') }
    setChanged(n => n + 1)
  }

  return <>
    <button type="button" className="g-new" onClick={() => onOpen('')}><Icon name="plus" />New chat</button>
    <div className="g-search"><Icon name="search" size={16} />
      <input type="search" value={query} onChange={e => setQuery(e.target.value)} placeholder="Search chats"
        aria-label="Search chats" maxLength={100} /></div>
    {error && <p className="g-side-error" role="alert">{error} <button type="button" onClick={() => setChanged(n => n + 1)}>Reload list</button></p>}
    <div className="g-chats" aria-busy={!chats}>
      {!chats && !error && [1, 2, 3].map(n => <span className="skel" key={n} />)}
      {chats?.length === 0 && <p className="g-muted">{q ? 'No chat found.' : 'Your chats will be saved here.'}</p>}
      {['Today', 'Yesterday', 'Earlier'].map(day => <Day key={day} name={day}>{chats?.filter(chat => dayOf(chat) === day).map(chat => (
        <li key={chat.id} className={chat.id === current ? 'g-here' : ''}>
          {renaming === chat.id
            ? <Rename title={chat.title} onDone={title => {
                setRenaming('')
                if (title && title !== chat.title) void change(chat.id, 'PATCH', { title })
              }} />
            : deleting === chat.id
              ? <div className="g-sure" role="group" aria-label={'Delete ' + chat.title}>
                  <p>Delete this chat? Your orders are not affected.</p>
                  <button type="button" className="g-danger" autoFocus onClick={() => { setDeleting(''); void change(chat.id, 'DELETE') }}>Delete</button>
                  <button type="button" onClick={() => setDeleting('')}>Keep</button>
                </div>
              : <>
                  <button type="button" className="g-open-chat" aria-current={chat.id === current ? 'page' : undefined}
                    dir="auto" title={chat.title} onClick={() => onOpen(chat.id)}>{chat.title}</button>
                  <button type="button" className="g-icon" aria-label={'Rename ' + chat.title} title="Rename"
                    onClick={() => setRenaming(chat.id)}><Icon name="edit" /></button>
                  <button type="button" className="g-icon" aria-label={'Delete ' + chat.title} title="Delete"
                    onClick={() => setDeleting(chat.id)}><Icon name="bin" /></button>
                </>}
        </li>
      ))}</Day>)}
    </div>
    <div className="g-settings">
      {reading && <button type="button" aria-pressed={reading.on} onClick={reading.toggle}>
        <Icon name="sound" />Read replies aloud: {reading.on ? 'on' : 'off'}</button>}
      <button type="button" title="Change the theme" onClick={() => setTheme(changeTheme(theme))}><Icon name={THEMES[theme]} />Theme: {theme}</button>
    </div>
  </>
}

function Day({ name, children }: { name: string; children?: ReactNode[] }) {
  if (!children?.length) return null
  return <><h2>{name}</h2><ul>{children}</ul></>
}

function Rename({ title, onDone }: { title: string; onDone: (title: string) => void }) {
  const closed = useRef(false)
  function done(value: string) {
    if (closed.current) return
    closed.current = true
    onDone(value.trim())
  }
  return <input autoFocus defaultValue={title} maxLength={80} aria-label="Chat name"
    onFocus={e => e.target.select()} onBlur={e => done(e.target.value)}
    onKeyDown={e => {
      if (e.nativeEvent.isComposing) return
      if (e.key === 'Enter') done(e.currentTarget.value)
      if (e.key === 'Escape') { e.stopPropagation(); done('') }
    }} />
}
