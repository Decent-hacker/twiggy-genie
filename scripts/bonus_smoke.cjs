'use strict';
// Bonus browser smoke test for a Twiggy Genie deployment.
// Usage: BASE_URL=https://host node scripts/bonus_smoke.cjs
// Requires an already-installed Playwright (require('playwright')) and Chrome.
// Flow: synthetic signup (Bengaluru, veg, 1500) -> first .g-empty button (suggest)
// -> options + empty cart -> "D0001 add karo" -> "do kar do" -> quantity 2 ->
// preview Rs686 -> decline -> no order -> overflow at 390/1366 -> CSP -> logout.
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

// On narrow screens the cart is an off-canvas drawer; make it visible if a toggle shows.
async function openCartIfCollapsed(page) {
  const toggle = page.getByRole('button', { name: /^Cart/ });
  if (await toggle.isVisible() && (await toggle.getAttribute('aria-expanded')) === 'false') {
    await toggle.click();
  }
}

async function cartIsEmpty(page) {
  await openCartIfCollapsed(page);
  await page.locator('aside[aria-label="Your cart"] .g-muted').waitFor();
  if (await page.locator('.g-lines li').count()) throw new Error('cart not empty');
}

async function main() {
  const base = baseUrl();
  const email = `bonus-${crypto.randomBytes(8).toString('hex')}@example.com`;
  const password = crypto.randomBytes(12).toString('base64url');

  const browser = await chromium.launch({ channel: 'chrome', headless: true });
  try {
    const context = await browser.newContext({ viewport: { width: 1366, height: 768 } });
    context.setDefaultTimeout(TIMEOUT);

    // Count CSP violations from the page itself (DOM event) without keeping any details.
    await context.addInitScript(() => {
      window.__cspViolations = 0;
      document.addEventListener('securitypolicyviolation', () => { window.__cspViolations++; });
    });

    const page = await context.newPage();
    // Browser console CSP reports; keep a count only, never the message text.
    let cspConsole = 0;
    let pageErrors = 0;
    page.on('console', msg => {
      if (msg.type() === 'error' && /content security policy|refused to (load|execute|apply|connect)/i.test(msg.text())) {
        cspConsole++;
      }
    });
    page.on('pageerror', () => { pageErrors++; });

    await step('load signup page', async () => {
      await page.goto(base + '/', { waitUntil: 'domcontentloaded' });
      await page.getByRole('button', { name: /Create an account/i }).click();
      await page.getByRole('heading', { name: 'Create your account' }).waitFor();
    });

    await step('sign up (Bengaluru, veg, 1500)', async () => {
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

    await step('empty state has a suggest button', async () => {
      await page.getByRole('button', { name: /Suggest for now/i }).waitFor();
      await checkViewports(page);
      await page.setViewportSize({ width: 1366, height: 768 });
    });

    await step('click first empty-state button (suggest)', async () => {
      await page.locator('.g-empty button').first().click();
      await idle(page);
      await page.locator('.g-empty').waitFor({ state: 'detached' });
    });

    await step('suggest shows options', async () => {
      const reply = page.locator('.g-msg.g-genie').last();
      if (await page.locator('.g-msg.g-err').count()) throw new Error('error reply');
      await reply.locator('.g-dish', { hasText: /₹\d+ · \d+ min/ }).first().waitFor();
      await reply.locator('.g-tool', { hasText: 'search restaurants' }).waitFor();
    });

    await step('cart still empty after suggest', () => cartIsEmpty(page));

    await step('Hinglish prompt respects spice and price', async () => {
      await page.getByRole('button', { name: 'New chat' }).click();
      await page.getByRole('button', { name: /Hinglish/i }).click();
      await idle(page);
      const dishes = await page.locator('.g-msg.g-genie').last().locator('.g-dish').allInnerTexts();
      if (!dishes.length || dishes.some(d => !(Number(/₹(\d+)/.exec(d)?.[1]) <= 300) || d.split('●').length < 5)) {
        throw new Error('prompt constraints');
      }
      await cartIsEmpty(page);
      await say(page, 'reset preferences');
    });

    await step('D0001 add karo asks how spicy, kam teekha adds it', async () => {
      await say(page, 'D0001 add karo');
      await page.getByText('kitna teekha chahiye').waitFor();
      await say(page, 'kam teekha');
      await openCartIfCollapsed(page);
      await page.locator('.g-lines li', { hasText: 'D0001' }).waitFor();
    });

    await step('do kar do gives quantity 2', async () => {
      await say(page, 'do kar do');
      await openCartIfCollapsed(page);
      await page.locator('.g-lines li [aria-label="Quantity 2"]').waitFor();
    });

    await step('preview shows 686', async () => {
      await say(page, 'preview order');
      const card = page.locator('.g-card', { has: page.getByRole('heading', { name: 'Order preview' }) }).last();
      await card.locator('.g-card-total strong', { hasText: /^₹686$/ }).waitFor();
      await page.locator('.g-confirm .g-yes').waitFor();
    });

    await step('decline preview, no order', async () => {
      await page.locator('.g-confirm .g-no').click();
      await idle(page);
      await page.locator('.g-confirm').waitFor({ state: 'detached' });
      if (await page.locator('.g-order').count()) throw new Error('order placed after decline');
      if (await page.locator('.g-msg.g-err').count()) throw new Error('error reply');
    });

    await step('responsive chat page (390 and 1366, no overflow)', () => checkViewports(page));
    await page.setViewportSize({ width: 1366, height: 768 });

    await step('no CSP violations or page errors', async () => {
      const dom = await page.evaluate(() => window.__cspViolations || 0);
      if (dom > 0 || cspConsole > 0) throw new Error('csp violation');
      if (pageErrors > 0) throw new Error('page error');
    });

    await step('logout', async () => {
      await page.getByRole('button', { name: 'Log out' }).click();
      await page.getByRole('heading', { name: /Create your account|Welcome back/ }).waitFor();
      const status = await page.evaluate(async () => {
        const r = await fetch('/api/cart', { credentials: 'same-origin', headers: { 'X-Twiggy-Client': 'web' } });
        return r.status;
      });
      if (status !== 401) throw new Error('session still active');
    });

    await step('no CSP violations after logout', async () => {
      const dom = await page.evaluate(() => window.__cspViolations || 0);
      if (dom > 0 || cspConsole > 0) throw new Error('csp violation');
    });

    await context.close();
  } finally {
    await browser.close();
  }
}

main().then(
  () => { console.log('PASS bonus smoke'); },
  () => {
    // Report only the failing stage; error text may contain page or URL details.
    console.error('FAIL at stage: ' + stage);
    process.exitCode = 1;
  },
);
