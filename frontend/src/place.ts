/** Where the user was, for as long as this page is open: an unsent message, and how far each chat was scrolled. */
export const place = { draft: '', tops: new Map<string, number>() }

/** The next person to sign in on this device must not see it. */
export function forget() {
  place.draft = ''
  place.tops.clear()
}
