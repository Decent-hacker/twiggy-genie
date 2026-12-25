import { useEffect, useRef, useState } from 'react'
import { api, chatPath, request, type ChatItem } from './chats'
import { Icon } from './Icon'
import { changeTheme, savedTheme } from './theme'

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
    <input type="search" value={query} onChange={e => setQuery(e.target.value)} placeholder="Search chats"
      aria-label="Search chats" maxLength={100} />
    {error && <p className="g-note" role="alert">{error}</p>}
    <ul className="g-chats">
      {chats?.map(chat => (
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
                    onClick={() => onOpen(chat.id)}>{chat.title}</button>
                  <button type="button" className="g-icon" aria-label={'Rename ' + chat.title}
                    onClick={() => setRenaming(chat.id)}><Icon name="edit" /></button>
                  <button type="button" className="g-icon" aria-label={'Delete ' + chat.title}
                    onClick={() => setDeleting(chat.id)}><Icon name="bin" /></button>
                </>}
        </li>
      ))}
    </ul>
    {chats?.length === 0 && <p className="g-muted">{q ? 'No chat found.' : 'Your chats will be saved here.'}</p>}
    <div className="g-settings">
      {reading && <button type="button" aria-pressed={reading.on} onClick={reading.toggle}>
        Read replies aloud: {reading.on ? 'on' : 'off'}</button>}
      <button type="button" onClick={() => setTheme(changeTheme(theme))}>Theme: {theme}</button>
    </div>
  </>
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
