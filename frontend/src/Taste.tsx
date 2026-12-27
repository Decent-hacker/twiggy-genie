import { useEffect, useRef, type ReactNode } from 'react'
import { Icon } from './Icon'

type Level = 'ask' | 'less' | 'menu' | 'extra'
/** What the user likes. It changes the order of suggestions and what the kitchen is asked for. */
export type Likes = { spice: Level; sweet: Level; cuisines: string[]; first: 'rating' | 'time' | 'price'; kitchen: string[] }

const CUISINES = ['Biryani', 'Chinese', 'Desserts', 'Healthy', 'North Indian', 'Seafood', 'South Indian', 'Street Food']
const FIRST = { rating: 'Best rated', time: 'Quickest', price: 'Lowest price' }
const KITCHEN = { 'no onion': 'No onion', 'no garlic': 'No garlic', 'no coriander': 'No coriander', 'less oil': 'Less oil', 'less salt': 'Less salt' }
const levels = (kind: string) => ({ ask: 'Ask me each time', less: `Less ${kind}`, menu: 'As on the menu', extra: `Extra ${kind}` })

export const hasTaste = (likes?: Likes) => Boolean(likes && (likes.spice !== 'ask' || likes.sweet !== 'ask'
  || likes.cuisines.length || likes.first !== 'rating' || likes.kitchen.length))

export function readTaste(form: FormData): Likes {
  return {
    spice: form.get('spice') as Level, sweet: form.get('sweet') as Level, first: form.get('first') as Likes['first'],
    cuisines: form.getAll('cuisines').map(String), kitchen: form.getAll('kitchen').map(String)
  }
}

type QuestionProps = { title: string; name: keyof Likes; choices: Record<string, string>; chosen: string | string[]; children?: ReactNode }

function Question({ title, name, choices, chosen, children }: QuestionProps) {
  return <fieldset><legend>{title}</legend>
    {Object.entries(choices).map(([id, text]) => <label className="choice" key={id}>
      <input type={Array.isArray(chosen) ? 'checkbox' : 'radio'} name={name} value={id}
        defaultChecked={Array.isArray(chosen) ? chosen.includes(id) : chosen === id} /><Icon name="check" size={16} />{text}
    </label>)}
    {children}
  </fieldset>
}

export function TasteQuestions({ likes, focus }: { likes?: Likes; focus: boolean }) {
  const top = useRef<HTMLElement>(null)
  useEffect(() => {
    if (!focus) return
    top.current?.scrollIntoView()
    top.current?.querySelector('input')?.focus({ preventScroll: true })
  }, [focus])

  return <section ref={top} aria-labelledby="taste-title">
    <h2 id="taste-title">Your taste</h2>
    <p>All optional. Genie uses this to suggest food and to tell the kitchen.</p>
    <Question title="How spicy do you like your food?" name="spice" choices={levels('spicy')} chosen={likes?.spice ?? 'ask'} />
    <Question title="How sweet do you like desserts?" name="sweet" choices={levels('sweet')} chosen={likes?.sweet ?? 'ask'} />
    <Question title="Which food do you like most?" name="cuisines" choices={Object.fromEntries(CUISINES.map(c => [c, c]))} chosen={likes?.cuisines ?? []}>
      <p>These come first when Genie suggests food. Not every kind is sold in every city.</p>
    </Question>
    <Question title="What should come first in suggestions?" name="first" choices={FIRST} chosen={likes?.first ?? 'rating'} />
    <Question title="Anything for the kitchen on every order?" name="kitchen" choices={KITCHEN} chosen={likes?.kitchen ?? []}>
      <p>These are requests, not a guarantee. For an allergy, use “Allergens to avoid” above.</p>
    </Question>
  </section>
}
