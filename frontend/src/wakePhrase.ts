/** The words that wake Genie. Everything here runs on the user's device. */
export const DEFAULT_PHRASE = 'Hey Genie'

// A wake phrase must never sound like an answer to "Shall I place this order?"
const ANSWERS = new Set(('yes yeah yep yup ok okay sure confirm no nope cancel haan han haa ji nahi nahin na theek thik '
  + 'हाँ हां जी ठीक नहीं ना না হ্যাঁ হ্যা হো नाही होय అవును కాదు వద్దు ஆம் ஆமா இல்லை வேண்டாம் હા ના ہاں جی نہیں ಹೌದು ಇಲ್ಲ ಬೇಡ '
  + 'ହଁ ନା അതെ ഇല്ല വേണ്ട ਹਾਂ ਨਹੀਂ হয় নহয় हो होइन छैन sí si oui non نعم لا ja nein sim não nao はい いいえ').split(' '))

const clean = (text: string) => text.normalize('NFKC').toLowerCase().replace(/[^\p{L}\p{M}\p{N}]+/gu, ' ').trim()

/** Why this phrase cannot be used, or '' if it can. */
export function phraseProblem(phrase: string) {
  const words = clean(phrase).split(' ')
  if (words.length < 2 || words.length > 4) return 'Use 2 to 4 words.'
  if (words.some(word => ANSWERS.has(word))) return 'Leave out words like yes, no and OK.'
  if (words.join('').length < 6) return 'Use a slightly longer phrase.'
  return ''
}

/** "Jenny", "Jinni" and "Genie" sound the same, and speech recognition writes any of them. */
const sound = (word: string) => word.replace(/j/g, 'g').replace(/ph/g, 'f').replace(/ea|ee|ie|ey|y/g, 'i').replace(/(.)\1+/gu, '$1')

function distance(a: string, b: string) {
  let row = Array.from({ length: b.length + 1 }, (_, i) => i)
  for (let i = 1; i <= a.length; i++) {
    const next = [i]
    for (let j = 1; j <= b.length; j++) {
      next[j] = Math.min(row[j] + 1, next[j - 1] + 1, row[j - 1] + (a[i - 1] === b[j - 1] ? 0 : 1))
    }
    row = next
  }
  return row[b.length]
}

/** What was said after the wake phrase ('' if nothing), or null if this was not the phrase. */
export function afterPhrase(heard: string, phrase: string) {
  const said = clean(heard).split(' ')
  const wanted = clean(phrase).split(' ')
  const target = sound(wanted.join(''))
  const allowed = target.length >= 12 ? 2 : target.length >= 5 ? 1 : 0
  // Speech recognition may join or split words, such as "heygenie".
  for (const count of [wanted.length, wanted.length - 1, wanted.length + 1]) {
    if (count <= said.length && distance(sound(said.slice(0, count).join('')), target) <= allowed) {
      return said.slice(count).join(' ')
    }
  }
  return null
}

/** Short commands for the voice itself. Everything else goes to Genie. */
export function voiceCommand(text: string) {
  const said = clean(text)
  if (/^(stop|stop talking|stop listening|be quiet|bas|ruko|बस|रुको)$/.test(said)) return 'stop'
  if (/^(repeat|repeat that|say that again|say it again|phir se bolo|dobara bolo|फिर से बोलो|दोबारा बोलो)$/.test(said)) return 'repeat'
  if (/^(turn off|mic off|turn off the mic|turn off the microphone|mic band karo|माइक बंद करो)$/.test(said)) return 'off'
  return ''
}

const KEY = 'twiggy.wake'

export function savedPhrase() {
  try {
    const phrase = localStorage.getItem(KEY) ?? ''
    return phraseProblem(phrase) ? '' : phrase
  } catch { return '' }
}

export function rememberPhrase(phrase: string) {
  try { localStorage.setItem(KEY, phrase) } catch { /* Storage may be blocked. */ }
}
