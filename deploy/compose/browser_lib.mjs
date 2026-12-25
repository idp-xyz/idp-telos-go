// What the browser paths of the platform acceptance share (PATH U1: browser_kb.mjs; PATH U2: browser_surface.mjs; PATH BR2 and BR4: browser_browse.mjs, browser_form.mjs): the browser, the sign-in through Keycloak, a member's context with its trace and screenshot on
// failure, and the Content-Security-Policy complaints. A `securitypolicyviolation` is handed to Node as it happens (a binding of the context), so that a reload or a navigation loses none.
// Environment: WS_URL, U1_ARTIFACTS, PLAYWRIGHT_CORE, CHROMIUM, PLAYWRIGHT_BROWSERS_PATH.
import { createRequire } from 'node:module';
import { mkdirSync, readdirSync, existsSync } from 'node:fs';
import { homedir } from 'node:os';
import path from 'node:path';

const require = createRequire(import.meta.url);
export const { chromium } = require(process.env.PLAYWRIGHT_CORE || path.resolve('idp-workspace/node_modules/playwright-core'));
export const E = process.env;
export const WS = E.WS_URL;
const ART = E.U1_ARTIFACTS || path.join(E.TMPDIR || '/tmp', 'idp-u1-artifacts');
export const fail = (msg) => { throw new Error(msg); };

// a browser: the one named, else the headless shell of the local Playwright cache (a newer revision than the library's own is fine for this), else the Chromium the pinned playwright-core installed (CI)
export function executable() {
  if (E.CHROMIUM) return E.CHROMIUM;
  const cache = path.join(E.PLAYWRIGHT_BROWSERS_PATH || path.join(homedir(), '.cache', 'ms-playwright'));
  if (existsSync(cache)) {
    const shells = readdirSync(cache).filter((d) => d.startsWith('chromium_headless_shell-')).sort().reverse();
    for (const d of shells) {
      const p = path.join(cache, d, 'chrome-headless-shell-linux64', 'chrome-headless-shell');
      if (existsSync(p)) return p;
    }
  }
  return undefined;   // the Chromium that playwright-core installed (CI: `playwright-core install chromium` of the pinned version, cached in ~/.cache/ms-playwright)
}

export const csp = [];      // every Content-Security-Policy complaint of every page
export const consoleErrors = [];
const watch = (page, who) => {
  page.on('console', (m) => {
    const t = m.text();
    if (/content security policy|refused to (load|execute|apply|connect|frame)/i.test(t)) csp.push(`${who}: ${t}`);
    if (m.type() === 'error') consoleErrors.push(`${who}: ${t}`);
  });
  page.on('pageerror', (e) => consoleErrors.push(`${who}: pageerror ${e}`));
};

export async function login(page, user, password) {
  await page.goto(WS + '/');
  await page.getByText('使用企业账号登录').click();
  await page.waitForURL(/127\.0\.0\.1:7443\/realms\/idp\/protocol\/openid-connect\/auth/, { timeout: 20000 });
  await page.fill('#username', user);
  await page.fill('#password', password);
  await page.click('#kc-login');
  await page.waitForURL(WS + '/', { timeout: 20000 });
  await page.waitForSelector('.who', { timeout: 20000 });
  if ((await page.textContent('.who')) !== user) fail(`signed in as ${await page.textContent('.who')}, want ${user}`);
}

// a nav button may carry a badge (收件箱 1): the name is the text, optionally followed by a number (with or without a space)
export const nav = (page, name) => page.locator('nav').getByRole('button', { name: new RegExp(`^${name}\\s*\\d*$`) });

// options.prepare(page, context) runs before the sign-in (listeners that must see the page from its first request)
export async function member(browser, who, user, password, body, options = {}) {
  const ctx = await browser.newContext({ ignoreHTTPSErrors: true, acceptDownloads: true });
  await ctx.exposeBinding('__cspReport', (_source, v) => { csp.push(`${who}: securitypolicyviolation ${v}`); });
  await ctx.addInitScript(() => {
    document.addEventListener('securitypolicyviolation', (e) => { void window.__cspReport(`${e.violatedDirective} ${e.blockedURI}`); });
  });
  await ctx.tracing.start({ screenshots: true, snapshots: true });
  const page = await ctx.newPage();
  watch(page, who);
  page.on('dialog', (d) => { void d.accept(); });   // the shell asks with window.confirm before it deletes a conversation (idp-workspace D37-10)
  try {
    if (options.prepare) await options.prepare(page, ctx);
    await login(page, user, password);
    await body(page, ctx);
    await page.evaluate(() => new Promise((r) => setTimeout(r, 0)));   // a violation of the last step reaches Node before the context closes
    await ctx.tracing.stop();   // on success the trace is not kept
  } catch (e) {
    mkdirSync(ART, { recursive: true });
    await page.screenshot({ path: path.join(ART, `${who}.png`), fullPage: true }).catch(() => {});
    await ctx.tracing.stop({ path: path.join(ART, `${who}-trace.zip`) }).catch(() => {});
    throw e;
  } finally {
    await ctx.close();
  }
}

// ---- the card on which a member allows a waiting call or refuses it (PATH BR2 and BR4)

/** what a card shows under a name; null when it is not there */
export const shown = async (card, id) => { const at = card.getByTestId(id), n = await at.count(); return n === 1 ? spaced(await at.innerText()) : n === 0 ? null : fail(`${id} is there ${n} times`); };
export const spaced = (text) => text.replace(/\s+/g, ' ').trim();

/** a new conversation with an agent, up to the card that asks the member; prints `run <id> <thread>` */
export async function ask(page, agent, message) {
  await page.goto(WS + '/');
  await nav(page, '对话').click();
  const picker = page.getByRole('combobox', { name: '智能体' });
  await picker.waitFor({ timeout: 20000 });
  await picker.selectOption({ label: agent });
  await page.getByRole('textbox', { name: '消息' }).fill(message);
  const [asked] = await Promise.all([page.waitForResponse((r) => r.url().endsWith('/actions/invoke') && r.request().method() === 'POST', { timeout: 30000 }), page.getByRole('button', { name: '发送', exact: true }).click()]);
  if (!asked.ok()) fail(`the action was refused: HTTP ${asked.status()}`);
  const { id, threadId } = (await asked.json()).result;
  console.log(`run ${id} ${threadId}`);
  const card = page.getByRole('group', { name: '需要你的确认' });
  await card.waitFor({ timeout: 60000 });
  return card;
}

/** 拒绝, until the run is over */
export async function refuse(page, card) {
  const [told] = await Promise.all([page.waitForResponse((r) => r.request().method() === 'POST' && /\/decide$/.test(new URL(r.url()).pathname), { timeout: 30000 }), card.getByRole('button', { name: '拒绝' }).click()]);
  if (!told.ok() || told.request().postDataJSON().decision !== 'reject') fail(`拒绝 sent ${told.request().postData()}: HTTP ${told.status()}`);
  await page.getByRole('button', { name: '发送', exact: true }).waitFor({ timeout: 60000 });
  if (await card.count()) fail('the card is still there after the member refused the call');
}
