// Run with: npm --prefix frontend test
import assert from 'node:assert/strict'
import { readdirSync, readFileSync } from 'node:fs'
import { test } from 'node:test'

const css = readFileSync(new URL('./theme.css', import.meta.url), 'utf8')
const colours = new Map([...css.slice(0, css.indexOf('@media')).matchAll(/--([\w-]+): light-dark\((#\w{6}), (#\w{6})\)/g)].map(m => [m[1], [m[2], m[3]]]))

/** WCAG 2 contrast, from 1 to 21. */
function contrast(a: string, b: string) {
  const [x, y] = [a, b].map(hex => [1, 3, 5].map(i => parseInt(hex.slice(i, i + 2), 16) / 255)
    .map(c => c <= .04045 ? c / 12.92 : ((c + .055) / 1.055) ** 2.4)
    .reduce((sum, c, i) => sum + c * [.2126, .7152, .0722][i], 0)).sort((p, q) => q - p)
  return (x + .05) / (y + .05)
}
function check(on: string[], what: string[], least: number) {
  for (const ground of on) for (const colour of what) for (const [i, theme] of ['light', 'dark'].entries()) {
    const [a, b] = [colour, ground].map(name => colours.get(name)?.[i] ?? assert.fail(`no colour --${name}`))
    assert.ok(contrast(a, b) >= least, `${theme}: --${colour} on --${ground} is ${contrast(a, b).toFixed(2)}, less than ${least}`)
  }
}

test('words can be read on every surface, in both themes', () => {
  check(['cream', 'paper', 'card', 'hover', 'soft', 'glow', 'glow-2'], ['ink', 'ink-2', 'link'], 4.5)
  check(['soft'], ['soft-ink'], 4.5)
  check(['cream', 'paper', 'card'], ['chilli', 'veg', 'egg', 'nonveg', 'bad', 'good-ink'], 4.5)
  check(['good'], ['ink', 'ink-2', 'link', 'good-ink'], 4.5)
  check(['bad-bg'], ['ink', 'bad'], 4.5)
  check(['good-ink', 'ink-2'], ['card'], 4.5)
  check(['action', 'action-d'], ['action-ink'], 4.5)
  check(['bar', 'bar-hover'], ['bar-ink'], 4.5)
  check(['hero', 'glow', 'glow-2'], ['hero-ink'], 4.5)
  check(['badge'], ['badge-ink'], 4.5)
  check(['bubble'], ['bubble-ink'], 4.5)
})

test('edges of controls can be seen', () => {
  check(['cream', 'paper', 'card'], ['field-line', 'action-line'], 3)
  check(['card', 'bad-bg'], ['bad-line'], 3)
  check(['cream', 'paper', 'card', 'bar', 'hero', 'glow'], ['link'], 3) // The ring around what has the keyboard focus
})

test('the welcome lines and the edge of the message box can be seen', () => {
  check(['cream', 'paper', 'card', 'hero', 'glow', 'glow-2'], ['g1', 'g2', 'g3'], 3) // Big words and lines need 3, not 4.5
})

test('colours are only written in theme.css', () => {
  const folder = new URL('./', import.meta.url)
  for (const file of readdirSync(folder).filter(f => f.endsWith('.css') && f !== 'theme.css')) {
    const found = readFileSync(new URL(file, folder), 'utf8').replace(/^\s*mask:.*$/gm, '').match(/#[\da-f]{3,8}\b|\b(rgba?|hsla?|oklch)\(/gi)
    assert.equal(found, null, file)
  }
})
