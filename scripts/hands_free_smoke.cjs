'use strict';
// Hands-free smoke test: wake phrase, spoken replies, spoken yes, switching off.
// Usage: BASE_URL=https://host node scripts/hands_free_smoke.cjs
// Requires Playwright, Chrome, and Windows to make the spoken clips (or CLIPS=folder with wav files).
// The clips play into a fake microphone and reach the real speech detector. What the
// speech service would write is filled in here, unless LIVE_SPEECH=1 sends them to it.
// Prints only stage names. DEBUG=1 prints the error of a failing stage.

const { chromium } = require('playwright');
const { execFileSync } = require('node:child_process');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');

const CLIPS = {
  talk: 'I think we should leave at nine tomorrow',
  wake: 'Hey Genie',
  add: 'Add dish D 0 0 0 1',
  mild: 'Less spicy',
  yes: 'Yes',
  oneBreath: 'Hey Genie, show my cart',
  stop: 'Stop',
  repeat: 'Repeat that',
};
const WRITTEN = { ...CLIPS, add: 'add D0001', yes: 'Yes.', stop: 'Stop.' };

let stage = 'init';
async function step(name, fn) {
  stage = name;
  await fn();
  console.log('ok   ' + name);
}
function assert(cond, what = 'assertion failed') {
  if (!cond) throw new Error(what);
}

function makeClips() {
  if (process.env.CLIPS) return process.env.CLIPS;
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'hands-free-'));
  const lines = Object.entries(CLIPS).map(([name, text]) =>
    `$v.SetOutputToWaveFile('${path.join(dir, name + '.wav')}'); $v.Speak('${text}')`);
  execFileSync('powershell', ['-NoProfile', '-Command',
    `Add-Type -AssemblyName System.Speech; $v = New-Object System.Speech.Synthesis.SpeechSynthesizer; ${lines.join('; ')}; $v.Dispose()`]);
  return dir;
}

async function main() {
  const base = new URL(process.env.BASE_URL).origin;
  const live = process.env.LIVE_SPEECH === '1';
  const dir = makeClips();
  const clips = Object.fromEntries(Object.keys(CLIPS).map(name => [name, fs.readFileSync(path.join(dir, name + '.wav')).toString('base64')]));
  const browser = await chromium.launch({ channel: 'chrome', headless: true, args: ['--autoplay-policy=no-user-gesture-required'] });
  try {
    const context = await browser.newContext({ viewport: { width: 1280, height: 800 } });
    context.setDefaultTimeout(15000);
    await context.addInitScript(clips => {
      window.__csp = 0;
      // The ten-minute switch-off can be fired by hand, and sounds are counted.
      const later = window.setTimeout.bind(window);
      window.setTimeout = (fn, ms, ...rest) => {
        if (ms === 600000) window.__unused = fn;
        return later(fn, ms, ...rest);
      };
      window.__sounds = 0;
      const tone = AudioContext.prototype.createOscillator;
      AudioContext.prototype.createOscillator = function () { window.__sounds++; return tone.call(this); };
      document.addEventListener('securitypolicyviolation', () => { window.__csp++; });
      // A microphone that is silent until a clip is played into it.
      navigator.mediaDevices.getUserMedia = async () => {
        const ctx = window.__mic ??= new AudioContext();
        const out = window.__out = ctx.createMediaStreamDestination();
        window.__tracks = out.stream.getTracks();
        return out.stream;
      };
      window.__say = async name => {
        const bytes = Uint8Array.from(atob(clips[name]), c => c.charCodeAt(0));
        const source = window.__mic.createBufferSource();
        source.buffer = await window.__mic.decodeAudioData(bytes.buffer);
        source.connect(window.__out);
        await new Promise(done => { source.onended = done; source.start(); });
      };
      // Headless Chrome has no voices, so the test decides when a reply ends.
      window.__spoken = [];
      window.speechSynthesis.speak = words => { window.__spoken.push(words.text); window.__end = () => words.onend(); };
    }, clips);
    const page = await context.newPage();
    let pageErrors = 0;
    page.on('pageerror', e => { pageErrors++; if (process.env.DEBUG) console.log(String(e)); });
    let playing = '';
    const checks = [];
    await page.route('**/api/voice/transcribe*', route => {
      const purpose = new URL(route.request().url()).searchParams.get('purpose');
      checks.push(purpose + ':' + playing);
      if (live) return route.continue();
      return route.fulfill({ json: { text: WRITTEN[playing], language: 'en', detected: true, provider: 'test' } });
    });
    if (!live) {
      // Without a service the server sends the text, and the browser reads it.
      await page.route('**/api/voice/speak', async route => {
        const response = await route.fetch();
        const body = response.ok() ? await response.json() : null;
        return body ? route.fulfill({ json: { ...body, audio: null } }) : route.fulfill({ response });
      });
    }
    const bar = page.locator('.hf');
    const say = async name => { playing = name; await page.evaluate(n => window.__say(n), name); };
    const shows = text => bar.getByText(text).waitFor();
    const users = page.locator('.g-msg.g-user');
    const api = p => page.evaluate(p => fetch('/api/' + p, { headers: { 'X-Twiggy-Client': 'web' } }).then(r => r.json()), p);
    const finishReading = async () => {
      await shows('Speaking');
      if (!live) await page.evaluate(() => window.__end());
      await shows('Listening');
    };

    await step('setup explains itself and refuses a yes in the phrase', async () => {
      await page.goto(base + '/');
      await page.getByRole('button', { name: /Try the demo/ }).click();
      await page.getByRole('button', { name: 'Hands-free' }).click();
      const dialog = page.getByRole('dialog', { name: 'Hands-free ordering' });
      await dialog.getByText('Silence stays on your device').waitFor();
      await dialog.getByLabel('Wake phrase').fill('Yes Genie');
      assert(await dialog.getByRole('button', { name: 'Turn on' }).isDisabled(), 'a yes in the phrase');
      await dialog.getByRole('button', { name: 'Say it' }).click();
      await dialog.getByText('Say your phrase now').waitFor();
      await page.waitForFunction(() => window.__out);
      await say('wake');
      await dialog.getByText('Check the spelling').waitFor();
      const heard = await dialog.getByLabel('Wake phrase').inputValue();
      assert(live || heard === 'Hey Genie', 'the spoken phrase');
      checks.length = 0;
      await dialog.getByLabel('Wake phrase').fill('Hey Genie');
      await dialog.getByRole('button', { name: 'Turn on' }).click();
      await shows('Say “Hey Genie”');
      await shows('Mic on');
    });

    await step('silence is not sent', async () => {
      await page.waitForTimeout(2500);
      assert(checks.length === 0, 'silence was sent');
    });

    await step('normal talk does nothing', async () => {
      await say('talk');
      await page.waitForTimeout(2500);
      assert(checks.every(c => c === 'wake:talk') && checks.length <= 1, checks.join());
      await shows('Say “Hey Genie”');
      assert(await users.count() === 0, 'talk became a message');
    });

    await step('the phrase wakes Genie, and the next words are sent', async () => {
      await say('wake');
      await shows('Listening');
      assert(await page.evaluate(() => window.__sounds) === 1, 'no sound');
      await say('add');
      await shows('Speaking');
      assert(!(await api('cart')).quantities.D0001 && await users.count() === 1, 'added before the answer');
      await finishReading();
    });

    await step('how spicy is asked and answered by voice', async () => {
      await say('mild');
      await shows('Speaking');
      const cart = await api('cart');
      assert(cart.quantities.D0001 === 1 && cart.lines[0].taste === 'less spicy' && await users.count() === 2);
    });

    await step('Genie does not hear itself', async () => {
      const before = checks.length;
      await say('wake');
      await page.waitForTimeout(1500);
      assert(checks.length === before, 'the microphone was on');
      const said = await page.evaluate(() => window.__spoken.at(-1) ?? '');
      assert(live || said.includes('343'), 'the total is read out');
      await finishReading();
    });

    await step('a yes after a skipped reading only asks again', async () => {
      await say('add');
      await shows('Speaking');
      await page.keyboard.press('Escape');
      await shows('Listening');
      await say('yes');
      await finishReading();
      assert((await api('orders')).length === 0, 'ordered without reading it out');
    });

    await step('a spoken yes places the order that was read out', async () => {
      await say('yes');
      await page.getByText(/Order placed/i).first().waitFor();
      assert((await api('orders')).length === 1);
      await finishReading();
    });

    await step('repeat reads the last reply again', async () => {
      const before = await users.count();
      await say('repeat');
      await shows('Speaking');
      const said = await page.evaluate(() => window.__spoken.slice(-2));
      assert(live || said[0] === said[1], 'something else was read');
      assert(await users.count() === before, 'repeat became a message');
      await finishReading();
    });

    await step('stop goes back to waiting', async () => {
      await say('stop');
      await shows('Say “Hey Genie”');
    });

    await step('the phrase and a request in one breath', async () => {
      const before = await users.count();
      await say('oneBreath');
      await shows('Speaking');
      // By ear, "cart" and "card" are the same. Genie understands both.
      assert(await users.count() === before + 1 && /show my car[dt]/i.test(await users.last().innerText()));
      await page.keyboard.press('Escape');
      await shows('Listening');
    });

    await step('after eight quiet seconds it waits for the phrase again', async () => {
      const start = Date.now();
      await shows('Say “Hey Genie”');
      const seconds = (Date.now() - start) / 1000;
      assert(seconds > 6.5 && seconds < 10, seconds + ' s');
    });

    await step('ten minutes without use turn it off', async () => {
      await page.evaluate(() => window.__unused());
      await shows('10 minutes without use');
      assert(await page.evaluate(() => window.__tracks.every(t => t.readyState === 'ended')), 'microphone still on');
      await bar.getByRole('button', { name: 'Hands-free' }).click();
      await shows('Say “Hey Genie”');
    });

    await step('turning off ends the microphone, and so does leaving the tab', async () => {
      await bar.getByRole('button', { name: 'Turn off' }).click();
      assert(await page.evaluate(() => window.__tracks.every(t => t.readyState === 'ended')), 'microphone still on');
      await bar.getByRole('button', { name: 'Hands-free' }).click();
      await shows('Mic on');
      await page.evaluate(() => {
        Object.defineProperty(document, 'hidden', { value: true, configurable: true });
        document.dispatchEvent(new Event('visibilitychange'));
      });
      await shows('because you left this tab');
      assert(await page.evaluate(() => window.__tracks.every(t => t.readyState === 'ended')), 'microphone still on');
      await page.evaluate(() => { delete document.hidden; });
    });

    await step('an early stop never opens the microphone, and logout closes it at once', async () => {
      await page.evaluate(() => { window.__tracks = []; });
      await bar.getByRole('button', { name: 'Hands-free' }).click();
      await bar.getByRole('button', { name: 'Turn off' }).click();
      await bar.getByRole('button', { name: 'Hands-free' }).click();
      await shows('Say “Hey Genie”');
      const tracks = await page.evaluate(() => window.__tracks.length);
      assert(tracks === 1, 'could not start again');
      await page.route('**/api/auth/logout', () => {});  // The server never answers.
      await page.getByRole('button', { name: 'Log out' }).click();
      await page.waitForFunction(() => window.__tracks.every(t => t.readyState === 'ended'));
      assert(await bar.count() === 0);
    });

    await step('fits a phone, with no page errors or CSP violations', async () => {
      await page.setViewportSize({ width: 360, height: 740 });
      await page.waitForTimeout(300);
      assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), 'page scrolls sideways');
      if (process.env.SHOT_DIR) await page.screenshot({ path: path.join(process.env.SHOT_DIR, 'hands-free-phone.png') });
      assert(pageErrors === 0 && await page.evaluate(() => window.__csp) === 0);
    });
  } finally {
    await browser.close();
    if (!process.env.CLIPS) fs.rmSync(dir, { recursive: true, force: true });
  }
  console.log('PASS hands-free smoke');
}

main().catch(error => {
  console.log('FAIL at: ' + stage);
  if (process.env.DEBUG) console.log(String(error).slice(0, 600));
  process.exit(1);
});
