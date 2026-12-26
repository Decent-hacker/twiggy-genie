'use strict';
// Browser UI smoke test for a Twiggy Genie deployment.
// Usage: BASE_URL=https://host node scripts/browser_smoke.cjs
// Requires an already-installed Playwright (require('playwright')) and Chrome.
// Prints only stage names; never logs credentials, URLs with secrets, or page content.

const crypto = require('node:crypto');
const { chromium } = require('playwright');

const LOOPBACK = new Set(['localhost', '127.0.0.1', '[::1]', '::1']);
const TIMEOUT = 45000;
const VIEWPORTS = [
  { name: '390', width: 390, height: 844 },
  { name: '1366', width: 1366, height: 768 },
];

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

async function noOverflow(page) {
  const over = await page.evaluate(() => {
    const el = document.documentElement;
    return Math.max(el.scrollWidth, document.body.scrollWidth) - window.innerWidth;
  });
  if (over > 1) throw new Error('horizontal overflow');
}

async function checkViewports(page) {
  for (const vp of VIEWPORTS) {
    await page.setViewportSize({ width: vp.width, height: vp.height });
    await page.waitForTimeout(250);
    await noOverflow(page);
  }
}

// Wait until Genie is idle (send button no longer shows the busy marker).
async function idle(page) {
  await page.waitForFunction(() => {
    const b = document.querySelector('button.g-send');
    return b && b.textContent !== '…';
  }, null, { timeout: TIMEOUT });
}

async function say(page, text) {
  const box = page.getByLabel('Message Genie');
  await box.fill(text);
  await page.locator('button.g-send').click();
  await idle(page);
}

/** Genie asks how spicy or sweet a new dish should be. Tap an answer. */
async function taste(page, answer = 'As on the menu') {
  await page.locator('.g-tastes').getByRole('button', { name: answer }).click();
  await idle(page);
}

async function main() {
  const base = baseUrl();
  const email = `smoke-${crypto.randomBytes(8).toString('hex')}@example.com`;
  const password = crypto.randomBytes(12).toString('base64url');

  const browser = await chromium.launch({ channel: 'chrome', headless: true });
  try {
    const context = await browser.newContext({ viewport: { width: 1366, height: 768 } });
    context.setDefaultTimeout(TIMEOUT);
    const page = await context.newPage();

    await step('load signup page', async () => {
      await page.goto(base + '/', { waitUntil: 'domcontentloaded' });
      await page.getByRole('button', { name: /Create an account/i }).click();
      await page.getByRole('heading', { name: 'Create your account' }).waitFor();
    });

    await step('responsive signup page', () => checkViewports(page));
    await page.setViewportSize({ width: 1366, height: 768 });

    await step('sign up', async () => {
      await page.getByLabel('Email').fill(email);
      await page.getByLabel('Password').fill(password);
      await page.locator('select[name="city"]').selectOption('Bengaluru');
      await page.locator('input[name="budget"]').fill('1500');
      await page.locator('input[name="address"]').fill('12 Test Street, Indiranagar');
      await page.locator('select[name="diet"]').selectOption('veg');
      await page.getByRole('button', { name: 'Create account' }).click();
      await page.getByRole('heading', { name: 'Twiggy Genie' }).waitFor();
      await page.getByText(/Bengaluru/).first().waitFor();
    });

    await step('check session cookie', async () => {
      const session = (await context.cookies(base + '/api/cart')).find(c => c.name === 'twiggy_session');
      if (!session?.httpOnly || session.path !== '/api' || session.sameSite !== 'Strict' ||
          (base.startsWith('https:') && !session.secure)) throw new Error('cookie policy');
    });

    await step('add D0001', async () => {
      await say(page, 'add D0001');
      if (await page.locator('.g-lines li').count()) throw new Error('added before the answer');
      await taste(page, 'Less spicy');
      await page.locator('.g-lines li', { hasText: 'D0001' }).filter({ hasText: 'Less spicy' }).waitFor();
    });

    await step('make it two', async () => {
      await say(page, 'make it two');
      await page.locator('.g-lines li [aria-label="Quantity 2"]').waitFor();
    });

    await step('preview shows 686', async () => {
      await say(page, 'preview order');
      const card = page.locator('.g-card', { has: page.getByRole('heading', { name: 'Order preview' }) }).last();
      await card.locator('.g-card-total strong', { hasText: /^₹686$/ }).waitFor();
      await page.locator('.g-confirm .g-yes').waitFor();
    });

    await step('decline preview', async () => {
      await page.locator('.g-confirm .g-no').click();
      await idle(page);
      await page.locator('.g-confirm').waitFor({ state: 'detached' });
      if (await page.locator('.g-order').count()) throw new Error('order placed after decline');
    });

    await step('new preview and confirm', async () => {
      await say(page, 'preview order');
      await page.locator('.g-confirm .g-yes').waitFor();
      await page.locator('.g-confirm .g-yes').click();
      await idle(page);
    });

    await step('the order keeps the spice level', async () => {
      await page.locator('.g-order li', { hasText: 'Less spicy' }).first().waitFor();
    });

    await step('status placed', async () => {
      await page.locator('.g-order .g-status', { hasText: /^Placed$/i }).first().waitFor();
    });

    await step('live update to accepted', async () => {
      await page.locator('.g-order .g-status', { hasText: /^Accepted$/i }).first().waitFor();
    });

    await step('cancel via chat', async () => {
      await say(page, 'cancel my order');
      await page.locator('.g-order .g-status', { hasText: /^Cancelled$/i }).last().waitFor();
    });

    await step('responsive chat page', () => checkViewports(page));
    await page.setViewportSize({ width: 1366, height: 768 });

    await step('logout', async () => {
      await page.getByRole('button', { name: 'Log out' }).click();
      await page.getByRole('heading', { name: /Create your account|Welcome back/ }).waitFor();
      const me = await page.evaluate(async () => {
        const r = await fetch('/api/cart', { credentials: 'same-origin', headers: { 'X-Twiggy-Client': 'web' } });
        return r.status;
      });
      if (me !== 401) throw new Error('session still active');
    });

    await context.close();
  } finally {
    await browser.close();
  }
}

main().then(
  () => { console.log('PASS browser smoke'); },
  () => {
    // Report only the failing stage; error text may contain page or URL details.
    console.error('FAIL at stage: ' + stage);
    process.exitCode = 1;
  },
);
