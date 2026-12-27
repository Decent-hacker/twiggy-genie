'use strict';
// Comfort check: nothing the user wrote or was reading gets lost, errors can be recovered from, and
// cancelling an order asks first. Usage: BASE_URL=http://127.0.0.1:8000 node scripts/comfort_smoke.cjs
// Needs Playwright and Chrome, like the other browser checks. SHOT_DIR=folder saves screenshots.

const { chromium } = require('playwright');

const TIMEOUT = 20000;
const base = new URL(process.env.BASE_URL || '').origin;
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
const log = page => page.getByRole('log');
const idle = page => page.locator('button.g-send').waitFor();
async function say(page, text) {
  await box(page).fill(text);
  await box(page).press('Enter');
  await page.locator('.g-user .g-text', { hasText: text }).last().waitFor();
  await idle(page);
}
async function shot(page, name) {
  if (process.env.SHOT_DIR) await page.screenshot({ path: `${process.env.SHOT_DIR}/${name}.png` });
}
/** Every request to this address fails, as if the connection was lost. */
const cut = (page, path) => page.route(path, route => route.abort());

async function main() {
  const browser = await chromium.launch({ channel: 'chrome' });
  try {
    const context = await browser.newContext({ viewport: { width: 1366, height: 768 } });
    context.setDefaultTimeout(TIMEOUT);
    const page = await context.newPage();
    let pageErrors = 0;
    page.on('pageerror', () => { pageErrors++; });
    await page.addInitScript(() => { window.__csp = 0; document.addEventListener('securitypolicyviolation', () => { window.__csp++; }); });
    const list = page.getByRole('navigation', { name: 'Your chats' });
    const cart = page.getByRole('complementary', { name: 'Your cart' });

    await step('a lost connection at sign-in is explained, and the password can be read', async () => {
      await page.goto(base + '/');
      await page.getByLabel('Password').fill('not-a-real-password');
      await page.getByRole('button', { name: 'Show password' }).click();
      assert(await page.getByLabel('Password').getAttribute('type') === 'text');
      await page.getByRole('button', { name: 'Hide password' }).click();
      assert(await page.getByLabel('Password').getAttribute('type') === 'password');
      await cut(page, '**/api/auth/demo');
      await page.getByRole('button', { name: /Try the demo/ }).click();
      await page.getByRole('alert').getByText('Check your connection and try again').waitFor();
      await shot(page, 'comfort-signin-error');
      await page.unroute('**/api/auth/demo');
      await page.getByRole('button', { name: /Try the demo/ }).click();
      await page.getByRole('heading', { name: 'What are you hungry for?' }).waitFor();
    });

    await step('a new chat starts at its top', async () => {
      await page.setViewportSize({ width: 1024, height: 520 });
      await page.reload();
      await page.getByRole('heading', { name: 'What are you hungry for?' }).waitFor();
      await page.waitForTimeout(200);
      assert(await log(page).evaluate(el => el.scrollTop) === 0, 'the start is cut off');
      await page.setViewportSize({ width: 1366, height: 768 });
    });

    await step('an unsent message survives a visit to the profile', async () => {
      await box(page).fill('something for tonight');
      await page.getByRole('button', { name: 'Profile', exact: true }).click();
      await page.getByRole('heading', { name: 'Your food profile' }).waitFor();
      await page.getByRole('button', { name: 'Back to Genie' }).click();
      assert(await box(page).inputValue() === 'something for tonight');
      await page.getByRole('button', { name: 'Profile', exact: true }).click();
      await page.getByRole('button', { name: 'Save preferences' }).click();
      await page.locator('.g-notice', { hasText: 'Preferences saved.' }).waitFor();
      await page.getByRole('button', { name: 'Dismiss' }).click();
      assert(await page.locator('.g-notice').count() === 0);
    });

    await step('a message that did not arrive goes back in the box, and is sent only once', async () => {
      let sent = 0;
      await page.route('**/api/genie', route => { sent++; return route.abort(); });
      await box(page).fill('show vegetarian food under 300');
      await box(page).press('Enter');
      await page.locator('.g-notice', { hasText: 'Your message is back in the box.' }).waitFor();
      await page.waitForTimeout(1500);
      assert(sent === 1, 'sent again without asking');
      assert(await box(page).inputValue() === 'show vegetarian food under 300');
      await page.unroute('**/api/genie');
      await box(page).press('Enter');
      await page.locator('.g-dish').first().waitFor();
      await idle(page);
      assert(await page.locator('.g-notice').count() === 0, 'old error');

      // Nothing can be checked now, so the page says that the message may have arrived.
      await cut(page, '**/api/genie');
      await cut(page, '**/api/chats/*');
      await box(page).fill('show my cart');
      await box(page).press('Enter');
      await page.locator('.g-notice', { hasText: 'It may have arrived' }).waitFor();
      await page.unroute('**/api/genie');
      await page.unroute('**/api/chats/*');
      await box(page).fill('');
      await page.getByRole('button', { name: 'Dismiss' }).click();
    });

    await step('a message that did arrive is not offered again when the reply is lost', async () => {
      const count = await page.locator('.g-user').count();
      await page.route('**/api/genie', async route => { await route.fetch(); await route.abort(); });
      await box(page).fill('show my cart');
      await box(page).press('Enter');
      await page.locator('.g-genie .g-text', { hasText: /cart/i }).last().waitFor();
      await page.unroute('**/api/genie');
      await idle(page);
      assert(await box(page).inputValue() === '', 'it would be sent twice');
      assert(await page.locator('.g-user').count() === count + 1);
    });

    await step('each chat opens where the user was reading', async () => {
      for (const text of ['show vegetarian food under 250', 'show my cart', 'show vegetarian food under 200']) await say(page, text);
      await log(page).evaluate(el => { el.scrollTop = 160; });
      await page.getByRole('button', { name: 'Latest' }).waitFor();
      const top = await log(page).evaluate(el => el.scrollTop);
      await list.getByRole('button', { name: 'New chat' }).click();
      await page.getByRole('heading', { name: 'What are you hungry for?' }).waitFor();
      await list.getByRole('button', { name: 'show vegetarian food under 300', exact: true }).click();
      await page.locator('.g-dish').first().waitFor();
      await page.getByRole('button', { name: 'Latest' }).waitFor();
      assert(Math.abs(await log(page).evaluate(el => el.scrollTop) - top) < 5, 'the place was lost');
      await page.getByRole('button', { name: 'Latest' }).click();
      assert(await box(page).evaluate(el => document.activeElement === el));
      await list.getByText('Today', { exact: true }).waitFor();
    });

    await step('the cart and the chat list can be loaded again', async () => {
      await cut(page, '**/api/cart');
      await cut(page, '**/api/chats?q=*');
      await page.reload();
      await cart.getByText('Could not load your cart.').waitFor();
      await list.getByText('Could not load your chats.').waitFor();
      await shot(page, 'comfort-reload');
      await page.unroute('**/api/cart');
      await page.unroute('**/api/chats?q=*');
      await cart.getByRole('button', { name: 'Reload cart' }).click();
      await cart.getByText('Nothing yet.').waitFor();
      await list.getByRole('button', { name: 'Reload list' }).click();
      await list.getByRole('listitem').first().waitFor();
    });

    await step('a chat that did not open can be opened again', async () => {
      await cut(page, '**/api/chats/*');
      await page.reload();
      await page.locator('.g-notice', { hasText: 'Could not reach Genie' }).waitFor();
      await page.unroute('**/api/chats/*');
      await page.getByRole('button', { name: 'Reload chat' }).click();
      await page.locator('.g-dish').first().waitFor();
      assert(await page.locator('.g-notice').count() === 0);
    });

    await step('when the microphone fails, the text stays and can be sent', async () => {
      await box(page).fill('something light');
      await page.getByRole('button', { name: 'Speak a message' }).click();
      await page.getByRole('status').getByText('or type instead').waitFor();
      await shot(page, 'comfort-mic');
      assert(await box(page).inputValue() === 'something light' && await page.locator('button.g-send').isEnabled());
      await box(page).fill('');
    });

    await step('being offline is shown until the connection is back', async () => {
      await context.setOffline(true);
      await page.getByText('You are offline.').waitFor();
      await context.setOffline(false);
      await page.getByText('You are offline.').waitFor({ state: 'detached' });
    });

    await step('phone: the cart is one tap away, and opening things does not open the keyboard', async () => {
      // The other chat has a low budget from the messages above.
      await list.getByRole('button', { name: 'New chat' }).click();
      await page.getByRole('heading', { name: 'What are you hungry for?' }).waitFor();
      await say(page, 'add D0001');
      const taste = page.locator('.g-tastes button', { hasText: 'As on the menu' });
      if (await taste.count()) { await taste.click(); await idle(page); }
      await page.setViewportSize({ width: 390, height: 844 });
      await say(page, 'show my cart');
      const bar = page.getByRole('button', { name: /1 item · ₹\d+/ });
      await bar.waitFor();
      await shot(page, 'comfort-phone-bar');
      const sheet = page.getByRole('dialog', { name: 'Your cart' });
      const inside = () => sheet.evaluate(el => el.contains(document.activeElement));
      await bar.click();
      await sheet.getByRole('button', { name: 'Close cart' }).waitFor();
      for (let i = 0; i < 9; i++) { await page.keyboard.press('Tab'); assert(await inside(), 'Tab left the cart'); }
      for (let i = 0; i < 9; i++) { await page.keyboard.press('Shift+Tab'); assert(await inside(), 'Shift+Tab left the cart'); }
      await page.keyboard.press('Escape');
      assert(await bar.evaluate(el => document.activeElement === el), 'focus did not return');

      // A change in the cart must not move the chat behind it.
      await log(page).evaluate(el => { el.scrollTop = 0; });
      await page.getByRole('button', { name: 'Latest' }).waitFor();
      await bar.click();
      await sheet.getByRole('button', { name: /^Increase/ }).click();
      await sheet.getByLabel('Quantity 2').waitFor();
      await idle(page);
      assert(await inside(), 'the focus was lost after a change');
      await sheet.getByRole('button', { name: /^Decrease/ }).click();
      await sheet.getByLabel('Quantity 1').waitFor();
      await idle(page);
      await page.keyboard.press('Escape');
      assert(await log(page).evaluate(el => el.scrollTop) < 5, 'the chat moved');

      // The change brought a new preview, so the bar is gone and the focus is on the button at the top.
      const top = page.getByRole('button', { name: /^Cart/ });
      assert(await top.evaluate(el => document.activeElement === el), 'focus is lost');
      await top.click();
      await sheet.getByRole('button', { name: 'Preview order' }).click();
      await page.locator('.g-confirm .g-yes').waitFor();
      assert(await bar.count() === 0, 'two ways to check out at once');
      await page.getByRole('button', { name: 'Your chats' }).click();
      await list.getByRole('button', { name: 'New chat' }).click();
      assert(await box(page).evaluate(el => document.activeElement !== el), 'the keyboard opens');
      await page.setViewportSize({ width: 1366, height: 768 });
    });

    await step('an order shows its progress, and cancelling asks first', async () => {
      await say(page, 'preview order');
      await page.locator('.g-confirm .g-yes').click();
      await page.locator('.g-steps .g-now', { hasText: 'Placed' }).waitFor();
      await idle(page);
      await shot(page, 'comfort-order');
      const count = await page.locator('.g-user').count();
      const ask = page.getByRole('group', { name: 'Cancel this order?' });
      await page.getByRole('button', { name: 'Cancel order' }).click();
      await shot(page, 'comfort-cancel');
      await ask.getByRole('button', { name: 'Keep it' }).click();
      assert(await page.locator('.g-user').count() === count, 'cancelled without asking');
      await page.getByRole('button', { name: 'Cancel order' }).click();
      await ask.getByRole('button', { name: 'Yes, cancel' }).click();
      await page.locator('.g-order .g-status', { hasText: /^Cancelled$/ }).last().waitFor();
      assert(await page.locator('.g-steps').count() === 0 && await page.getByRole('button', { name: 'Cancel order' }).count() === 0);
    });

    await step('the next person does not see an unsent message', async () => {
      await idle(page);
      await box(page).fill('my private note');
      await page.getByRole('button', { name: 'Log out' }).click();
      await page.getByRole('button', { name: /Try the demo/ }).click();
      await page.getByRole('heading', { name: 'What are you hungry for?' }).waitFor();
      assert(await box(page).inputValue() === '');
    });

    await step('no page errors or CSP violations', async () => {
      assert(pageErrors === 0 && await page.evaluate(() => window.__csp) === 0);
    });
    console.log('PASS comfort smoke');
  } finally {
    await browser.close();
  }
}

main().catch(error => {
  console.log('FAIL at: ' + stage);
  if (process.env.DEBUG) console.log(String(error).slice(0, 700));
  process.exitCode = 1;
});
