'use strict';
// Chat screen smoke test: demo account, saved chats, editing, stop, phone layout, themes.
// Usage: BASE_URL=https://host node scripts/chat_smoke.cjs
// Requires an already-installed Playwright (require('playwright')) and Chrome.
// Prints only stage names; never logs cookies, page content or raw errors.
// SHOT_DIR=folder saves screenshots. DEBUG=1 prints the error of a failing stage.

const { chromium } = require('playwright');

const LOOPBACK = new Set(['localhost', '127.0.0.1', '[::1]', '::1']);
const TIMEOUT = 45000;

function baseUrl() {
  const raw = process.env.BASE_URL;
  if (!raw) throw new Error('BASE_URL is required');
  const u = new URL(raw);
  if (u.username || u.password || u.search || u.hash || u.pathname !== '/') throw new Error('BASE_URL must be a server root');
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

function assert(cond, what = 'assertion failed') {
  if (!cond) throw new Error(what);
}

const box = page => page.getByLabel('Message Genie');
const users = page => page.locator('.g-msg.g-user');
const lastReply = page => page.locator('.g-msg.g-genie').last();
const send = page => page.locator('button.g-send');

async function idle(page) {
  await send(page).waitFor({ timeout: TIMEOUT });
}

async function say(page, text) {
  await box(page).fill(text);
  await send(page).click();
  await idle(page);
}

async function api(page, path, method = 'GET') {
  return page.evaluate(async ({ path, method }) => {
    const r = await fetch('/api/' + path, { method, headers: { 'X-Twiggy-Client': 'web' } });
    return { status: r.status, json: await r.json().catch(() => null) };
  }, { path, method });
}

async function edit(page, index, text) {
  await users(page).nth(index).hover();
  await users(page).nth(index).getByRole('button', { name: 'Edit message' }).click();
  const field = page.getByLabel('Edit your message');
  await field.fill(text);
  await field.press('Enter');
  await field.waitFor({ state: 'detached' });
  await idle(page);
}

async function rewind(page, index) {
  await users(page).nth(index).hover();
  await users(page).nth(index).getByRole('button', { name: 'Rewind to here' }).click();
}

/** Genie asks how spicy or sweet a new dish should be. Tap an answer. */
async function taste(page, answer = 'As on the menu') {
  await page.locator('.g-tastes').getByRole('button', { name: answer }).click();
  await idle(page);
}

async function shot(page, name) {
  if (process.env.SHOT_DIR) await page.screenshot({ path: `${process.env.SHOT_DIR}/chat-${name}.png` });
}

async function noOverflow(page) {
  assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), 'sideways scroll');
}

async function main() {
  const base = baseUrl();
  const browser = await chromium.launch({ channel: 'chrome', headless: true });
  try {
    const context = await browser.newContext({ viewport: { width: 1366, height: 768 }, colorScheme: 'light' });
    await context.grantPermissions(['clipboard-read', 'clipboard-write'], { origin: base });
    context.setDefaultTimeout(TIMEOUT);
    await context.addInitScript(() => {
      window.__csp = 0;
      document.addEventListener('securitypolicyviolation', () => { window.__csp++; });
      // Headless Chrome has no voices, so note what would be said.
      window.__said = [];
      window.speechSynthesis.speak = words => { window.__said.push(words.text); };
    });
    const page = await context.newPage();
    let pageErrors = 0;
    page.on('pageerror', () => { pageErrors++; });

    await step('one tap demo account', async () => {
      await page.goto(base + '/', { waitUntil: 'domcontentloaded' });
      await page.getByRole('button', { name: /Try the demo/ }).click();
      await page.getByRole('heading', { name: 'What are you hungry for?' }).waitFor();
      assert((await api(page, 'chats')).json.chats.length === 0, 'an empty chat was saved');
    });

    let names = [];
    // The cart must hold exactly one portion of one dish.
    const onlyOne = async name => {
      const cart = (await api(page, 'cart')).json;
      return cart.lines.length === 1 && cart.lines[0].name === name && cart.lines[0].quantity === 1;
    };
    await step('dish cards add the dish that was tapped', async () => {
      await say(page, 'show vegetarian food under 300');
      const cards = lastReply(page).locator('.g-dish');
      assert(await cards.count() === 3, 'three cards');
      assert(!/1\. /.test(await lastReply(page).locator('.g-text').innerText()), 'dishes are listed twice');
      names = await cards.locator('strong').allInnerTexts();
      const name = names[1];
      await shot(page, 'cards-light');
      await cards.nth(1).getByRole('button', { name: 'Add ' + name }).click();
      await idle(page);
      assert(await users(page).last().locator('.g-text').innerText() === 'Add ' + name, 'message shows the dish');
      assert(await page.locator('.g-lines li').count() === 0, 'added before the answer');
      await shot(page, 'taste');
      await page.reload({ waitUntil: 'domcontentloaded' });  // The question is saved, too.
      await taste(page, /^Less (sweet|spicy)$/);
      await page.locator('.g-lines li', { hasText: name }).filter({ hasText: /Less (sweet|spicy)/ }).waitFor();
      await shot(page, 'tasted');
      await lastReply(page).getByRole('button', { name: 'Make it two' }).click();
      await page.locator('.g-lines [aria-label="Quantity 2"]').waitFor();
      await idle(page);
    });

    await step('refresh keeps the chat', async () => {
      const before = await users(page).allInnerTexts();
      await page.reload({ waitUntil: 'domcontentloaded' });
      await users(page).nth(2).waitFor();
      assert(JSON.stringify(await users(page).allInnerTexts()) === JSON.stringify(before), 'same messages');
      await lastReply(page).getByRole('heading', { name: 'Order preview' }).waitFor();
      // The approval lived only in the old page, so Yes and No must be gone.
      assert(await page.locator('.g-confirm').count() === 0, 'old approval');
    });

    await step('edit an old message: cart goes back', async () => {
      await edit(page, 1, 'option 1');
      assert(await users(page).count() === 2, 'later messages are removed');
      assert((await api(page, 'cart')).json.lines.length === 0, 'the cart goes back');
      await taste(page);
      assert(await onlyOne(names[0]), 'cart');
      await page.locator('.g-lines li', { hasText: names[0] }).waitFor();
      assert(await page.locator('.g-lines li').count() === 1, 'cart panel');
    });

    await step('try again does not add twice', async () => {
      await lastReply(page).getByRole('button', { name: 'Try again' }).click();
      await idle(page);
      assert(await onlyOne(names[0]) && await users(page).count() === 3);
    });

    await step('rewind the last message: text and cart come back', async () => {
      await rewind(page, 2);
      await page.waitForFunction(() => document.querySelectorAll('.g-msg.g-user').length === 2);
      await idle(page);
      assert(await box(page).inputValue() === 'As on the menu', 'the text is back in the box');
      assert(await page.locator('.g-tastes').count() === 1, 'the question is open again');
      assert((await api(page, 'cart')).json.lines.length === 0, 'cart');
      assert((await api(page, 'chats/' + new URLSearchParams(new URL(page.url()).hash.slice(1)).get('c'))).json.turns.length === 2, 'saved');
      await send(page).click();
      await idle(page);
      assert(await onlyOne(names[0]) && await users(page).count() === 3, 'the answer still works');
    });

    await step('copy', async () => {
      await lastReply(page).getByRole('button', { name: 'Copy reply' }).click();
      await lastReply(page).getByRole('button', { name: 'Copied' }).waitFor();
      assert((await page.evaluate(() => navigator.clipboard.readText())).length > 5);
    });

    await step('read aloud reads one reply and stops', async () => {
      const reply = lastReply(page);
      await reply.getByRole('button', { name: 'Read aloud' }).click();
      const said = await page.evaluate(() => window.__said);
      assert(said.length === 1 && said[0].length > 5 && !said[0].includes('₹'), 'one reply, prices in words');
      await reply.getByRole('button', { name: 'Stop reading' }).click();
      await reply.getByRole('button', { name: 'Read aloud' }).waitFor();
      assert((await page.evaluate(() => window.__said)).length === 1);
    });

    await step('a placed order survives an edit', async () => {
      await page.locator('.g-confirm .g-yes').click();
      await idle(page);
      await page.locator('.g-order').waitFor();
      assert((await api(page, 'orders')).json.length === 1, 'one order');
      await edit(page, 1, 'option 3');
      assert(await page.getByRole('button', { name: 'Copied' }).count() === 0, 'state of the old reply');
      await page.locator('.g-order .g-kept', { hasText: 'Still placed' }).waitFor();
      await lastReply(page).getByText(/order stays placed/).waitFor();
      await taste(page);
      assert(await onlyOne(names[2]), 'cart');
      const orders = (await api(page, 'orders')).json;
      assert(orders.length === 1 && orders[0].status !== 'CANCELLED', 'order changed');
      await shot(page, 'order-kept');
    });

    await step('an edited yes orders nothing', async () => {
      await page.locator('.g-confirm .g-yes').waitFor();
      await edit(page, 1, 'yes');
      assert((await api(page, 'orders')).json.length === 1, 'a second order');
      assert(await page.locator('.g-confirm').count() === 0, 'old approval');
    });

    await step('Enter sends, Shift+Enter adds a line, the box grows', async () => {
      const count = await users(page).count();
      const height = async () => (await box(page).boundingBox()).height;
      const small = await height();
      await box(page).fill('show my');
      await box(page).press('Shift+Enter');
      await box(page).press('Shift+Enter');
      assert(await box(page).inputValue() === 'show my\n\n' && await height() > small && await users(page).count() === count);
      await box(page).fill('show my cart');
      await box(page).press('Enter');
      await idle(page);
      assert(await users(page).count() === count + 1 && await box(page).inputValue() === '');
    });

    await step('stop a running reply', async () => {
      // A free sentence goes to the model, so there is time to press Stop.
      for (const text of ['I feel like something cheesy and comforting', 'maybe something my grandmother would cook', 'surprise me with a rainy day snack']) {
        await box(page).fill(text);
        await send(page).click();
        await page.getByRole('button', { name: 'Stop reply' }).click({ timeout: 4000 }).catch(() => {});
        await idle(page);
        if (await lastReply(page).getByText('Stopped', { exact: true }).count()) return;
      }
      throw new Error('every reply was faster than Stop');
    });

    await step('scrolling up is respected, Latest goes down', async () => {
      const log = page.getByRole('log');
      await log.hover();
      await page.mouse.wheel(0, -3000);
      await page.getByRole('button', { name: 'Latest' }).waitFor();
      const top = await log.evaluate(el => el.scrollTop);
      await page.waitForTimeout(400);
      assert(Math.abs(await log.evaluate(el => el.scrollTop) - top) < 40, 'pulled down');
      await page.getByRole('button', { name: 'Latest' }).click();
      assert(await log.evaluate(el => el.scrollHeight - el.scrollTop - el.clientHeight) < 5);
    });

    await step('rewind further back asks first, a placed order stays', async () => {
      const count = await users(page).count();
      await rewind(page, 1);
      const sure = page.getByRole('group', { name: 'Rewind to here' });
      await shot(page, 'rewind');
      await sure.getByRole('button', { name: 'Cancel' }).click();
      assert(await users(page).count() === count, 'Cancel changes nothing');
      await rewind(page, 1);
      await sure.getByRole('button', { name: 'Rewind', exact: true }).click();
      await page.waitForFunction(() => document.querySelectorAll('.g-msg.g-user').length === 1);
      await idle(page);
      await page.locator('.g-notice', { hasText: 'order stays placed' }).waitFor();
      await page.locator('.g-order .g-kept', { hasText: 'Still placed' }).waitFor();
      const orders = (await api(page, 'orders')).json;
      assert(orders.length === 1 && orders[0].status !== 'CANCELLED', 'order changed');
      assert(await page.locator('.g-confirm').count() === 0, 'old approval');
      await shot(page, 'rewound');
      await say(page, 'show my cart');
    });

    const list = page.getByRole('navigation', { name: 'Your chats' });
    await step('chat list: new, search, rename, open, back, delete', async () => {
      await list.getByRole('button', { name: 'New chat' }).click();
      await page.getByRole('heading', { name: 'What are you hungry for?' }).waitFor();
      await say(page, 'track order');
      const second = list.getByRole('button', { name: 'track order', exact: true });
      await second.waitFor();
      assert(await list.getByRole('listitem').count() === 2);
      await list.getByRole('listitem').first().hover();
      await list.getByRole('button', { name: 'Rename track order' }).click();
      await list.getByLabel('Chat name').fill('Friday dinner');
      await list.getByLabel('Chat name').press('Enter');
      await list.getByRole('button', { name: 'Friday dinner', exact: true }).waitFor();
      await list.getByLabel('Search chats').fill('vegetarian');
      await list.getByRole('button', { name: 'Friday dinner', exact: true }).waitFor({ state: 'detached' });
      await list.getByRole('button', { name: 'show vegetarian food under 300', exact: true }).click();
      await users(page).nth(1).waitFor();
      await page.goBack();
      await page.waitForFunction(() => document.querySelectorAll('.g-msg.g-user').length === 1);
      await list.getByLabel('Search chats').fill('');
      await list.getByRole('listitem').filter({ hasText: 'Friday dinner' }).hover();
      await list.getByRole('button', { name: 'Delete Friday dinner' }).click();
      await list.getByText('Your orders are not affected', { exact: false }).waitFor();
      await list.getByRole('button', { name: 'Delete', exact: true }).click();
      await page.getByRole('heading', { name: 'What are you hungry for?' }).waitFor();
      assert((await api(page, 'orders')).json.length === 1, 'order deleted with the chat');
      assert((await api(page, 'chats')).json.chats.length === 1);
    });

    await step('dark theme stays after a refresh', async () => {
      const background = () => page.locator('.genie').evaluate(el => getComputedStyle(el).backgroundColor);
      const light = await background();
      const button = list.getByRole('button', { name: /^Theme:/i });
      while (!/dark/.test(await button.innerText())) await button.click();
      const dark = await background();
      assert(dark !== light, 'colours did not change');
      await page.reload({ waitUntil: 'domcontentloaded' });
      await page.locator('.genie').waitFor();
      assert(await background() === dark, 'theme was lost');
      await list.getByRole('button', { name: 'show vegetarian food under 300', exact: true }).click();
      await page.locator('.g-dish').first().waitFor();
      await shot(page, 'cards-dark');
    });

    await step('phone: no sideways scroll, big buttons', async () => {
      await page.setViewportSize({ width: 360, height: 740 });
      await page.waitForTimeout(300);
      await noOverflow(page);
      const small = await page.evaluate(() => [...document.querySelectorAll('.genie button, .genie textarea')]
        .filter(el => el.checkVisibility({ visibilityProperty: true }))
        .filter(el => { const r = el.getBoundingClientRect(); return r.height < 43.5 || r.width < 43.5; }).map(el => el.className || el.textContent));
      assert(small.length === 0, 'small buttons: ' + small.join());
      await shot(page, 'phone-dark');
    });

    await step('phone: cart sheet and chat list work with the keyboard', async () => {
      const cart = page.getByRole('button', { name: /^Cart/ });
      // The page itself must stay still. Only the messages scroll.
      await page.evaluate(() => {
        window.__moved = 0;
        document.querySelector('.genie').addEventListener('scroll', e => { window.__moved = Math.max(window.__moved, e.target.scrollTop); });
      });
      await cart.focus();
      await page.keyboard.press('Enter');
      const sheet = page.getByRole('dialog', { name: 'Your cart' });
      await sheet.waitFor();
      await page.waitForTimeout(300);
      const size = await sheet.boundingBox();
      assert(Math.abs(size.y + size.height - 740) < 2 && size.width === 360, 'sheet is at the bottom');
      assert(await page.evaluate(() => document.activeElement?.getAttribute('aria-label')) === 'Close cart', 'focus moves in');
      const ring = await page.evaluate(() => getComputedStyle(document.activeElement).outlineStyle);
      assert(ring === 'solid', 'focus is visible');
      await noOverflow(page);
      await shot(page, 'phone-cart');
      await page.keyboard.press('Escape');
      await sheet.waitFor({ state: 'hidden' });
      assert(await cart.evaluate(el => document.activeElement === el), 'focus comes back');
      await page.keyboard.press('Enter');
      await sheet.waitFor();
      await page.keyboard.press('Escape');
      await box(page).focus();  // Typing at once, while the sheet is still closing.
      await page.waitForTimeout(400);
      assert(await page.evaluate(() => window.__moved) === 0, 'the page moved');
      const menu = page.getByRole('button', { name: 'Your chats' });
      await menu.focus();
      await page.keyboard.press('Enter');
      await list.getByLabel('Search chats').waitFor();
      await page.waitForTimeout(300);
      assert(await list.evaluate(el => el.contains(document.activeElement)), 'focus moves in');
      await noOverflow(page);
      await shot(page, 'phone-list');
      await page.keyboard.press('Escape');
      await list.waitFor({ state: 'hidden' });
      assert(await menu.evaluate(el => document.activeElement === el), 'focus comes back');
    });

    await step('no page errors or CSP violations', async () => {
      assert(pageErrors === 0 && await page.evaluate(() => window.__csp) === 0);
    });

    await step('log out closes the chat', async () => {
      await page.getByRole('button', { name: 'Log out' }).click();
      await page.getByRole('button', { name: /Try the demo/ }).waitFor();
      assert(!(await page.evaluate(() => location.hash)), 'chat id stays in the address');
      assert((await api(page, 'chats')).status === 401);
      await noOverflow(page);
      await shot(page, 'phone-signin');
    });
  } finally {
    await browser.close();
  }
}

main().then(
  () => { console.log('PASS chat smoke'); },
  error => {
    console.error('FAIL at stage: ' + stage);
    if (process.env.DEBUG) console.error(error);
    process.exitCode = 1;
  },
);
