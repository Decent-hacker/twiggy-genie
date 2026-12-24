import { useEffect, useState } from 'react'
import './meal-prompts.css'

export interface MealPromptsProps {
  onSend: (message: string) => void
  busy: boolean
}

const HINGLISH = '₹300 ke andar kuch teekha dikhao, moongfali nahi'
const ENGLISH = 'Show me vegetarian options under ₹250'

const IST = 'Asia/Kolkata'

function istParts(now: Date): { hour: number; label: string } {
  try {
    const hour = Number(new Intl.DateTimeFormat('en-GB', { timeZone: IST, hour: '2-digit', hourCycle: 'h23' }).format(now))
    const label = new Intl.DateTimeFormat('en-IN', { timeZone: IST, hour: 'numeric', minute: '2-digit', hour12: true }).format(now)
    return { hour: Number.isFinite(hour) ? hour % 24 : 12, label: label.replace(/\s+/g, ' ').toUpperCase() }
  } catch {
    // Fallback: derive IST (UTC+05:30) manually.
    const ist = new Date(now.getTime() + 330 * 60000)
    const h = ist.getUTCHours()
    const m = String(ist.getUTCMinutes()).padStart(2, '0')
    return { hour: h, label: `${h % 12 || 12}:${m} ${h < 12 ? 'AM' : 'PM'}` }
  }
}

function daypart(hour: number): string {
  if (hour >= 5 && hour < 11) return 'Breakfast'
  if (hour >= 11 && hour < 15) return 'Lunch'
  if (hour >= 15 && hour < 19) return 'Evening snacks'
  if (hour >= 19 && hour < 23) return 'Dinner'
  return 'Late-night bites'
}

export function MealPrompts({ onSend, busy }: MealPromptsProps) {
  const [now, setNow] = useState(() => new Date())

  useEffect(() => {
    const id = window.setInterval(() => setNow(new Date()), 60_000)
    return () => window.clearInterval(id)
  }, [])

  const { hour, label } = istParts(now)
  const part = daypart(hour)

  return (
    <div className="mp" role="group" aria-label="Start prompts">
      <button
        type="button"
        className="mp-main"
        disabled={busy}
        onClick={() => onSend('suggest for now')}
      >
        <svg aria-hidden="true" width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round">
          <circle cx="12" cy="12" r="9" />
          <path d="M12 6.5V12l3.5 2" />
        </svg>
        <span className="mp-main-text">
          <span className="mp-main-title">Suggest for now</span>
          <span className="mp-main-sub">{part} · {label} IST</span>
        </span>
      </button>

      <button type="button" className="mp-weather" disabled={busy} onClick={() => onSend('suggest for the weather')}>
        Suggest for the weather outside
      </button>

      <div className="mp-row">
        <button type="button" className="mp-chip" disabled={busy} onClick={() => onSend(HINGLISH)}>
          <span className="mp-tag">Hinglish</span>
          <span className="mp-quote">“{HINGLISH}”</span>
        </button>
        <button type="button" className="mp-chip" disabled={busy} onClick={() => onSend(ENGLISH)}>
          <span className="mp-tag">English</span>
          <span className="mp-quote">“{ENGLISH}”</span>
        </button>
      </div>
    </div>
  )
}
