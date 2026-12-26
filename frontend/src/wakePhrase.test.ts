// Run with: npm --prefix frontend test
import assert from 'node:assert/strict'
import { test } from 'node:test'
import { afterPhrase, phraseProblem, voiceCommand } from './wakePhrase.ts'

test('hears the phrase the ways speech recognition writes it', () => {
  for (const heard of ['Hey Genie', 'hey, genie!', 'Hey Jenny.', 'Hey Jeannie', 'hey jinni', 'HeyGenie', 'Hey Geni', 'hay genie']) {
    assert.equal(afterPhrase(heard, 'Hey Genie'), '', heard)
  }
  assert.equal(afterPhrase('ஹே ஜீனி', 'ஹே ஜீனி'), '')
  assert.equal(afterPhrase('नमस्ते दोस्त।', 'नमस्ते दोस्त'), '')
})

test('keeps what was said after the phrase', () => {
  assert.equal(afterPhrase('Hey Genie, show me my cart.', 'Hey Genie'), 'show me my cart')
  assert.equal(afterPhrase('Hey Jenny add D0001', 'Hey Genie'), 'add d0001')
})

test('ignores everything else', () => {
  for (const heard of ['', 'Hey', 'Genie', 'Hey Danny', 'Hey Jane', 'hey guys', 'say hey genie', 'hygiene', 'they generally eat at nine',
    'I told Genie yesterday', 'okay google', 'hey there', 'yes', 'place the order', 'can you hear me', 'hi honey']) {
    assert.equal(afterPhrase(heard, 'Hey Genie'), null, heard)
  }
})

test('refuses short phrases and phrases with an answer in them', () => {
  for (const good of ['Hey Genie', 'Suno Twiggy', 'நல்ல ஜீனி வா', 'ok computer please'.replace('ok ', '')]) assert.equal(phraseProblem(good), '', good)
  for (const bad of ['', 'Genie', 'hi yo', 'one two three four five', 'yes genie', 'Genie okay', 'हाँ जिनी सुनो', 'ஆம் ஜீனி', 'Oui Genie', 'はい ジーニー さん']) {
    assert.notEqual(phraseProblem(bad), '', bad)
  }
})

test('knows its own commands and nothing longer', () => {
  assert.equal(voiceCommand('Stop.'), 'stop')
  assert.equal(voiceCommand('Repeat that'), 'repeat')
  assert.equal(voiceCommand('Turn off the mic'), 'off')
  for (const other of ['cancel', 'stop the order', 'yes', 'repeat my order', 'turn off peanuts']) assert.equal(voiceCommand(other), '', other)
})
