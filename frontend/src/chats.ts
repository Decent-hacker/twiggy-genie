export type CartLine = { dish_id: string; name: string; quantity: number; unit_price: number; subtotal: number; taste?: string }
export type Cart = {
  quantities: Record<string, number>
  total: number
  eta_minutes: number
  lines?: CartLine[]
  /** Requests for the whole order, from the profile. */
  kitchen?: string[]
}
type Order = Cart & { order_id: string; status: string }
export type Dish = { id: string; name: string; restaurant: string; price: number; eta_minutes: number; spice_level: number; diet: string; favourite?: boolean }
type Cards = { swap: boolean; quantity: number; dishes: Dish[] }
/** Genie asks how this dish should be before it goes in the cart. */
type Taste = { kind: 'spicy' | 'sweet'; dish: string }
/** The dish got the answer that is saved in the profile. */
type Seasoned = Taste & { level: 'less' | 'menu' | 'extra' }
type Tool = { name: string; summary: string }

export type GenieEvent =
  | { type: 'turn'; turn_id: string }
  | { type: 'language'; language: string }
  | ({ type: 'tool' } & Tool)
  | { type: 'text' | 'note' | 'error'; text: string }
  | { type: 'cart'; cart: Cart }
  | { type: 'preview'; preview_id?: string; cart: Cart }
  | { type: 'order'; order: Order; kept?: boolean }
  | ({ type: 'cards' } & Cards)
  | ({ type: 'taste' } & Taste)
  | ({ type: 'seasoned' } & Seasoned)
  | { type: 'stopped' | 'usage' }

export type Turn = {
  /** Names the message on screen. The id from the server comes later. */
  key: number
  id?: string
  message: string
  language?: string
  text: string
  tools: Tool[]
  notes: string[]
  orders: (Order & { kept?: boolean })[]
  cart?: Cart
  preview?: Cart
  cards?: Cards
  taste?: Taste
  seasoned?: Seasoned
  stopped?: boolean
  error?: boolean
}
/** One reply in one saved chat. */
export type ChatRef = { chat: string; turn: string }
export type ChatItem = { id: string; title: string; /** Seconds since 1970. */ updated_at: number }
export type Chat = {
  id: string
  running: boolean
  turns: { id: string; message: string; language: string | null; status: string; events: GenieEvent[] }[]
}

/** The chat after a rewind. The notes say what stayed, such as a placed order. */
export type Rewound = Chat & { notes: string[] }

export const money = (n: number) => '₹' + n.toLocaleString('en-IN')
export const label = (s: string) => s.replace(/_/g, ' ').toLowerCase().replace(/^\w/, c => c.toUpperCase())
/** "For the kitchen: no onion, less oil" */
export const kitchenNote = (cart?: Cart | null) => cart?.kitchen?.length ? `For the kitchen: ${cart.kitchen.join(', ')}` : ''
export const levels = (kind: string) => ({ less: `Less ${kind}`, menu: 'As on the menu', extra: `Extra ${kind}` })
export const chatPath = (id: string) => 'chats/' + encodeURIComponent(id)
export const fromHash = () => new URLSearchParams(location.hash.slice(1)).get('c') || ''

export function cartLines(cart?: Cart | null): CartLine[] {
  if (cart?.lines?.length) return cart.lines.filter(l => l.quantity > 0)
  return Object.entries(cart?.quantities ?? {})
    .filter(([, q]) => q > 0)
    .map(([id, q]) => ({ dish_id: id, name: id, quantity: q, unit_price: 0, subtotal: 0 }))
}

let made = 0
export function newTurn(message: string, language?: string): Turn {
  return { key: ++made, message, language, text: '', notes: [], tools: [], orders: [] }
}

export function applyEvent(turn: Turn, event: GenieEvent): Turn {
  switch (event.type) {
    case 'turn': return { ...turn, id: event.turn_id }
    case 'language': return { ...turn, language: event.language }
    case 'tool': return { ...turn, tools: [...turn.tools, event] }
    case 'text': return { ...turn, text: turn.text + event.text }
    case 'note': return { ...turn, notes: [...turn.notes, event.text] }
    case 'cart': return { ...turn, cart: event.cart }
    case 'preview': return { ...turn, preview: event.cart }
    case 'cards': return { ...turn, cards: event }
    case 'taste': return { ...turn, taste: event }
    case 'seasoned': return { ...turn, seasoned: event }
    case 'order': return { ...turn, orders: [...turn.orders, { ...event.order, kept: event.kept }] }
    case 'stopped': return { ...turn, stopped: true }
    case 'error': return { ...turn, error: true, text: [turn.text, event.text].filter(Boolean).join('\n') }
    default: return turn
  }
}

export function restore(chat: Chat) {
  return chat.turns.map(t => t.events.reduce<Turn>(applyEvent, {
    ...newTurn(t.message, t.language ?? undefined), id: t.id, stopped: t.status === 'stopped'
  }))
}

export function displayMessages(turns: Turn[], cart: Cart | null) {
  const names = new Map<string, string>()
  function remember(c?: Cart | null) {
    for (const line of c?.lines ?? []) names.set(line.dish_id, line.name)
  }
  remember(cart)
  for (const t of turns) {
    t.cards?.dishes.forEach(d => names.set(d.id, d.name))
    remember(t.cart)
    remember(t.preview)
    t.orders.forEach(remember)
  }
  let options: Cards | undefined
  return turns.map(t => {
    const option = /^option ([123])$/i.exec(t.message)
    const dish = option && options?.dishes[Number(option[1]) - 1]
    const action = options?.swap ? 'Swap for ' : 'Add '
    if (t.cards) options = t.cards
    if (dish) return action + dish.name
    const cmd = /^(add|remove|set) (d\d+)( to \d+)?$/i.exec(t.message)
    const name = cmd && names.get(cmd[2].toUpperCase())
    return cmd && name ? label(cmd[1]) + ' ' + name + (cmd[3] ?? '') : t.message
  })
}

export function trackingId(turns: Turn[]) {
  const seen = new Set<string>()
  for (const order of turns.flatMap(t => t.orders).reverse()) {
    if (seen.has(order.order_id)) continue
    seen.add(order.order_id)
    if (!['DELIVERED', 'CANCELLED'].includes(order.status)) return order.order_id
  }
}

export class RequestError extends Error {
  constructor(public status: number, message: string) { super(message) }
}

export async function request(path: string, method = 'GET', body?: unknown, signal?: AbortSignal) {
  const res = await fetch('/api/' + path, {
    method, signal, headers: { 'Content-Type': 'application/json', 'X-Twiggy-Client': 'web' },
    body: JSON.stringify(body)
  })
  if (!res.ok) {
    const data = await res.json().catch(() => null)
    const detail = data?.detail
    const fallback = res.status === 401 ? 'Your session has expired. Please sign in again.'
      : 'Request failed (' + res.status + '). Please try again.'
    throw new RequestError(res.status, typeof detail === 'string' ? detail : detail?.[0]?.msg ?? data?.message ?? fallback)
  }
  return res
}

export async function api<T>(path: string, signal?: AbortSignal): Promise<T> {
  return (await request(path, 'GET', undefined, signal)).json()
}

export async function readStream(res: Response, separator: string, handle: (line: string) => void) {
  if (!res.body) throw new Error('Missing response')
  const reader = res.body.pipeThrough(new TextDecoderStream()).getReader()
  let pending = ''
  for (;;) {
    const { value, done } = await reader.read()
    const lines = (pending + (value ?? '')).split(separator)
    if (!done) pending = lines.pop() ?? ''
    for (const line of lines) if (line.trim()) handle(line)
    if (done) return
  }
}
