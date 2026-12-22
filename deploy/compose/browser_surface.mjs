// PATH U2: a surface in the member's conversation (batch 8; idp-workspace D43 to D49; docs/adr/workspace-surface-rendering-design.md section 4, attack rows R6, R7, R12, R18, R19). dave types the scripted
// component graph to the surface agent in the shell; the HOST reads the data from the data tool double and sends one a2ui-surface snapshot; the shell draws it.
//   U2a  signing in and opening the conversation view ask for no surface chunk; no script of that time holds the catalog id, the surface chunk does
//   U2b  the surface appears: group 界面 (aria-live off), one status line 界面已显示, the three amounts and the table's rows are the data tool's, the chunk was asked for between the message and the surface
//   U2c  sorting, selecting a row and turning a chart into a table make no request; nothing that would change a parameter or start an action can be operated
//   U2d  after a reload the surface is read again from the run's events (one SSE replay) and says 数据截至 a time
//   U2e  the data tool fails: the turn says the fixed words and has no surface
//   U2f  the inbox says the fixed words for the run and holds nothing of the graph or the data
// Over the whole path, the reload included: no Content-Security-Policy violation (collected on the Node side as it happens, and shown to work by one made on purpose at the end); no data value in
// localStorage, sessionStorage, IndexedDB or any console message. Each step prints `ID<TAB>what it proved` (path_u2.sh makes the PASS lines).
// Environment (path_u2.sh): WS_URL, DAVE_USER, DAVE_PASSWORD, U2_SPEC (the message, the app, the expected values), DATATOOL (the double's test controls), U1_ARTIFACTS, PLAYWRIGHT_CORE, CHROMIUM.
import { readFileSync } from 'node:fs';
import { E, fail, chromium, executable, csp, nav, member } from './browser_lib.mjs';

const S = JSON.parse(readFileSync(E.U2_SPEC, 'utf-8'));
const CATALOG_PART = S.catalog.replace(/^https:\/\/[^/]+\//, '');   // as a bundler writes it, whatever it does with the rest of the address
const FAILURE = '这个界面的数据没能取到，请稍后再试';
const STEP = { id: 'U2' };
const need = (cond, msg) => { if (!cond) fail(msg); };
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
const said = [];
const ok = (id, text) => said.push(`${id}\t${text}`);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const requests = [];   // every request of the page, in order
const scripts = [];    // { name, seq, holds } of every /assets/*.js
const pending = [];    // reads of response bodies and console arguments still under way
const consoleSaid = [];

function prepare(page) {
  page.on('request', (r) => requests.push({ seq: requests.length + 1, url: r.url(), method: r.method(), accept: r.headers().accept ?? '' }));
  page.on('response', (res) => {
    const u = new URL(res.url());
    if (!/^\/assets\/.*\.js$/.test(u.pathname)) return;
    const seq = requests.findIndex((q) => q.url === res.url() && !q.seen);
    const entry = { name: u.pathname.slice('/assets/'.length), seq: seq < 0 ? requests.length : requests[seq].seq, holds: false };
    if (seq >= 0) requests[seq].seen = true;
    scripts.push(entry);
    pending.push(res.text().then((t) => { entry.holds = t.includes(CATALOG_PART); }, (e) => { entry.error = String(e); }));
  });
  page.on('console', (m) => {
    consoleSaid.push(m.text());
    pending.push(Promise.all(m.args().map((a) => a.jsonValue().then((v) => JSON.stringify(v), () => ''))).then((v) => { consoleSaid.push(v.join(' ')); }));
  });
  page.on('pageerror', (e) => consoleSaid.push(String(e.stack ?? e)));
}

const isChunk = (s) => /^SurfaceView-[\w-]+\.js$/.test(s.name);
/** waits until the page has asked for nothing new for `ms` */
async function quiet(ms = 1500, max = 15000) {
  const t0 = Date.now();
  for (let n = -1; n !== requests.length;) {
    n = requests.length;
    await sleep(ms);
    if (Date.now() - t0 > max) fail(`the page does not fall quiet: ${requests.slice(-5).map((r) => r.url).join(' ')}`);
  }
}

/** what the member sees of one surface: the amounts and the table of shipments */
async function contents(block) {
  const amounts = block.getByRole('group', { name: /^金额：/ });
  const values = await amounts.locator('.sf-value').allTextContents();
  const table = block.getByRole('table', { name: '运单明细' });
  const headers = await table.getByRole('columnheader').allTextContents();
  const rows = await table.locator('tbody tr').evaluateAll((trs) => trs.map((tr) => [...tr.cells].map((c) => c.textContent)));
  return { values, headers, rows };
}

async function shown(block) {
  await block.getByRole('status').filter({ hasText: /\S/ }).waitFor({ timeout: 60000 });
  const status = await block.getByRole('status').allTextContents();
  need(same(status, ['界面已显示']), `the block's status lines are ${JSON.stringify(status)} (want one: 界面已显示)`);
}

async function send(page, text) {
  await page.getByRole('textbox', { name: '消息' }).fill(text);
  const [res] = await Promise.all([page.waitForResponse((r) => r.url().endsWith('/actions/invoke') && r.request().method() === 'POST', { timeout: 30000 }), page.getByRole('button', { name: '发送' }).click()]);
  need(res.ok(), `the action was refused: HTTP ${res.status()}`);
  return (await res.json()).result.id;
}

const sw = async (fail_) => {
  const r = await fetch(`${E.DATATOOL}/_test/config`, { method: 'POST', body: JSON.stringify({ fail: fail_, marker: fail_ ? 'UPSTREAM-U2' : null }) });
  need(r.ok, `the data tool double's switch: HTTP ${r.status}`);
};

const stored = (page) => page.evaluate(async () => {
  const out = [JSON.stringify({ ...localStorage }), JSON.stringify({ ...sessionStorage })];
  const dbs = indexedDB.databases ? await indexedDB.databases() : [];
  for (const { name } of dbs) {
    const db = await new Promise((res, rej) => { const q = indexedDB.open(name); q.onsuccess = () => res(q.result); q.onerror = () => rej(q.error); });
    for (const store of db.objectStoreNames) {
      const all = await new Promise((res, rej) => { const q = db.transaction(store).objectStore(store).getAll(); q.onsuccess = () => res(q.result); q.onerror = () => rej(q.error); });
      out.push(`${name}/${store} ${JSON.stringify(all)}`);
    }
    db.close();
  }
  return { text: out.join('\n'), keys: [...Object.keys(localStorage), ...Object.keys(sessionStorage)], databases: dbs.length };
});

const browser = await chromium.launch({ ...(executable() ? { executablePath: executable() } : {}), args: ['--no-sandbox'] });
const t0 = Date.now();
try {
  await member(browser, 'u2-dave', E.DAVE_USER, E.DAVE_PASSWORD, async (page) => {
    // ------------------------------------------------------------------------------------------------ U2a
    STEP.id = 'U2a';
    await nav(page, '对话').click();
    const picker = page.getByRole('combobox', { name: '智能体' });
    await picker.waitFor({ timeout: 20000 });
    await picker.selectOption({ label: `${S.app} · ${S.action}` });
    await quiet();
    await Promise.all(pending);
    need(scripts.length > 0 && !scripts.some((s) => s.error), `the page's scripts could not be read: ${JSON.stringify(scripts)}`);
    need(!scripts.some(isChunk) && !requests.some((r) => r.url.includes('/assets/SurfaceView-')), `the surface chunk was asked for before there was a surface: ${scripts.map((s) => s.name)}`);
    need(!scripts.some((s) => s.holds), `a script of the start holds ${CATALOG_PART}: ${JSON.stringify(scripts.filter((s) => s.holds))}`);
    const atStart = scripts.map((s) => s.name);

    // ------------------------------------------------------------------------------------------------ U2b
    STEP.id = 'U2b';
    const sendSeq = requests.length;
    const runId = await send(page, S.message);
    const block = page.getByRole('group', { name: '界面', exact: true });
    await block.waitFor({ timeout: 60000 });
    await shown(block);
    const visibleSeq = requests.length;
    await Promise.all(pending);
    const chunks = scripts.filter(isChunk);
    need(chunks.length === 1, `surface chunks asked for: ${JSON.stringify(scripts.map((s) => s.name))} (want one SurfaceView-<hash>.js)`);
    need(chunks[0].holds, `${chunks[0].name} does not hold ${CATALOG_PART}`);
    need(chunks[0].seq > sendSeq && chunks[0].seq <= visibleSeq, `the chunk was request ${chunks[0].seq}; the message was sent after ${sendSeq} and the surface was visible after ${visibleSeq}`);
    ok('U2a', `signed in and opened 对话 with the surface agent picked: ${atStart.join(', ')} asked for, no SurfaceView chunk, none of them holds ${CATALOG_PART}; ${chunks[0].name} holds it and was asked for only after the message`);
    need((await block.count()) === 1, `${await block.count()} blocks named 界面`);
    need((await block.getAttribute('aria-live')) === 'off', `the block's aria-live is ${await block.getAttribute('aria-live')}`);
    const want = { values: S.totals, headers: ['运单号', '航线', '收入', '成本', '毛利'], rows: S.rows };
    const first = await contents(block);
    need(same(first, want), `the surface shows ${JSON.stringify(first)} (want ${JSON.stringify(want)})`);
    ok('U2b', `dave's message drew one group 界面 (aria-live off) with one status line 界面已显示, amounts ${S.totals.join(' / ')} and the rows ${S.rows.map((r) => r[0]).join(', ')} under ${want.headers.join(' ')}, the data tool's; `
      + `the chunk was requested between the message and the surface`);

    // ------------------------------------------------------------------------------------------------ U2c
    STEP.id = 'U2c';
    await quiet();
    const before = requests.length;
    const grid = block.getByRole('table', { name: '运单明细' });
    await grid.getByRole('button', { name: '运单号' }).click();
    const byId = (await contents(block)).rows.map((r) => r[0]);
    need(same(byId, S.rows.map((r) => r[0]).sort()), `sorted by 运单号 the rows are ${byId}`);
    const pick = S.rows.find((r) => r[0] === byId[0]);
    await grid.getByRole('button', { name: pick[0], exact: true }).click();
    const detail = await block.getByRole('group', { name: /^明细：/ }).textContent();
    need(pick.every((v) => detail.includes(v)), `the detail of the selected row says ${detail}`);
    await block.getByRole('button', { name: /^切换成表格/ }).click();
    await block.getByRole('table', { name: '收入与成本' }).waitFor({ timeout: 10000 });
    await block.getByRole('button', { name: /^切换成图表/ }).click();
    await block.getByRole('group', { name: /^条形图：/ }).waitFor({ timeout: 10000 });
    await sleep(1500);
    need(requests.length === before, `the interactions made requests: ${requests.slice(before).map((r) => `${r.method} ${r.url}`).join(' ')}`);
    need(await block.getByRole('button', { name: '预览目标', exact: true }).isDisabled(), 'the button of an action is enabled');
    for (const role of ['slider', 'textbox', 'spinbutton', 'combobox', 'checkbox', 'radio', 'link']) need((await block.getByRole(role).count()) === 0, `the surface has a ${role}`);
    need((await block.locator('input, select, textarea, form, a, [contenteditable]').count()) === 0, 'the surface has an element that takes input or leads away');
    const target = await block.getByRole('group', { name: /^目标：/ }).textContent();
    need(target.includes(`目标：${S.targetPct}%`), `the target is shown as ${target}`);
    ok('U2c', `sorting by 运单号 (${byId.join(', ')}), selecting ${pick[0]} and turning the chart into a table and back made no request; 预览目标 is disabled, the target is read-only text 目标：${S.targetPct}%, and the block has no slider, field, select or link`);
    const held1 = await stored(page);

    // ------------------------------------------------------------------------------------------------ U2d
    STEP.id = 'U2d';
    await quiet();
    const reloadSeq = requests.length;
    await page.reload();
    await page.waitForSelector('.who', { timeout: 20000 });
    await nav(page, '对话').click();
    const item = page.locator('.chat-item').first();   // the latest conversation is this one
    await item.waitFor({ timeout: 20000 });
    await item.click();
    await page.locator('.turn.user', { hasText: S.label }).waitFor({ timeout: 20000 });
    await block.waitFor({ timeout: 30000 });
    await shown(block);
    const asOf = block.getByText(/^数据截至 /);
    await asOf.waitFor({ timeout: 10000 });
    const when = await asOf.textContent();
    need(/\d{1,2}:\d{2}/.test(when), `the restored surface says ${when}`);
    const again = await contents(block);
    need(same(again, want), `the restored surface shows ${JSON.stringify(again)} (want the same as before)`);
    await quiet();
    const replays = requests.slice(reloadSeq).filter((r) => /\/runs\/[^/]+\/events(\?|$)/.test(r.url));
    need(replays.length === 1 && replays[0].url.includes(`/runs/${encodeURIComponent(runId)}/events`) && replays[0].accept.includes('text/event-stream'), `event reads after the reload: ${JSON.stringify(replays)} (want one SSE read of ${runId})`);
    ok('U2d', `after a reload the conversation read the run's events once over SSE and drew the same amounts and rows, with "${when}"`);
    const held2 = await stored(page);
    await Promise.all(pending);
    for (const [name, text] of [['storage after the interactions', held1.text], ['storage after the reload', held2.text], ['the console', consoleSaid.join('\n')]]) {
      const found = S.secrets.filter((v) => text.includes(v));
      need(found.length === 0, `${name} holds data values: ${found.join(', ')}`);
    }

    // ------------------------------------------------------------------------------------------------ U2e
    STEP.id = 'U2e';
    await sw('tool');
    try {
      await send(page, S.message);
      const last = page.locator('.turn.assistant').last();
      await last.locator('.run-end').filter({ hasText: FAILURE }).waitFor({ timeout: 60000 });
      need((await last.getByRole('group', { name: '界面', exact: true }).count()) === 0, 'the failed turn has a surface block');
      need((await page.locator('.turn.assistant').count()) === 2 && (await block.count()) === 1, `turns ${await page.locator('.turn.assistant').count()}, blocks ${await block.count()} (want 2 and the first turn's 1)`);
      need(!(await last.textContent()).includes('UPSTREAM-U2'), 'the upstream\'s text is in the turn');
    } finally {
      await sw(null);
    }
    ok('U2e', `with the data tool failing, the second turn says "${FAILURE}" and has no surface block; the first turn keeps its own`);

    // ------------------------------------------------------------------------------------------------ U2f
    STEP.id = 'U2f';
    await nav(page, '收件箱').click();
    await page.getByRole('tab', { name: /^全部/ }).click();
    const mine = page.locator('ul.inbox li.item', { hasText: S.action });
    const done = mine.filter({ hasText: '生成了一个界面' });
    await done.first().waitFor({ timeout: 30000 });
    await mine.nth(1).waitFor({ timeout: 30000 });   // the failed run's item: the follower writes it when the run has ended
    need((await done.count()) === 1 && (await mine.count()) === 2, `inbox items of this action: ${await mine.count()}, with 生成了一个界面: ${await done.count()} (want 2 and 1)`);
    const inbox = await page.locator('ul.inbox').innerText();
    const found = [...S.secrets, '"components"', '@path', 'dataRequests'].filter((v) => inbox.includes(v));
    need(found.length === 0, `the inbox holds ${found.join(', ')}`);
    ok('U2f', 'the inbox item of the surface run says 生成了一个界面, and the inbox holds no data value and nothing of the graph');

    // ------------------------------------------------------------------------------------------------ the whole path
    STEP.id = 'U2';
    await Promise.all(pending);
    const leaked = S.secrets.filter((v) => consoleSaid.join('\n').includes(v));
    need(leaked.length === 0, `the console holds data values: ${leaked.join(', ')}`);
    need(csp.length === 0, `Content-Security-Policy complaints: ${csp.slice(0, 5).join(' | ')}`);
    // the collector is not blind after a reload: a violation made on purpose arrives
    await page.evaluate(() => { const i = document.createElement('img'); i.src = 'http://u2-canary.invalid/x.png'; document.body.appendChild(i); });
    for (let i = 0; i < 50 && !csp.some((c) => c.includes('securitypolicyviolation')); i++) await sleep(100);
    need(csp.some((c) => c.includes('securitypolicyviolation img-src')), `the violation made on purpose did not arrive: ${JSON.stringify(csp)}`);
    csp.length = 0;
  }, { prepare });
  const last = said.pop();
  console.log([...said, `${last}; over the whole path, the reload included, no Content-Security-Policy violation (one made on purpose at the end arrived), no data value in localStorage, sessionStorage, IndexedDB or the console; ${Math.round((Date.now() - t0) / 1000)} s`].join('\n'));
} catch (e) {
  console.error(`FAIL: PATH ${STEP.id} ${e.message}${csp.length ? ` (CSP: ${csp.slice(0, 3).join(' | ')})` : ''}`);
  console.error(`requests of assets and API: ${requests.filter((r) => /\/assets\/|\/events|invoke/.test(r.url)).map((r) => `${r.seq} ${r.method} ${new URL(r.url).pathname}`).join(' | ')}`);
  process.exitCode = 1;
} finally {
  await fetch(`${E.DATATOOL}/_test/config`, { method: 'POST', body: JSON.stringify({ fail: null, marker: null }) }).catch(() => {});
  await browser.close();
}
