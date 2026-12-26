'use strict';
// Checks the taste questions in the profile, from signup to a placed order.
// Usage: BASE_URL=https://host node scripts/taste_smoke.cjs
// SHOT_DIR=folder saves screenshots. DEBUG=1 prints the error of a failing stage.
// Requires an already-installed Playwright (require('playwright')) and Chrome.
// Prints only stage names; never logs credentials, URLs with secrets, or page content.

const crypto = require('node:crypto');
const path = require('node:path');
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

async function shot(page, name, options = {}) {
  if (process.env.SHOT_DIR) await page.screenshot({ path: path.join(process.env.SHOT_DIR, name + '.png'), ...options });
}

const choice = (page, question, answer) =>
  page.getByRole('group', { name: question }).getByLabel(answer, { exact: true });

async function saveProfile(page) {
  await page.getByRole('button', { name: 'Save preferences' }).click();
  await page.getByRole('heading', { name: 'Twiggy Genie' }).waitFor();
}

async function main() {
  const base = baseUrl();
  const email = `taste-${crypto.randomBytes(8).toString('hex')}@example.com`;
  const password = crypto.randomBytes(12).toString('base64url');
  const browser = await chromium.launch({ channel: 'chrome', headless: true });
  try {
    const context = await browser.newContext({ viewport: { width: 1366, height: 768 } });
    context.setDefaultTimeout(TIMEOUT);
    const page = await context.newPage();
    const line = page.locator('.g-lines li', { hasText: 'D0001' });

    await step('signup asks about taste, and every answer is optional', async () => {
      await page.goto(base + '/', { waitUntil: 'domcontentloaded' });
      await page.getByRole('button', { name: /Create an account/i }).click();
      await page.getByRole('heading', { name: 'Your taste' }).waitFor();
      for (const question of ['How spicy do you like your food?', 'How sweet do you like desserts?']) {
        if (!await choice(page, question, 'Ask me each time').isChecked()) throw new Error('an answer was guessed');
      }
      await checkViewports(page);
      await shot(page, 'taste-signup-laptop', { fullPage: true });
      await page.setViewportSize({ width: 390, height: 844 });
      await shot(page, 'taste-signup-phone', { fullPage: true });
      await page.setViewportSize({ width: 1366, height: 768 });
    });

    await step('sign up with answers', async () => {
      await page.getByLabel('Email').fill(email);
      await page.getByLabel('Password').fill(password);
      await page.locator('select[name="city"]').selectOption('Bengaluru');
      await page.locator('input[name="budget"]').fill('1500');
      await page.locator('input[name="address"]').fill('12 Test Street, Indiranagar');
      await page.locator('select[name="diet"]').selectOption('veg');
      await choice(page, 'How spicy do you like your food?', 'Less spicy').check();
      await choice(page, 'Which food do you like most?', 'South Indian').check();
      await choice(page, 'Anything for the kitchen on every order?', 'No onion').check();
      await choice(page, 'Anything for the kitchen on every order?', 'Less oil').check();
      await page.getByRole('button', { name: 'Create account' }).click();
      await page.getByRole('heading', { name: 'Twiggy Genie' }).waitFor();
      if (await page.getByRole('button', { name: 'Tell Genie your taste' }).count()) throw new Error('asked again');
    });

    await step('favourite food is marked', async () => {
      await say(page, 'show me dosa');
      await page.locator('.g-dish', { hasText: 'Food you like' }).first().waitFor();
      await shot(page, 'taste-cards');
    });

    await step('the saved answers are used without a question', async () => {
      await say(page, 'add D0001');
      await line.filter({ hasText: 'Less spicy' }).waitFor();
      await page.getByText('Less spicy, from your profile. Only this time:').waitFor();
      await page.locator('p.g-taste').filter({ hasText: 'For the kitchen: no onion, less oil' }).last().waitFor();
      await shot(page, 'taste-used');
    });

    await step('change this dish only', async () => {
      await taste(page, 'Extra spicy');
      await line.filter({ hasText: 'Extra spicy' }).waitFor();
      await say(page, 'add one more mysore masala dosa');
      await line.filter({ hasText: 'Extra spicy' }).locator('[aria-label="Quantity 2"]').waitFor();
    });

    await step('the profile remembers, and new answers keep the cart', async () => {
      await page.getByRole('button', { name: 'Profile', exact: true }).click();
      if (!await choice(page, 'How spicy do you like your food?', 'Less spicy').isChecked()) throw new Error('forgotten');
      if (!await choice(page, 'Anything for the kitchen on every order?', 'No onion').isChecked()) throw new Error('forgotten');
      await choice(page, 'Anything for the kitchen on every order?', 'Less oil').uncheck();
      await saveProfile(page);
      await line.locator('[aria-label="Quantity 2"]').waitFor();
      await page.locator('p.g-taste').filter({ hasText: /^For the kitchen: no onion$/ }).last().waitFor();
    });

    await step('place the order with the requests on it', async () => {
      await say(page, 'show my cart');
      await say(page, 'checkout');
      await say(page, 'yes');
      const order = page.locator('.g-order').last();
      await order.getByText('For the kitchen: no onion', { exact: true }).waitFor();
      await order.getByText('Extra spicy').waitFor();
      await shot(page, 'taste-order');
    });

    await context.close();
  } finally {
    await browser.close();
  }
}

main().then(
  () => { console.log('PASS taste smoke'); },
  error => {
    // Error text may contain page or URL details, so it is only for local debugging.
    console.error('FAIL at stage: ' + stage);
    if (process.env.DEBUG) console.error(error);
    process.exitCode = 1;
  },
);
