'use strict';
// Phone check: small screens, a phone on its side, the on-screen keyboard, fingers and the Back button.
// Usage: BASE_URL=http://127.0.0.1:8000 node scripts/phone_smoke.cjs
// Needs Playwright and Chrome, like the other browser checks. Chrome has no real on-screen keyboard here,
// so the check makes the page smaller (Android) or covers a part of it (iPhone). ONLY="words" runs some steps.

const { chromium } = require('playwright');

const TIMEOUT = 15000;
const base = new URL(process.env.BASE_URL || '').origin;
const failed = [];

function assert(cond, what = 'assertion failed') {
  if (!cond) throw new Error(what);
}

const box = page => page.getByLabel('Message Genie');
const idle = page => page.locator('button.g-send').waitFor();
const cart = page => page.locator('.g-cart');
const height = (page, selector) => page.locator(selector).evaluate(el => Math.round(el.getBoundingClientRect().height));
async function say(page, text) {
  await box(page).fill(text);
  await box(page).press('Enter');
  await page.locator('.g-user .g-text', { hasText: text }).last().waitFor();
  await idle(page);
}
async function size(page, width, height) {
  await page.setViewportSize({ width, height });
  await page.waitForFunction(([w, h]) => innerWidth === w && innerHeight === h, [width, height]);
}
async function shot(page, name) {
  if (process.env.SHOT_DIR) await page.screenshot({ path: `${process.env.SHOT_DIR}/${name}.png` });
}
/** A finger that goes down the screen, in steps like a real one. */
async function drag(page, x, from, to) {
  const touch = await page.context().newCDPSession(page);
  const at = y => [{ x, y }];
  await touch.send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: at(from) });
  for (let i = 1; i <= 6; i++) await touch.send('Input.dispatchTouchEvent', { type: 'touchMove', touchPoints: at(from + (to - from) * i / 6) });
  await touch.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] });
  await touch.detach();
}

async function main() {
  const browser = await chromium.launch({ channel: 'chrome' });
  try {
    const context = await browser.newContext({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true, deviceScaleFactor: 2 });
    context.setDefaultTimeout(TIMEOUT);
    const page = await context.newPage();
    let pageErrors = 0;
    page.on('pageerror', () => { pageErrors++; });
    await page.addInitScript(() => {
      window.__csp = 0;
      document.addEventListener('securitypolicyviolation', () => { window.__csp++; });
      // The Back button of an Android phone asks the newest of these to close.
      const Real = window.CloseWatcher, open = new Set();
      window.CloseWatcher = class extends Real {
        constructor(...args) { super(...args); open.add(this); this.addEventListener('close', () => open.delete(this)); }
        destroy() { open.delete(this); super.destroy(); }
      };
      window.__back = () => { const newest = [...open].at(-1); newest?.close(); return Boolean(newest); };
    });
    /** One weak spot must not hide the next, so a failed step is noted and the rest still runs. */
    const step = async (name, fn) => {
      if (process.env.ONLY && !name.includes(process.env.ONLY)) return;
      try {
        await fn();
        console.log('ok   ' + name);
      } catch (error) {
        failed.push(name);
        console.log('FAIL ' + name + (process.env.DEBUG ? ': ' + String(error).replace(/\s+/g, ' ').slice(0, 300) : ''));
      }
    };

    await step('the picture is there before the app has loaded', async () => {
      const bare = await browser.newContext({ javaScriptEnabled: false, viewport: { width: 390, height: 844 } });
      try {
        const first = await bare.newPage();
        await first.goto(base + '/');
        const image = await first.locator('.splash img').boundingBox({ timeout: 2000 });
        assert(image && image.width > 60 && Math.abs(image.x + image.width / 2 - 195) < 3, 'no picture in the middle');
      } finally { await bare.close(); }
    });

    await step('sign-in on a phone on its side has no words over the picture', async () => {
      await page.goto(base + '/');
      await page.getByRole('heading', { name: 'Welcome back' }).waitFor();
      for (const [w, h] of [[844, 390], [932, 430], [740, 360], [1024, 520]]) {
        await size(page, w, h);
        await shot(page, `phone-signin-${w}`);
        const bad = await page.evaluate(() => {
          const boxes = [...document.querySelectorAll('.door > aside > *')].filter(el => el.checkVisibility()).map(el => el.getBoundingClientRect());
          const panel = document.querySelector('.door > aside').getBoundingClientRect();
          return boxes.some((a, i) => a.top < panel.top - 1 || a.bottom > panel.bottom + 1
            || boxes.some((b, j) => j > i && a.left < b.right - 1 && b.left < a.right - 1 && a.top < b.bottom - 1 && b.top < a.bottom - 1));
        });
        assert(!bad, `the welcome panel is not in order at ${w}x${h}`);
      }
      await size(page, 390, 844);
    });

    await page.goto(base + '/');
    await page.getByRole('button', { name: /Try the demo/ }).click();
    await page.getByRole('heading', { name: 'What are you hungry for?' }).waitFor();

    await step('no field is so small that an iPhone zooms into it', async () => {
      const small = () => page.evaluate(() => [...document.querySelectorAll('input:not([type=checkbox], [type=radio]), select, textarea')]
        .filter(el => parseFloat(getComputedStyle(el).fontSize) < 16).map(el => el.getAttribute('aria-label') || el.name || el.placeholder));
      const seen = await small();
      await page.getByRole('button', { name: /Voice language/ }).click();
      await page.locator('.vi-menu input').waitFor();
      seen.push(...await small());
      await page.locator('.vi-menu input').press('Escape');
      await page.getByRole('button', { name: 'Hands-free' }).click();
      await page.getByRole('dialog', { name: 'Hands-free ordering' }).waitFor();
      seen.push(...await small());
      await page.getByRole('button', { name: 'Not now' }).click();
      assert(seen.length === 0, 'too small: ' + [...new Set(seen)].join(', '));
    });

    await step('two quick taps on a button do not zoom the page', async () => {
      const slow = await page.evaluate(() => [...document.querySelectorAll('button')].filter(el => getComputedStyle(el).touchAction !== 'manipulation').length);
      assert(slow === 0, slow + ' buttons');
    });

    await step('the hands-free dialog fits the smallest phone', async () => {
      await size(page, 320, 568);
      try {
        await page.getByRole('button', { name: 'Hands-free' }).click();
        const dialog = page.getByRole('dialog', { name: 'Hands-free ordering' });
        await dialog.waitFor();
        await page.waitForTimeout(250);
        await shot(page, 'phone-handsfree-320');
        const out = await dialog.evaluate(el => { const right = el.getBoundingClientRect().right; return [...el.querySelectorAll('*')].filter(x => x.getBoundingClientRect().right > right + 1).length; });
        assert(out === 0, out + ' things stick out');
      } finally {
        await page.getByRole('button', { name: 'Not now' }).click();
        await size(page, 390, 844);
      }
    });

    await step('a dish keeps its name, food mark and price in one line', async () => {
      await size(page, 360, 740);
      await say(page, 'show vegetarian food under 300');
      const cards = await page.locator('.g-dish').evaluateAll(all => all.map(card => {
        const at = s => { const r = card.querySelector(s).getBoundingClientRect(); return r.top + r.height / 2; };
        const name = card.querySelector('.g-name strong').getBoundingClientRect();
        return { short: name.width < 140, name: at('.g-name strong'), mark: at('.g-diet'), price: at('.g-price'), tall: card.getBoundingClientRect().height, add: card.querySelector('button').getBoundingClientRect().height };
      }));
      await shot(page, 'phone-dishes-360');
      assert(cards.length > 1 && cards.filter(c => c.short).length > 1, 'no short names to look at');
      for (const c of cards.filter(c => c.short)) {
        assert(Math.abs(c.name - c.mark) < 8 && Math.abs(c.name - c.price) < 8, 'the first line is broken');
        assert(c.tall <= 106, `a card is ${Math.round(c.tall)} high`);
      }
      assert(cards.every(c => c.add >= 44), 'the button is too small for a finger');
    });

    await step('sending with the on-screen keyboard puts the keyboard away', async () => {
      await size(page, 390, 844);
      await box(page).tap();
      await box(page).fill('show my cart');
      await box(page).press('Enter');
      await idle(page);
      assert(await page.evaluate(() => !document.activeElement.matches('textarea')), 'the box still has the keyboard open');
    });

    await step('the diet and the budget are never cut off', async () => {
      const cut = [];
      for (const [w, h] of [[390, 844], [360, 429], [320, 568]]) {
        await size(page, w, h);
        await shot(page, `phone-top-${w}`);
        const out = await page.locator('.g-brand p').evaluate(el => {
          const text = document.createRange(), node = [...el.querySelectorAll('*'), el].flatMap(x => [...x.childNodes]).filter(x => x.nodeType === 3 && x.data.includes('₹')).at(-1);
          text.selectNodeContents(node);
          return text.getBoundingClientRect().right - el.getBoundingClientRect().right;
        });
        if (out > 1) cut.push(`${Math.round(out)}px at ${w}`);
      }
      await size(page, 390, 844);
      assert(!cut.length, 'cut off: ' + cut.join(', '));
    });

    await step('on its side, a phone shows the chat and all of the box above the keyboard', async () => {
      const seen = [];
      for (const [w, h, chat] of [[844, 390, 240], [844, 175, 96], [740, 162, 84]]) {
        await size(page, w, h);
        await box(page).focus();
        await page.waitForTimeout(150);
        await shot(page, `phone-side-${w}x${h}`);
        const room = await height(page, '.g-scroll');
        if (room < chat) seen.push(`${w}x${h}: ${room}px of chat`);
        for (const part of ['.g-form textarea', '.vi-lang', '.vi-mic', '.hf > button', '.g-send']) {
          const r = await page.locator(part).first().boundingBox();
          if (!r || r.y < 0 || r.y + r.height > h || r.x + r.width > w || r.height < 43.5) seen.push(`${w}x${h}: ${part}`);
        }
        await box(page).blur();
        assert(await page.locator('.g-top').isVisible(), 'the top bar did not come back');
      }
      await size(page, 390, 844);
      assert(seen.length === 0, seen.join(', '));
    });

    await step('a tapped button does not stay grey', async () => {
      await page.getByRole('button', { name: /^Cart/ }).tap();
      await page.getByRole('button', { name: 'Close cart' }).tap();
      await page.waitForTimeout(300);
      await page.getByRole('button', { name: 'Copy reply' }).last().tap();
      await page.waitForTimeout(300);
      const colour = await page.locator('.g-tools .g-icon').last().evaluate(() => getComputedStyle(document.querySelector('.g-tools .g-icon:hover') ?? document.body.appendChild(document.createElement('i'))).backgroundColor);
      assert(colour === 'rgba(0, 0, 0, 0)', 'it is ' + colour);
    });

    await step('a finger can pull the cart down', async () => {
      const top = async () => (await cart(page).boundingBox()).y;
      const isOpen = () => cart(page).evaluate(el => el.classList.contains('g-open'));
      await page.getByRole('button', { name: /^Cart/ }).tap();
      await page.waitForTimeout(300);
      const start = await top();
      await drag(page, 195, start + 12, start + 40);
      await page.waitForTimeout(300);
      assert(await isOpen() && Math.abs(await top() - start) < 2, 'a small pull must not close it');
      await drag(page, 195, start + 12, start + 220);
      await page.waitForTimeout(300);
      assert(!await isOpen() && !await cart(page).isVisible(), 'the cart is still open');
      await page.getByRole('button', { name: /^Cart/ }).tap();
      await page.waitForTimeout(300);
      assert(await isOpen() && Math.abs(await top() - start) < 2, 'it did not open in its place again');
      await page.getByRole('button', { name: 'Close cart' }).tap();
      await page.waitForTimeout(250);
    });

    await step('the Back button closes what is open and stays in the app', async () => {
      await page.getByRole('button', { name: /^Cart/ }).tap();
      await page.locator('.g-cart.g-open').waitFor();
      assert(await page.evaluate(() => window.__back()), 'nothing listens for the cart');
      await page.locator('.g-cart:not(.g-open)').waitFor();
      await page.getByRole('button', { name: 'Your chats' }).tap();
      await page.locator('.g-side.g-open').waitFor();
      assert(await page.evaluate(() => window.__back()), 'nothing listens for the chats');
      await page.locator('.g-side:not(.g-open)').waitFor({ state: 'attached' });
      await page.getByRole('button', { name: /Voice language/ }).tap();
      await page.locator('.vi-menu').waitFor();
      assert(await page.evaluate(() => window.__back()), 'nothing listens for the languages');
      await page.locator('.vi-menu').waitFor({ state: 'detached' });
      await page.getByRole('button', { name: 'Profile', exact: true }).tap();
      await page.getByRole('heading', { name: 'Your food profile' }).waitFor();
      assert(await page.evaluate(() => window.__back()), 'nothing listens for the profile');
      await box(page).waitFor();
      assert(!await page.evaluate(() => window.__back()), 'something still listens with nothing open');
    });

    await step('on an iPhone the box stays above the keyboard', async () => {
      // An iPhone does not make the page smaller. Only visualViewport says how much of it can be seen.
      const covered = px => page.evaluate(n => {
        const view = window.visualViewport;
        if (n) Object.defineProperty(view, 'height', { configurable: true, value: innerHeight - n }); else delete view.height;
        view.dispatchEvent(new Event('resize'));
      }, px);
      await covered(336);
      const r = await page.locator('.g-dock').boundingBox();
      await shot(page, 'phone-iphone-keyboard');
      await covered(0);
      const back = await page.locator('.g-dock').boundingBox();
      assert(r.y + r.height <= 844 - 336, 'the box is under the keyboard');
      assert(back.y > 600, 'the page stayed small');
    });

    await step('nothing is wider than the screen', async () => {
      for (const w of [320, 360, 430]) {
        await size(page, w, 740);
        assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), 'at ' + w);
      }
      await size(page, 390, 844);
    });

    await step('no page errors or CSP violations', async () => {
      assert(pageErrors === 0 && await page.evaluate(() => window.__csp) === 0);
    });
    console.log(failed.length ? `FAIL ${failed.length} steps` : 'PASS phone smoke');
    process.exitCode = failed.length ? 1 : 0;
  } finally {
    await browser.close();
  }
}

main().catch(error => {
  console.log('FAIL before the end');
  if (process.env.DEBUG) console.log(String(error).slice(0, 700));
  process.exitCode = 1;
});
