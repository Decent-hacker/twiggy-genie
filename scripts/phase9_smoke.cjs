'use strict';
// Phase 9 browser smoke test: group cart sharing, voice-draft input, weather chat.
// Usage: BASE_URL=https://host node scripts/phase9_smoke.cjs
// Requires an already-installed Playwright (require('playwright')) and Chrome.
//
// Flow (two isolated browser contexts, both synthetic signups, same city, veg):
//   owner : signup -> "D0001 add karo" -> start group (POST /api/group contract)
//   guest : signup -> opens /#group=TOKEN -> GET /api/group/shared -> adds D0001 (qty 1)
//   owner : cart updates by itself, and after a reload shows qty 2
//           and the shared total (GET /api/group)
//   guest : cannot check out / preview the shared cart
//   owner : revoke (DELETE /api/group 204) -> guest read/add now rejected
//   owner : recorded clip -> editable, unsent draft and one-shot browser fallback
//   owner : "suggest for the weather" -> no cart/order mutation
//
// Privacy: prints only stage names. Never logs emails, passwords, invite tokens,
// URLs with the token, response bodies, raw errors or page contents. The invite is
// kept in memory only. Speech uses synthetic tracks and a mocked endpoint.
//
// Selectors that depend on the group / voice UI are collected in SEL below; adapt
// them there. Everything else uses roles or the existing Genie markup.

const crypto = require('node:crypto');
const { chromium } = require('playwright');

const LOOPBACK = new Set(['localhost', '127.0.0.1', '[::1]', '::1']);
const TIMEOUT = 45000;
const DISH = 'D0001';
const CITY = 'Bengaluru';
const TRANSCRIPT = 'show me a mild dinner';
const DRAFT_SUFFIX = ' please';

const SEL = {
  // Owner: button that starts sharing / creates an invite.
  start: /start group|share (my )?cart|group (order|cart)|invite/i,
  // Owner: button that revokes the invite.
  revoke: /revoke|stop sharing|end (group|sharing)|cancel invite/i,
  // Guest: button on the shared dish that adds one portion.
  add: /^add\b|add to (shared |group )?cart|^\+$/i,
  // Anything that would check out / order / preview from the shared view.
  checkout: /check ?out|place order|preview order|pay\b|confirm order/i,
  // Panel that holds the group UI (region, dialog or complementary landmark).
  panel: /group|shared|invite/i,
  // Speech button next to the message box.
  mic: /^speak a message/i,
};

function baseUrl() {
  const raw = process.env.BASE_URL;
  if (!raw) throw new Error('BASE_URL is required');
  let u;
  try { u = new URL(raw); } catch { throw new Error('BASE_URL is invalid'); }
  if (u.username || u.password) throw new Error('BASE_URL must not contain credentials');
  if (u.search || u.hash || (u.pathname !== '/' && u.pathname !== '')) {
    throw new Error('BASE_URL must be a server root');
  }
  if (u.protocol !== 'https:' && !(u.protocol === 'http:' && LOOPBACK.has(u.hostname))) {
    throw new Error('BASE_URL must be https (http only for loopback)');
  }
  return u.origin;
}

let stage = 'init';
async function step(name, fn) {
  stage = name;
  await fn();
  console.log('ok   ' + name);
}

function assert(cond) {
  if (!cond) throw new Error('assertion failed');
}

const money = n => `\u20B9${Number(n).toLocaleString('en-IN')}`;
const isObj = v => typeof v === 'object' && v !== null;

// Same-origin API call from inside the page, so the session cookie is used and the
// web-client header is set. Returns only the status and parsed JSON (kept in memory).
async function api(page, method, path, opts = {}) {
  return page.evaluate(async ({ method, path, invite, body }) => {
    const headers = { 'X-Twiggy-Client': 'web' };
    if (invite) headers['X-Twiggy-Invite'] = invite;
    if (body !== undefined) headers['Content-Type'] = 'application/json';
    const r = await fetch(path, {
      method,
      credentials: 'same-origin',
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    let json = null;
    try { json = await r.json(); } catch { /* empty body */ }
    return { status: r.status, json };
  }, { method, path, invite: opts.invite || null, body: opts.body });
}

const asCart = d => (isObj(d) && isObj(d.cart) ? d.cart : d);
const qtyOf = (cart, id) => (isObj(cart) && isObj(cart.quantities) ? cart.quantities[id] || 0 : 0);

async function signUp(page, base, prefix) {
  const email = `${prefix}-${crypto.randomBytes(8).toString('hex')}@example.com`;
  const password = crypto.randomBytes(12).toString('base64url');
  await page.goto(base + '/', { waitUntil: 'domcontentloaded' });
  await page.getByRole('button', { name: /Create an account/i }).click();
  await page.getByRole('heading', { name: 'Create your account' }).waitFor();
  await page.getByLabel('Email').fill(email);
  await page.getByLabel('Password').fill(password);
  await page.locator('select[name="city"]').selectOption(CITY);
  await page.locator('input[name="budget"]').fill('1500');
  await page.locator('input[name="address"]').fill('12 Test Street, Indiranagar');
  await page.locator('select[name="diet"]').selectOption('veg');
  await page.getByRole('button', { name: 'Create account' }).click();
  await page.getByRole('heading', { name: 'Twiggy Genie' }).waitFor();
}

// Send a chat message and wait until Genie has replied and is idle again.
/** Genie asks how spicy or sweet a new dish should be. Tap an answer. */
async function taste(page, answer = 'As on the menu') {
  await page.locator('.g-tastes').getByRole('button', { name: answer }).click();
  await page.locator('.g-tastes').waitFor({ state: 'detached' });
}

async function say(page, text) {
  const users = page.locator('.g-msg.g-user');
  const before = await users.count();
  await page.getByLabel('Message Genie').fill(text);
  await page.getByRole('button', { name: 'Send' }).click();
  await page.waitForFunction(
    n => document.querySelectorAll('.g-msg.g-user').length > n,
    before,
    { timeout: TIMEOUT },
  );
  await page.getByRole('button', { name: 'Send' }).waitFor({ state: 'visible' });
}

async function openCartIfCollapsed(page) {
  const toggle = page.getByRole('button', { name: /^Cart/ });
  if (await toggle.isVisible() && (await toggle.getAttribute('aria-expanded')) === 'false') {
    await toggle.click();
  }
}

async function shot(page, name) {
  if (process.env.SHOT_DIR) await page.screenshot({ path: `${process.env.SHOT_DIR}/${name}.png` });
}

// Check for horizontal overflow at a size, then return to desktop.
async function fits(page, width, height, name, heading) {
  await page.setViewportSize({ width, height });
  await openCartIfCollapsed(page).catch(() => {});
  await page.waitForTimeout(300);
  assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  if (heading) assert(await page.getByRole('heading', { name: heading, exact: true }).first().isVisible());
  await shot(page, name);
  await page.setViewportSize({ width: 1366, height: 768 });
}

function groupPanel(page) {
  return page.getByRole('dialog', { name: SEL.panel });
}

function installSpeechStub(transcript) {
  const tracks = [];
  window.__speech = { starts: 0, media: 0, violations: 0, live: () => tracks.filter(t => t.readyState === 'live').length };
  document.addEventListener('securitypolicyviolation', () => window.__speech.violations++);
  navigator.mediaDevices.getUserMedia = async () => {
    window.__speech.media++;
    if (window.__speech.hold) await new Promise(resolve => { window.__speech.allow = resolve; });
    const context = new AudioContext();
    const { stream } = context.createMediaStreamDestination();
    const [track] = stream.getAudioTracks();
    tracks.push(track);
    const stop = track.stop.bind(track);
    track.stop = () => { stop(); void context.close(); };
    return stream;
  };
  window.MediaRecorder = class {
    static isTypeSupported(type) { return type === 'audio/webm;codecs=opus'; }
    constructor(stream, options) {
      this.mimeType = options.mimeType;
      this.state = 'inactive';
    }
    start() { this.state = 'recording'; }
    stop() {
      this.state = 'inactive';
      setTimeout(() => {
        this.ondataavailable?.({ data: new Blob([new Uint8Array([1, 2, 3])], { type: this.mimeType }) });
        this.onstop?.();
      }, 0);
    }
  };
  window.__spoken = [];
  window.speechSynthesis.speak = words => { window.__spoken.push(words.text); };
  class StubRecognition extends EventTarget {
    constructor() {
      super();
      this.lang = 'en-IN';
      this.continuous = false;
      this.interimResults = false;
      this.maxAlternatives = 1;
    }
    _fire(type, props) {
      const ev = new Event(type);
      Object.assign(ev, props || {});
      const handler = this['on' + type];
      if (typeof handler === 'function') handler.call(this, ev);
      this.dispatchEvent(ev);
    }
    start() {
      window.__speech.starts++;
      window.__speech.locale = this.lang;
      setTimeout(() => {
        this._fire('start');
        const alt = [{ transcript, confidence: 0.99 }];
        const result = Object.assign(alt, { isFinal: true });
        this._fire('result', { resultIndex: 0, results: [result] });
        this._fire('end');
      }, 50);
    }
    stop() { setTimeout(() => this._fire('end'), 0); }
    abort() { setTimeout(() => this._fire('end'), 0); }
  }
  window.SpeechRecognition = StubRecognition;
  window.webkitSpeechRecognition = StubRecognition;
}

async function voiceDraft(owner, calls) {
  const box = owner.getByLabel('Message Genie');
  const mic = owner.getByRole('button', { name: SEL.mic });
  const stop = owner.getByRole('button', { name: 'Stop and keep draft' });
  const language = owner.getByRole('button', { name: /Voice language/ });
  const search = owner.getByRole('combobox', { name: 'Search languages' });
  const ready = owner.getByText('Ready. Check it, then press Send');
  const live = () => owner.evaluate(() => window.__speech.live());
  const posts = [];
  let release;
  const pending = new Promise(resolve => { release = resolve; });
  const msgsBefore = await owner.locator('.g-msg.g-user').count();
  const callsBefore = calls();
  await owner.route('**/api/voice/transcribe?*', async route => {
    const req = route.request();
    const lang = new URL(req.url()).searchParams.get('language');
    const valid = req.method() === 'POST' && req.headers()['x-twiggy-client'] === 'web'
      && req.headers()['content-type'] === 'audio/webm;codecs=opus'
      && req.postDataBuffer()?.equals(Buffer.from([1, 2, 3]));
    posts.push(valid ? lang : null);
    if (posts.length === 1) await pending;
    if (posts.length === 3) return route.fulfill({ status: 502, json: { detail: { code: 'failed' } } });
    await route.fulfill({ json: { text: TRANSCRIPT, language: lang === 'auto' ? 'en' : lang,
      detected: lang === 'auto', provider: 'sarvam' } });
  });
  await box.waitFor();
  await owner.evaluate(() => { window.__speech.hold = true; });
  await mic.click();
  await owner.getByText('Allow the microphone').waitFor();
  await owner.keyboard.press('Escape');
  await mic.waitFor();
  await owner.evaluate(() => { window.__speech.hold = false; window.__speech.allow(); });
  await mic.click();
  await owner.getByText('Listening', { exact: true }).waitFor();
  assert(await live() === 1);
  await stop.click();
  await owner.getByText('Writing what you said').waitFor();
  assert(await live() === 0);
  release();
  await ready.waitFor();
  await owner.waitForFunction(t => document.querySelector('textarea[aria-label="Message Genie"]')?.value === t, TRANSCRIPT);
  await owner.waitForTimeout(500);
  assert(await live() === 0 && posts.join() === 'auto');
  assert(calls() === callsBefore && await owner.locator('.g-msg.g-user').count() === msgsBefore);
  assert(await box.isEditable());
  await owner.getByText('Heard: English').waitFor();
  await owner.getByRole('button', { name: 'Change', exact: true }).click();
  await search.fill('हिन्दी');
  assert(await owner.getByRole('option').count() === 1);
  await search.press('Enter');
  await ready.waitFor();
  assert(posts.join() === 'auto,hi' && await live() === 0);
  assert(await owner.evaluate(() => window.__speech.media === 2));
  await box.fill(TRANSCRIPT + DRAFT_SUFFIX);
  assert(await box.inputValue() === TRANSCRIPT + DRAFT_SUFFIX);
  await owner.waitForTimeout(300);
  assert(calls() === callsBefore);
  await box.fill('');

  await mic.click();
  await stop.click();
  await owner.getByText("Our speech service didn't answer. Tap the mic to try your browser's.").waitFor();
  assert(await owner.evaluate(() => window.__speech.starts === 0));
  await mic.click();
  await ready.waitFor();
  assert(await box.inputValue() === TRANSCRIPT);
  assert(await owner.evaluate(() => window.__speech.starts === 1 && window.__speech.locale === 'hi-IN' && window.__speech.media === 3));
  assert(posts.join() === 'auto,hi,hi' && calls() === callsBefore);
  await box.fill('');

  // Typing while a clip is being read wins over the late transcript.
  let late;
  const held = new Promise(resolve => { late = resolve; });
  await owner.unroute('**/api/voice/transcribe?*');
  await owner.route('**/api/voice/transcribe?*', async route => {
    posts.push('late');
    await held;
    await route.fulfill({ json: { text: 'yes', language: 'en', detected: false, provider: 'sarvam' } }).catch(() => {});
  });
  await mic.click();
  await stop.click();
  await owner.getByText('Writing what you said').waitFor();
  await box.pressSequentially('no peanuts');
  late();
  await owner.waitForTimeout(500);
  assert(await box.inputValue() === 'no peanuts');
  await mic.waitFor();
  posts.pop();
  await box.fill('');

  await owner.setViewportSize({ width: 390, height: 844 });
  const cart = owner.getByRole('button', { name: /^Cart/ });
  if (await cart.getAttribute('aria-expanded') === 'true') await cart.click();
  const fitsScreen = locator => locator.evaluate(el => {
    const r = el.getBoundingClientRect();
    return r.left >= 0 && r.right <= innerWidth && r.top >= 0 && r.bottom <= innerHeight && r.width >= 100;
  });
  await language.click();
  await search.waitFor();
  assert(await owner.getByRole('option').count() === 21);
  assert(await fitsScreen(box) && await fitsScreen(owner.getByRole('listbox')));
  await search.fill('japan');
  assert(await owner.getByRole('option', { name: /日本語/ }).count() === 1);
  await search.press('Escape');
  assert(await language.evaluate(el => document.activeElement === el));
  await language.press('Enter');
  await search.press('ArrowUp');
  await search.press('ArrowUp');
  await search.press('Enter');
  assert(/Auto-detect/.test(await language.getAttribute('aria-label')));
  await mic.click();
  await stop.waitFor();
  assert(await live() === 1 && await fitsScreen(box));
  await owner.getByRole('button', { name: 'Cancel voice input' }).click();
  await mic.waitFor();
  assert(await live() === 0 && posts.length === 3 && calls() === callsBefore);
  assert(await owner.evaluate(() => window.__speech.violations === 0));
  await owner.setViewportSize({ width: 1366, height: 768 });
}

async function main() {
  const base = baseUrl();
  const browser = await chromium.launch({ channel: 'chrome', headless: true });
  try {
    const ownerCtx = await browser.newContext({ viewport: { width: 1366, height: 768 } });
    const guestCtx = await browser.newContext({ viewport: { width: 1366, height: 768 } });
    ownerCtx.setDefaultTimeout(TIMEOUT);
    guestCtx.setDefaultTimeout(TIMEOUT);
    await ownerCtx.addInitScript(installSpeechStub, TRANSCRIPT);

    const owner = await ownerCtx.newPage();
    const guest = await guestCtx.newPage();
    let pageErrors = 0;
    owner.on('pageerror', () => { pageErrors++; });
    guest.on('pageerror', () => { pageErrors++; });
    // Count Genie chat posts from the owner page (count only, no bodies).
    let ownerGenieCalls = 0;
    owner.on('request', req => {
      try {
        if (req.method() === 'POST' && new URL(req.url()).pathname === '/api/genie') ownerGenieCalls++;
      } catch { /* ignore */ }
    });

    let invite = '';
    let startTotal = 0;
    let sharedTotal = 0;

    await step('owner and guest sign up (same city, synthetic)', async () => {
      await signUp(owner, base, 'p9-owner');
      await signUp(guest, base, 'p9-guest');
    });

    await step('owner starts with a non-empty cart (D0001)', async () => {
      await say(owner, `${DISH} add karo`);
      await taste(owner);
      await openCartIfCollapsed(owner);
      await owner.locator('.g-lines li', { hasText: DISH }).waitFor();
      const r = await api(owner, 'GET', '/api/cart');
      assert(r.status === 200 && qtyOf(asCart(r.json), DISH) === 1);
      startTotal = Number(asCart(r.json).total);
      assert(startTotal > 0);
    });

    await step('group endpoints reject anonymous callers', async () => {
      const anon = await browser.newContext();
      try {
        const p = await anon.newPage();
        await p.goto(base + '/', { waitUntil: 'domcontentloaded' });
        const r = await api(p, 'GET', '/api/group');
        assert(r.status === 401);
        const s = await api(p, 'POST', '/api/group');
        assert(s.status === 401);
      } finally {
        await anon.close();
      }
    });

    await step('owner starts group: invite string, 3600 s', async () => {
      const wait = owner.waitForResponse(r => {
        try { return r.request().method() === 'POST' && new URL(r.url()).pathname === '/api/group'; } catch { return false; }
      });
      await owner.getByRole('button', { name: SEL.start }).first().click();
      const res = await wait;
      assert(res.ok());
      const body = await res.json();
      assert(isObj(body) && typeof body.invite === 'string' && body.invite.length >= 16);
      assert(body.expires_in_seconds === 3600);
      invite = body.invite; // memory only, never printed
      const g = await api(owner, 'GET', '/api/group');
      assert(g.status === 200 && isObj(g.json) && g.json.active === true);
      assert(qtyOf(asCart(g.json), DISH) === 1);
    });

    await step('guest opens share link and loads shared cart + menu', async () => {
      await guest.goto('about:blank');
      await guest.goto(`${base}/#group=${encodeURIComponent(invite)}`, { waitUntil: 'domcontentloaded' });
      await guest.getByRole('heading', { name: 'Twiggy Genie' }).waitFor();
      const r = await api(guest, 'GET', '/api/group/shared', { invite });
      assert(r.status === 200 && isObj(r.json) && isObj(r.json.cart) && isObj(r.json.menu));
      assert(qtyOf(r.json.cart, DISH) === 1);
      // The token must not stay in the address bar or in browser storage.
      assert(!(await guest.evaluate(() => location.hash)));
      assert(!(await guest.evaluate(t => JSON.stringify([{ ...localStorage }, { ...sessionStorage }]).includes(t), invite)));
      // Wrong / missing invite must not read the shared cart.
      const bad = await api(guest, 'GET', '/api/group/shared', { invite: 'x'.repeat(24) });
      assert(bad.status >= 400 && bad.status < 500);
      const none = await api(guest, 'GET', '/api/group/shared');
      assert(none.status >= 400 && none.status < 500);
    });

    await step('guest adds the same dish via the UI', async () => {
      const panel = groupPanel(guest);
      await panel.waitFor();
      const addBtn = panel.getByRole('listitem').filter({ hasText: DISH }).getByRole('button', { name: SEL.add })
        .or(panel.getByRole('button', { name: new RegExp(`add.*${DISH}|${DISH}.*add`, 'i') }))
        .first();
      const posted = guest.waitForResponse(r => {
        try { return r.request().method() === 'POST' && new URL(r.url()).pathname === '/api/group/shared/items'; } catch { return false; }
      });
      await addBtn.click();
      const res = await posted;
      assert(res.ok());
      const cart = await res.json();
      assert(isObj(cart) && qtyOf(cart, DISH) === 2);
    });

    await step('shared total is visible to owner after refresh', async () => {
      const g = await api(owner, 'GET', '/api/group');
      assert(g.status === 200 && g.json.active === true);
      const cart = asCart(g.json);
      assert(qtyOf(cart, DISH) === 2);
      sharedTotal = Number(cart.total);
      assert(sharedTotal > startTotal);
      // The host's open page picks up the change without a reload.
      await owner.locator('.g-lines [aria-label="Quantity 2"]').waitFor({ timeout: 15000 });
      await owner.reload({ waitUntil: 'domcontentloaded' });
      await owner.getByRole('heading', { name: 'Twiggy Genie' }).waitFor();
      await openCartIfCollapsed(owner);
      const aside = owner.getByRole('complementary', { name: 'Your cart' });
      await aside.locator('[aria-label="Quantity 2"]').waitFor();
      const total = aside.getByText(money(sharedTotal), { exact: true }).first();
      await total.waitFor();
      // The owner's own cart endpoint agrees with the shared view.
      const mine = await api(owner, 'GET', '/api/cart');
      assert(mine.status === 200 && Number(asCart(mine.json).total) === sharedTotal);
    });

    await step('guest cannot check out the shared cart', async () => {
      const panel = groupPanel(guest);
      assert((await panel.getByRole('button', { name: SEL.checkout }).count()) === 0);
      await shot(guest, 'group-guest-1366');
      await fits(guest, 390, 844, 'group-guest-390', 'Group order');
      await panel.getByRole('button', { name: 'Close', exact: true }).click();
      await panel.waitFor({ state: 'detached' });
      // Chat checkout from the guest must not preview or order the owner's cart.
      await say(guest, 'preview order');
      assert((await guest.locator('.g-confirm').count()) === 0);
      assert((await guest.locator('.g-order').count()) === 0);
      const own = await api(guest, 'GET', '/api/cart');
      assert(own.status === 200 && qtyOf(asCart(own.json), DISH) === 0);
      const g = await api(owner, 'GET', '/api/group');
      assert(g.json.active === true && qtyOf(asCart(g.json), DISH) === 2);
    });

    await step('host layout fits mobile and desktop', async () => {
      await fits(owner, 390, 844, 'group-host-390', 'Your cart');
      await owner.setViewportSize({ width: 390, height: 844 });
      await owner.getByText('A group link is active.', { exact: false }).waitFor();
      await owner.setViewportSize({ width: 1366, height: 768 });
      await shot(owner, 'group-host-1366');
    });

    await step('owner revokes: DELETE /api/group returns 204', async () => {
      const wait = owner.waitForResponse(r => {
        try { return r.request().method() === 'DELETE' && new URL(r.url()).pathname === '/api/group'; } catch { return false; }
      });
      await owner.getByRole('button', { name: SEL.revoke }).first().click();
      const res = await wait;
      assert(res.status() === 204);
      const g = await api(owner, 'GET', '/api/group');
      assert(g.status === 200 && g.json.active === false);
    });

    await step('revoked invite no longer reads or adds', async () => {
      const read = await api(guest, 'GET', '/api/group/shared', { invite });
      assert(read.status >= 400 && read.status < 500);
      const add = await api(guest, 'POST', '/api/group/shared/items', {
        invite, body: { dish_id: DISH, quantity: 1 },
      });
      assert(add.status >= 400 && add.status < 500);
      const mine = await api(owner, 'GET', '/api/cart');
      assert(qtyOf(asCart(mine.json), DISH) === 2 && Number(asCart(mine.json).total) === sharedTotal);
    });

    await step('voice drafts, browser fallback and mobile language menu', () => voiceDraft(owner, () => ownerGenieCalls));

    await step('"suggest for the weather" does not mutate cart or orders', async () => {
      const before = await api(owner, 'GET', '/api/cart');
      assert(before.status === 200);
      const snapshot = JSON.stringify(asCart(before.json));
      const toggle = owner.getByRole('button', { name: /Read replies aloud/ });
      assert((await toggle.getAttribute('aria-pressed')) === 'false');
      assert((await owner.evaluate(() => window.__spoken.length)) === 0);
      await toggle.click();
      await say(owner, 'suggest for the weather');
      await owner.locator('.g-msg.g-genie .g-text', { hasText: /°C|couldn.t check the weather/ }).last().waitFor();
      assert((await owner.locator('.g-msg.g-err').count()) === 0);
      await owner.waitForFunction(() => window.__spoken.length === 1);
      await toggle.click();
      await shot(owner, 'weather-1366');
      await fits(owner, 390, 844, 'weather-390');
      assert((await owner.locator('.g-confirm').count()) === 0);
      assert((await owner.locator('.g-order').count()) === 0);
      const after = await api(owner, 'GET', '/api/cart');
      assert(after.status === 200 && JSON.stringify(asCart(after.json)) === snapshot);
      const g = await api(owner, 'GET', '/api/group');
      assert(g.status === 200 && g.json.active === false);
    });

    await step('no page errors', async () => {
      assert(pageErrors === 0);
    });

    await step('logout both users', async () => {
      await owner.getByRole('button', { name: 'Log out' }).click();
      await owner.getByRole('heading', { name: /Create your account|Welcome back/ }).waitFor();
      await guest.getByRole('button', { name: 'Log out' }).click();
      await guest.getByRole('heading', { name: /Create your account|Welcome back/ }).waitFor();
    });

    await ownerCtx.close();
    await guestCtx.close();
  } finally {
    await browser.close();
  }
}

main().then(
  () => { console.log('PASS phase9 smoke'); },
  () => {
    // Report only the failing stage; error text may contain page, URL or invite details.
    console.error('FAIL at stage: ' + stage);
    process.exitCode = 1;
  },
);
