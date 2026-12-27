'use strict';
// Checks that an outside app can connect with the user's own account: sign in, the question, Allow,
// Cancel, the tools and disconnecting. This script plays the app and waits for the answer on this
// computer, as Claude Code does. Usage: BASE_URL=https://host node scripts/connect_smoke.cjs
// Needs Playwright and Chrome, like the other browser checks. SHOT_DIR=folder saves screenshots.

const { createHash, randomBytes } = require('node:crypto');
const http = require('node:http');
const { chromium } = require('playwright');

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
async function shot(page, name) {
  if (process.env.SHOT_DIR) await page.screenshot({ path: `${process.env.SHOT_DIR}/${name}.png`, fullPage: true });
}
const json = async (url, init) => (await fetch(url, init)).json();

async function main() {
  // Where the app waits. The browser comes back here with the answer.
  let arrived;
  const app = http.createServer((req, res) => {
    const url = new URL(req.url, 'http://127.0.0.1');
    res.end('You can close this window.');
    if (url.pathname === '/callback') arrived?.(url.searchParams);
  });
  await new Promise(done => app.listen(0, '127.0.0.1', done));
  const redirect = `http://127.0.0.1:${app.address().port}/callback`;
  const browser = await chromium.launch({ channel: 'chrome' });
  try {
    const context = await browser.newContext({ viewport: { width: 1366, height: 768 } });
    context.setDefaultTimeout(20000);
    const page = await context.newPage();
    let problems = 0;
    page.on('pageerror', () => { problems++; });
    await page.addInitScript(() => document.addEventListener('securitypolicyviolation', () => { window.__csp = 1; }));
    let server, id, verifier, state, token;

    /** Opens the question in the browser, as the app does. */
    async function ask() {
      verifier = randomBytes(48).toString('base64url');
      state = randomBytes(16).toString('hex');
      const url = new URL(server.authorization_endpoint);
      url.search = new URLSearchParams({
        response_type: 'code', client_id: id, redirect_uri: redirect, state, resource: base + '/mcp',
        code_challenge: createHash('sha256').update(verifier).digest('base64url'), code_challenge_method: 'S256',
      });
      await page.goto(url.href);
    }
    async function click(name) {
      const back = new Promise(done => { arrived = done; });
      await page.getByRole('button', { name, exact: true }).click();
      const answer = await back;
      await page.getByText('You can close this window.').waitFor();
      assert(answer.get('state') === state, 'the state changed');
      return answer;
    }
    async function redeem(code) {
      const form = { grant_type: 'authorization_code', code, client_id: id, redirect_uri: redirect, code_verifier: verifier, resource: base + '/mcp' };
      const response = await fetch(server.token_endpoint, { method: 'POST', body: new URLSearchParams(form) });
      return { status: response.status, body: await response.json() };
    }
    async function tool(name, args = {}) {
      const response = await fetch(base + '/mcp', {
        method: 'POST',
        headers: { Authorization: 'Bearer ' + token, 'Content-Type': 'application/json', Accept: 'application/json, text/event-stream' },
        body: JSON.stringify({ jsonrpc: '2.0', id: 1, method: 'tools/call', params: { name, arguments: args } }),
      });
      return { status: response.status, data: response.ok ? (await response.json()).result?.structuredContent : undefined };
    }
    const question = page.getByRole('heading', { name: 'Connect an app on this computer?' });

    await step('the app finds the sign-in page from the refused request', async () => {
      const refused = await fetch(base + '/mcp', { method: 'POST' });
      const place = /resource_metadata="([^"]+)"/.exec(refused.headers.get('www-authenticate'))?.[1];
      assert(refused.status === 401 && place?.startsWith(base), 'no address in the challenge');
      const about = await json(place);
      server = await json(about.authorization_servers[0] + '/.well-known/oauth-authorization-server');
      assert(about.resource === base + '/mcp' && server.issuer === base, 'wrong addresses');
      const made = await json(server.registration_endpoint, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ redirect_uris: [redirect], client_name: 'ChatGPT', grant_types: ['authorization_code', 'refresh_token'], response_types: ['code'], token_endpoint_auth_method: 'none' }),
      });
      id = made.client_id;
      assert(id, 'not registered');
    });

    await step('a visitor signs in first, then sees who asks and for what', async () => {
      await ask();
      await page.getByText('Sign in to connect an app on this computer to Twiggy.').waitFor();
      await shot(page, 'connect-signin');
      await page.getByRole('button', { name: /Try the demo/ }).click();
      await question.waitFor();
      assert(!await page.getByText('ChatGPT').count(), 'the page repeats the name the app gave itself');
      const orders = page.getByText('Place, track and cancel simulated orders');
      assert(await orders.isVisible());
      await shot(page, 'connect-laptop');
      await page.setViewportSize({ width: 360, height: 740 });
      assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), 'cut off on a phone');
      assert(await orders.isVisible(), 'a phone hides what the app may do');
      await shot(page, 'connect-phone');
      await page.setViewportSize({ width: 1366, height: 768 });
    });

    await step('Cancel gives the app nothing', async () => {
      const answer = await click('Cancel');
      assert(answer.get('error') === 'access_denied' && !answer.get('code'));
    });

    await step('Allow connects the app to the same account', async () => {
      await ask();
      await question.waitFor(); // Still signed in, so there is no second sign-in.
      const answer = await click('Allow');
      const { status, body } = await redeem(answer.get('code'));
      assert(status === 200 && body.access_token, 'no token');
      token = body.access_token;
      assert((await redeem(answer.get('code'))).status === 400, 'the code worked twice');
      assert((await tool('add_to_cart', { dish_id: 'D0001', quantity: 1 })).status === 200);
      await page.goto(base + '/');
      await page.getByRole('complementary', { name: 'Your cart' }).getByText('D0001').waitFor();
    });

    await step('the app can order after a preview, and the website shows the same order', async () => {
      const preview = (await tool('preview_order')).data;
      const order = (await tool('place_order', { confirmation_id: preview.confirmation_id })).data.result;
      assert(order.order_id && order.status === 'PLACED', 'no order');
      const orders = await page.evaluate(async () => (await fetch('/api/orders', { headers: { 'X-Twiggy-Client': 'web' } })).text());
      assert(orders.includes(order.order_id), 'the website does not know the order');
      assert((await tool('cancel_order', { order_id: order.order_id })).data.status === 'CANCELLED');
    });

    await step('the token does not open the rest of the site', async () => {
      const response = await fetch(base + '/api/profile', { headers: { Authorization: 'Bearer ' + token } });
      assert(response.status === 401);
    });

    await step('the profile disconnects the app', async () => {
      await page.getByRole('button', { name: 'Profile', exact: true }).click();
      await page.getByRole('button', { name: 'Disconnect all apps' }).click();
      await page.getByText('No app can use your account now.').waitFor();
      await shot(page, 'connect-profile');
      assert((await tool('view_cart')).status === 401, 'the token still works');
    });

    await step('an old or invented request says so', async () => {
      await page.goto(base + '/connect#invented');
      await page.getByRole('heading', { name: 'This request has expired' }).waitFor();
      await page.getByRole('link', { name: 'Open Twiggy Genie' }).click();
      await page.getByRole('heading', { name: 'What are you hungry for?' }).waitFor();
      assert(problems === 0 && !await page.evaluate(() => window.__csp), 'errors on the page');
    });
  } finally {
    await browser.close();
    app.close();
  }
}

main().then(() => console.log('PASS connect smoke'), error => {
  console.error(`FAIL at "${stage}": ${String(error.message || error).split('\n')[0]}`);
  process.exit(1);
});
