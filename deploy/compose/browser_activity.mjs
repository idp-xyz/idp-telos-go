// PATH S1 (f): the Workspace shell (idp-workspace D38) with a finished run of an activity-delivery agent (idp.telos.host 1.16.0). Chromium, driven by playwright-core, signs dave in through Keycloak and opens the conversation
// of the run: the assistant's turn shows the muted line "已完成（没有文字回答）" (the run finished and had no words), and shows no raw JSON (the activity's content, or the JSON text the thread keeps as an activity message); after a reload (the
// history is read from the HOST's thread messages) it is the same; no Content-Security-Policy violation (console or securitypolicyviolation event). The member's own message is shown as typed, so the check is on the assistant's turn.
// Environment (deploy/compose/path_s1.sh sets it): WS_URL, DAVE_USER/DAVE_PASSWORD, WORD (a word of the conversation's first message and of the JSON), U1_ARTIFACTS, PLAYWRIGHT_CORE, CHROMIUM.
import { createRequire } from 'node:module';
import { mkdirSync, readdirSync, existsSync } from 'node:fs';
import { homedir } from 'node:os';
import path from 'node:path';

const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || path.resolve('idp-workspace/node_modules/playwright-core'));
const E = process.env;
const WS = E.WS_URL;
const ART = E.U1_ARTIFACTS || path.join(E.TMPDIR || '/tmp', 'idp-s1-artifacts');
const fail = (msg) => { throw new Error(msg); };
const LINE = '已完成（没有文字回答）';

function executable() {
  if (E.CHROMIUM) return E.CHROMIUM;
  const cache = path.join(E.PLAYWRIGHT_BROWSERS_PATH || path.join(homedir(), '.cache', 'ms-playwright'));
  if (existsSync(cache)) {
    for (const d of readdirSync(cache).filter((x) => x.startsWith('chromium_headless_shell-')).sort().reverse()) {
      const p = path.join(cache, d, 'chrome-headless-shell-linux64', 'chrome-headless-shell');
      if (existsSync(p)) return p;
    }
  }
  return undefined;
}

const csp = [];
const browser = await chromium.launch({ ...(executable() ? { executablePath: executable() } : {}), args: ['--no-sandbox'] });
const ctx = await browser.newContext({ ignoreHTTPSErrors: true });
await ctx.addInitScript(() => {
  document.addEventListener('securitypolicyviolation', (e) => { (window.__csp = window.__csp || []).push(`${e.violatedDirective} ${e.blockedURI}`); });
});
await ctx.tracing.start({ screenshots: true, snapshots: true });
const page = await ctx.newPage();
page.on('console', (m) => { if (/content security policy|refused to (load|execute|apply|connect|frame)/i.test(m.text())) csp.push(m.text()); });
const t0 = Date.now();
const nav = (name) => page.locator('nav').getByRole('button', { name: new RegExp(`^${name}\\s*\\d*$`) });

// the conversation's assistant turn: the muted line, no raw JSON
async function look(when) {
  await nav('对话').click();
  const item = page.locator('.chat-item', { hasText: E.WORD }).first();
  await item.waitFor({ timeout: 30000 });
  await item.click();
  const turn = page.locator('.turn.assistant').last();
  await turn.waitFor({ timeout: 30000 });
  await page.getByText(LINE).first().waitFor({ timeout: 30000 }).catch(() => fail(`${when}: the line "${LINE}" is not shown; the assistant's turn says: ${'' }`));
  const answers = await page.locator('.turn.assistant').allTextContents();
  const text = answers.join('\n');
  if (!text.includes(LINE)) fail(`${when}: the assistant's turn lacks "${LINE}": ${text.slice(0, 200)}`);
  if (/[{}]|"summary"|"id"|idp\.example\/plan/.test(text) || text.includes(E.WORD)) fail(`${when}: raw JSON or the activity's content is in the assistant's turn: ${text.slice(0, 300)}`);
  return answers.length;
}

try {
  await page.goto(WS + '/');
  await page.getByText('使用企业账号登录').click();
  await page.waitForURL(/127\.0\.0\.1:7443\/realms\/idp\/protocol\/openid-connect\/auth/, { timeout: 20000 });
  await page.fill('#username', E.DAVE_USER);
  await page.fill('#password', E.DAVE_PASSWORD);
  await page.click('#kc-login');
  await page.waitForURL(WS + '/', { timeout: 20000 });
  await page.waitForSelector('.who', { timeout: 20000 });
  const n1 = await look('after the sign-in');
  await page.reload();
  await page.waitForSelector('.who', { timeout: 20000 });
  const n2 = await look('after the reload');
  const body = await page.evaluate(() => document.body.innerText);
  if (/"summary"/.test(body.replace(/^.*json: .*$/gm, ''))) fail('after the reload: raw JSON is on the page outside the member\'s own message');
  for (const v of await page.evaluate(() => window.__csp || [])) csp.push(`securitypolicyviolation ${v}`);
  if (csp.length) fail(`Content-Security-Policy complaints: ${csp.slice(0, 5).join(' | ')}`);
  await ctx.tracing.stop();
  console.log(`the finished activity run's turn shows "${LINE}" and no raw JSON, as the run is opened (${n1} assistant turn(s)) and after a reload (${n2}); no Content-Security-Policy violation in the console or as a securitypolicyviolation event; ${Math.round((Date.now() - t0) / 1000)} s`);
} catch (e) {
  mkdirSync(ART, { recursive: true });
  await page.screenshot({ path: path.join(ART, 's1-dave.png'), fullPage: true }).catch(() => {});
  await ctx.tracing.stop({ path: path.join(ART, 's1-dave-trace.zip') }).catch(() => {});
  console.error(`FAIL: PATH S1f ${e.message}${csp.length ? ` (CSP: ${csp.slice(0, 3).join(' | ')})` : ''}`);
  process.exitCode = 1;
} finally {
  await ctx.close();
  await browser.close();
}
