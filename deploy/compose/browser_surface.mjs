// PATH U2: a surface in the member's conversation, and the refresh of its data (batches 8 and 9; idp-workspace D43 to D57; docs/adr/workspace-surface-rendering-design.md section 4, attack rows R6, R7, R12, R18, R19;
// surface-refresh-design.md section 3, rows F14 to F18). dave types the scripted component graph to the surface agent in the shell; the HOST reads the data from the data tool double and sends one a2ui-surface snapshot;
// the shell draws it, and asks the HOST for new data when dave presses a button for it.
//   U2a  signing in and opening the conversation view ask for no surface chunk; no script of that time holds the catalog id, the surface chunk does
//   U2b  the surface appears: group 界面 (aria-live off), one status line 界面已显示, the amounts and the table's rows are the data tool's, the chunk was asked for between the message and the surface
//   U2c  sorting, selecting a row, turning a chart into a table and moving the slider make no request; the slider is the one thing that takes input, 预览目标 is enabled and 复核 is not
//   U2d  after a reload the surface, never refreshed, is read again from the run's events (GET surface says 204, one SSE replay) and says 数据截至 a time
//   U2g  in a second conversation: the target set to 41 and applied: one request, its body byte for byte; new data and time; the sort, the row, the table and the focus are where they were
//   U2h  刷新 sends an empty set and keeps 41; 还原 sends a null and goes back
//   U2i  the data tool fails: the surface stays, and the member is told of when its data is
//   U2j  the app is uninstalled: the refresh is refused before the HOST, the surface stays; installed again, 预览目标 applies the slider
//   U2k  after a reload the refreshed surface comes from GET surface and from no replay; the one of the first conversation still comes from its events
//   U2e  the data tool fails in a run: the turn says the fixed words and has no surface
//   U2f  the inbox says the fixed words for the runs, tells the failed one in the conversation's words and not by its code, and holds nothing of the graph or the data
// Every request of the page while a surface is worked on is counted, and those about a surface are listed in the line of U2k.
// Over the whole path, the reload included: no Content-Security-Policy violation (collected on the Node side as it happens, and shown to work by one made on purpose at the end); no data value in
// localStorage, sessionStorage, IndexedDB or any console message. Each step prints `ID<TAB>what it proved` (path_u2.sh makes the PASS lines).
// Environment (path_u2.sh): WS_URL, DAVE_USER, DAVE_PASSWORD, U2_SPEC (the message, the app, the expected values), DATATOOL (the double's test controls), ADMIN_TOKEN and INSTALLATION (the workspace
// administrator, who takes the app away and puts it back), U1_ARTIFACTS, PLAYWRIGHT_CORE, CHROMIUM.
import { readFileSync } from 'node:fs';
import { E, fail, chromium, executable, csp, consoleErrors, nav, member } from './browser_lib.mjs';

const S = JSON.parse(readFileSync(E.U2_SPEC, 'utf-8'));
const CATALOG_PART = S.catalog.replace(/^https:\/\/[^/]+\//, '');   // as a bundler writes it, whatever it does with the rest of the address
const FAILURE = '这个界面的数据没能取到，请稍后再试';
const STEP = { id: 'U2' };
const need = (cond, msg) => { if (!cond) fail(msg); };
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
const said = [];
const ok = (id, text) => said.push(`${id}\t${text}`);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const requests = [];   // every request of the page, in order: { seq, url, method, accept, body, status }
const entryOf = new Map();
const listed = [];     // what the page asked about a surface, for the path's output
const scripts = [];    // { name, seq, holds } of every /assets/*.js
const pending = [];    // reads of response bodies and console arguments still under way
const consoleSaid = [];

function prepare(page) {
  page.on('request', (r) => {
    const entry = { seq: requests.length + 1, url: r.url(), method: r.method(), accept: r.headers().accept ?? '', body: r.postData() };
    requests.push(entry);
    entryOf.set(r, entry);
  });
  page.on('response', (res) => {
    const of = entryOf.get(res.request());
    if (of) of.status = res.status();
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

const runPath = (runId) => `/v1/workspaces/us-ops/runs/${encodeURIComponent(runId)}`;
const told = (list) => list.map((r) => `${r.method} ${new URL(r.url).pathname}${r.body ? ` ${r.body}` : ''} -> ${r.status}`).join(' | ') || 'none';
/** what the page asked, from request number `from` on, about the surface of a run and about its events */
const aboutRun = (from, runId) => {
  const mine = requests.slice(from).filter((r) => new URL(r.url).pathname.startsWith(`${runPath(runId)}/`));
  return { surface: mine.filter((r) => /\/surface(\/refresh)?$/.test(new URL(r.url).pathname)), events: mine.filter((r) => /\/events$/.test(new URL(r.url).pathname)) };
};
const failedLoads = () => consoleErrors.filter((t) => /Failed to load resource/.test(t)).length;

/** One press that asks for data: one request leaves the page and no other, the refresh of this run with this very body. Returns its status. */
async function press(page, button, runId, body) {
  await quiet(500);
  const from = requests.length;
  const [res] = await Promise.all([page.waitForResponse((r) => r.url().endsWith('/surface/refresh'), { timeout: 55000 }), button.click()]);
  await res.finished();
  await quiet(800);
  const made = requests.slice(from);
  need(made.length === 1 && made[0].method === 'POST' && new URL(made[0].url).pathname === `${runPath(runId)}/surface/refresh` && made[0].body === body, `the press made: ${told(made)} (want one POST of the refresh with ${body})`);
  listed.push(`POST refresh ${body} -> ${res.status()}`);
  return res.status();
}

const timeOf = async (block) => {
  const t = block.locator('.surface-asof time');
  await t.waitFor({ timeout: 20000 });
  return { iso: await t.getAttribute('datetime'), words: await t.textContent() };
};
const alerts = (block) => block.getByRole('alert').allTextContents();
const calls = async () => (await (await fetch(`${E.DATATOOL}/_test/calls`)).json()).length;

/** what the member sees of one surface: the amounts and the table of shipments */
async function contents(block) {
  const amounts = block.getByRole('group', { name: /^金额：/ });
  const values = await amounts.locator('.sf-value').allTextContents();
  const table = block.getByRole('table', { name: '运单明细' });
  const headers = await table.getByRole('columnheader').allTextContents();
  const rows = await table.locator('tbody tr').evaluateAll((trs) => trs.map((tr) => [...tr.cells].map((c) => c.textContent)));
  return { values, headers, rows };
}

/** the surface comes to show this, within a while */
async function shows(block, want, what) {
  let now;
  for (let i = 0; i < 100; i++) {
    now = await contents(block).catch(() => null);
    if (same(now, want)) return;
    await sleep(200);
  }
  fail(`${what}: the surface shows ${JSON.stringify(now)} (want ${JSON.stringify(want)})`);
}

/** a refresh that was answered: a newer time, and the status line that says it */
async function updated(block, before) {
  let now = await timeOf(block);
  for (let i = 0; i < 100 && now.iso === before.iso; i++) { await sleep(100); now = await timeOf(block); }
  need(new Date(now.iso) > new Date(before.iso), `数据截至 ${now.iso} is not newer than ${before.iso}`);
  const status = await block.getByRole('status').allTextContents();
  need(same(status, [`数据已更新，截至 ${now.words}`]), `the status lines are ${JSON.stringify(status)} (want 数据已更新，截至 ${now.words})`);
  need((await alerts(block)).length === 0, `after a refresh that worked the surface says ${await alerts(block)}`);
  return now;
}

async function shown(block) {
  await block.getByRole('status').filter({ hasText: /\S/ }).waitFor({ timeout: 60000 });
  const status = await block.getByRole('status').allTextContents();
  need(same(status, ['界面已显示']), `the block's status lines are ${JSON.stringify(status)} (want one: 界面已显示)`);
}

const slider = (block) => block.getByRole('slider', { name: `调整目标：${S.targetLabel}`, exact: true });
const button = (block, name) => block.getByRole('button', { name, exact: true });
const targetWords = (block) => block.getByRole('group', { name: `目标：${S.targetLabel}`, exact: true }).textContent();

/** what the member does on a surface without asking for data: sorts by 运单号, selects the first row, turns the chart into a table */
async function arrange(block) {
  const grid = block.getByRole('table', { name: '运单明细' });
  await grid.getByRole('button', { name: '运单号' }).click();
  await grid.getByRole('button', { name: BY_ID[0][0], exact: true }).click();
  await block.getByRole('button', { name: /^切换成表格/ }).click();
  await arranged(block, 'after the clicks');
}
const BY_ID = S.rows.slice().sort((a, b) => (a[0] < b[0] ? -1 : 1));
async function arranged(block, when) {
  const grid = block.getByRole('table', { name: '运单明细' });
  const ids = (await contents(block)).rows.map((r) => r[0]);
  need(same(ids, BY_ID.map((r) => r[0])), `${when}: sorted by 运单号 the rows are ${ids}`);
  need((await grid.getByRole('button', { name: BY_ID[0][0], exact: true }).getAttribute('aria-pressed')) === 'true', `${when}: ${BY_ID[0][0]} is not the selected row`);
  const detail = await block.getByRole('group', { name: /^明细：/ }).textContent();
  need(BY_ID[0].every((v) => detail.includes(v)), `${when}: the detail of the selected row says ${detail}`);
  need((await block.getByRole('table', { name: '收入与成本' }).count()) === 1, `${when}: the chart is not shown as a table`);
}
const wanted = (target, rows = S.rows) => ({ values: S.totals[target], headers: HEADERS, rows });
const HEADERS = ['运单号', '航线', '收入', '成本', '毛利'];

const admin = async (method, body, want) => {
  const r = await fetch(E.INSTALLATION, { method, headers: { Authorization: `Bearer ${E.ADMIN_TOKEN}`, 'Content-Type': 'application/json' }, body });
  need(r.status === want, `${method} of the app's installation: HTTP ${r.status} (want ${want})`);
};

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
    const want = wanted(S.target);
    const first = await contents(block);
    need(same(first, want), `the surface shows ${JSON.stringify(first)} (want ${JSON.stringify(want)})`);
    ok('U2b', `dave's message drew one group 界面 (aria-live off) with one status line 界面已显示, amounts ${S.totals[S.target].join(' / ')} and the rows ${S.rows.map((r) => r[0]).join(', ')} under ${want.headers.join(' ')}, the data tool's; `
      + `the chunk was requested between the message and the surface`);

    // ------------------------------------------------------------------------------------------------ U2c
    STEP.id = 'U2c';
    const again_ = button(block, '刷新');
    await again_.waitFor({ timeout: 20000 });   // offered when the run has ended
    await quiet();
    const before = requests.length;
    await arrange(block);
    await block.getByRole('button', { name: /^切换成图表/ }).click();
    await block.getByRole('group', { name: /^条形图：/ }).waitFor({ timeout: 10000 });
    const apply = button(block, `应用：${S.targetLabel}`);
    const undo = button(block, `还原：${S.targetLabel}`);
    need((await undo.count()) === 0, '还原 is offered although the member set nothing');
    need(await slider(block).inputValue() === `${S.target}` && await apply.isDisabled(), `the slider stands at ${await slider(block).inputValue()}, 应用 ${await apply.isDisabled() ? 'is' : 'is not'} disabled (want ${S.target} and disabled: nothing was set)`);
    need(same([await slider(block).getAttribute('min'), await slider(block).getAttribute('max')], ['0', '50']), 'the slider does not go from 0 to 50, the range the HOST gives');
    await slider(block).fill('35');
    await block.getByText(`当前数据按 ${S.target}%`, { exact: true }).waitFor({ timeout: 5000 });
    need((await targetWords(block)).includes('目标：35%') && await apply.isEnabled(), `with the slider at 35 the target is shown as ${await targetWords(block)}, 应用 enabled: ${await apply.isEnabled()}`);
    need(same((await contents(block)).values, want.values), 'moving the slider changed an amount');
    await slider(block).fill(`${S.target}`);
    need(await apply.isDisabled(), 'back at the value of the data, 应用 is still enabled');
    await sleep(1500);
    need(requests.length === before, `the interactions made requests: ${told(requests.slice(before))}`);
    need(await button(block, '预览目标').isEnabled(), '预览目标 is disabled although the HOST offers an input');
    need(await button(block, '复核').isDisabled(), '复核, whose action does not exist yet, is enabled');
    for (const role of ['textbox', 'spinbutton', 'combobox', 'checkbox', 'radio', 'link']) need((await block.getByRole(role).count()) === 0, `the surface has a ${role}`);
    need((await block.locator('input').count()) === 1 && (await block.locator('select, textarea, form, a, [contenteditable]').count()) === 0, 'the surface has an element, other than the slider, that takes input or leads away');
    ok('U2c', `sorting by 运单号 (${BY_ID.map((r) => r[0]).join(', ')}), selecting ${BY_ID[0][0]}, turning the chart into a table and back, and moving the slider to 35 (当前数据按 ${S.target}%) and back made no request; the slider, 0 to 50, is the only element `
      + 'that takes input, 预览目标 is enabled because the HOST offers the input, 复核 is disabled');
    const held1 = await stored(page);

    // ------------------------------------------------------------------------------------------------ U2d
    STEP.id = 'U2d';
    await quiet();
    let from = requests.length;
    let loads = failedLoads();
    const open = async (n) => {
      const item = page.locator('.chat-item').nth(n);   // the latest conversation is the first
      await item.waitFor({ timeout: 20000 });
      await item.click();
      await page.locator('.turn.user', { hasText: S.label }).first().waitFor({ timeout: 20000 });
      await block.waitFor({ timeout: 30000 });
    };
    const reload = async () => {
      await page.reload();
      await page.waitForSelector('.who', { timeout: 20000 });
      await nav(page, '对话').click();
    };
    /** the surface of a run that was never refreshed is read from its events: GET surface answers 204, and no request fails */
    const fromEvents = (id, since, failed) => {
      const asked = aboutRun(since, id);
      need(asked.surface.length === 1 && asked.surface[0].method === 'GET' && asked.surface[0].status === 204, `reads of the surface of ${id}: ${told(asked.surface)} (want one GET answered 204)`);
      need(asked.events.length === 1 && asked.events[0].accept.includes('text/event-stream'), `reads of the events of ${id}: ${told(asked.events)} (want one, over SSE)`);
      need(failedLoads() === failed, `the console says that a request failed: ${consoleErrors.slice(-3).join(' | ')}`);
      listed.push('GET surface -> 204', 'GET events (SSE)');
    };
    await reload();
    await open(0);
    await shown(block);
    const first_ = await timeOf(block);
    const when = await block.getByText(/^数据截至 /).textContent();
    need(/\d{1,2}:\d{2}/.test(when), `the restored surface says ${when}`);
    await shows(block, want, 'after a reload');
    await quiet();
    fromEvents(runId, from, loads);
    ok('U2d', `after a reload the conversation asked for the last refresh (204: there was none, and no failed request in the console), read the run's events once over SSE and drew the same amounts and rows, with "${when}"`);

    // ------------------------------------------------------------------------------------------------ U2g
    STEP.id = 'U2g';
    await page.getByRole('button', { name: '＋ 新对话' }).click();
    await picker.selectOption({ label: `${S.app} · ${S.action}` });
    const run2 = await send(page, S.message);
    await block.waitFor({ timeout: 60000 });
    await shown(block);
    await again_.waitFor({ timeout: 20000 });
    await arrange(block);
    let time = await timeOf(block);
    const N = S.newTarget;
    await slider(block).fill(`${N}`);
    need(await press(page, apply, run2, `{"set":{"/targetPct":${N}}}`) === 200, 'applying the target was refused');
    time = await updated(block, time);
    await shows(block, wanted(N, BY_ID), `the target ${N} applied`);
    need((await targetWords(block)).includes(`目标：${N}%`) && await slider(block).inputValue() === `${N}` && await apply.isDisabled(), `after 应用 the target is shown as ${await targetWords(block)}, the slider stands at ${await slider(block).inputValue()}`);
    await arranged(block, 'after 应用');
    const focus = () => page.evaluate(() => document.activeElement?.getAttribute('aria-label') ?? document.activeElement?.tagName);
    need(await focus() === `应用：${S.targetLabel}`, `after 应用 the focus is on ${await focus()}`);
    ok('U2g', `in a second conversation dave set the slider to ${N} and pressed 应用: one request left the page, the refresh with the body {"set":{"/targetPct":${N}}}; the surface shows 目标：${N}% and the amounts the data tool gives for it `
      + `(${S.totals[N].slice(3).join(' / ')}), the status line says 数据已更新，截至 a newer time, and the sort, the selected row, the chart shown as a table and the focus are where they were`);

    // ------------------------------------------------------------------------------------------------ U2h
    STEP.id = 'U2h';
    need(await press(page, again_, run2, '{"set":{}}') === 200, 'the plain refresh was refused');
    time = await updated(block, time);
    await shows(block, wanted(N, BY_ID), 'a plain refresh');
    need((await undo.count()) === 1, `${await undo.count()} controls named 还原：${S.targetLabel} (want one, to take back what the member set)`);
    need(await press(page, undo, run2, '{"set":{"/targetPct":null}}') === 200, '还原 was refused');
    time = await updated(block, time);
    await shows(block, wanted(S.target, BY_ID), '还原');
    need((await targetWords(block)).includes(`目标：${S.target}%`), `after 还原 the target is shown as ${await targetWords(block)}`);
    need((await undo.count()) === 0, '还原 is still offered when nothing the member set is in the data');
    await arranged(block, 'after 还原');
    need(await focus() === `调整目标：${S.targetLabel}`, `after 还原, which goes, the focus is on ${await focus()} (want its slider)`);
    ok('U2h', `刷新 sent {"set":{}} and the target stayed ${N}; 还原 sent {"set":{"/targetPct":null}} and the target and its amounts went back to ${S.target}; each with a newer time`);

    // ------------------------------------------------------------------------------------------------ U2i
    STEP.id = 'U2i';
    /** a refresh that did not work: what stood stands, with its time, and one line says why */
    const stays = async (words, what) => {
      await block.getByRole('alert').waitFor({ timeout: 10000 });
      need(same(await alerts(block), [words]), `${what}: the surface says ${JSON.stringify(await alerts(block))} (want ${words})`);
      await shows(block, wanted(S.target, BY_ID), what);
      await arranged(block, what);
      need((await timeOf(block)).iso === time.iso, `${what}: 数据截至 changed`);
      need(await again_.isEnabled(), `${what}: 刷新 cannot be pressed again`);
    };
    await sw('tool');
    try {
      const status = await press(page, again_, run2, '{"set":{}}');
      need(status === 502, `with the data tool failing the refresh answered ${status} (want 502)`);
      await stays(`刷新失败，显示的仍是 ${time.words} 的数据`, 'the data tool fails');
      need(!(await block.textContent()).includes('UPSTREAM-U2'), 'the upstream\'s text is in the surface');
    } finally {
      await sw(null);
    }
    ok('U2i', `with the data tool failing, the surface, its amounts, its arrangement and its time stayed, the alert says "刷新失败，显示的仍是 ${time.words} 的数据", and 刷新 can be pressed again`);

    // ------------------------------------------------------------------------------------------------ U2j
    STEP.id = 'U2j';
    const asked = await calls();
    await admin('DELETE', undefined, 204);
    let refusedWith;
    try {
      refusedWith = await press(page, again_, run2, '{"set":{}}');
      need([403, 404, 409].includes(refusedWith), `with the app uninstalled the refresh answered ${refusedWith}`);
      await stays('你已不能通过这个应用刷新数据', 'the app is uninstalled');
      need((await calls()) === asked, 'the data tool was called through an app that is not installed');
    } finally {
      await admin('PUT', '{"version":"1.0.0"}', 201);
    }
    await slider(block).fill(`${N}`);
    need(await press(page, button(block, '预览目标'), run2, `{"set":{"/targetPct":${N}}}`) === 200, 'with the app installed again the refresh was refused');
    time = await updated(block, time);
    await shows(block, wanted(N, BY_ID), '预览目标');
    need((await calls()) === asked + 1, `预览目标 made ${(await calls()) - asked} calls of the data tool (want 1)`);
    ok('U2j', `with the app uninstalled the refresh answered ${refusedWith}, the surface stayed and says 你已不能通过这个应用刷新数据, and the data tool was not called; installed again, 预览目标 applied the slider's ${N}`);

    // ------------------------------------------------------------------------------------------------ U2k
    STEP.id = 'U2k';
    await quiet();
    from = requests.length;
    loads = failedLoads();
    need(loads >= 2, `the console told of ${loads} failed requests although the 502 of U2i and the refusal of U2j were two: the check that a 204 is no failure would see nothing`);
    await reload();
    await open(0);
    await shown(block);
    await shows(block, wanted(N), 'the refreshed surface after a reload');
    need((await timeOf(block)).iso === time.iso, `the restored surface is of ${(await timeOf(block)).iso} (want the last refresh, ${time.iso})`);
    need(await slider(block).inputValue() === `${N}` && await again_.isEnabled(), 'the restored surface cannot be refreshed');
    await quiet();
    const second = aboutRun(from, run2);
    need(second.surface.length === 1 && second.surface[0].method === 'GET' && second.surface[0].status === 200 && second.events.length === 0, `reads of ${run2} after the reload: ${told([...second.surface, ...second.events])} (want one GET of the surface and no events)`);
    listed.push('GET surface -> 200');
    from = requests.length;
    await open(1);
    await shows(block, want, 'the surface that was never refreshed');
    need((await timeOf(block)).iso === first_.iso, 'the surface that was never refreshed has another time than before');
    await quiet();
    fromEvents(runId, from, loads);
    const held2 = await stored(page);
    await Promise.all(pending);
    for (const [name, text] of [['storage after the interactions', held1.text], ['storage after the refreshes and the reloads', held2.text], ['the console', consoleSaid.join('\n')]]) {
      const found = S.secrets.filter((v) => text.includes(v));
      need(found.length === 0, `${name} holds data values: ${found.join(', ')}`);
    }
    ok('U2k', `after a reload the refreshed surface came from one GET of the surface, with ${N}% and the time of the last refresh, and from no replay of its run; the first conversation's, never refreshed, came from its events. `
      + `All the page asked about surfaces, in order: ${listed.join('; ')}`);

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
    await mine.nth(2).waitFor({ timeout: 30000 });   // the failed run's item: the follower writes it when the run has ended
    need((await done.count()) === 2 && (await mine.count()) === 3, `inbox items of this action: ${await mine.count()}, with 生成了一个界面: ${await done.count()} (want 3 and 2: a refresh leaves none)`);
    // the failed run's item is told in the member's words, those of the conversation (idp-workspace D68): the follower's summary is the code and English
    const failed = mine.filter({ hasText: FAILURE });
    await failed.first().waitFor({ timeout: 30000 });
    need((await failed.count()) === 1 && (await failed.first().locator('.state').innerText()) === '失败', `inbox items of this action that say "${FAILURE}": ${await failed.count()} (want 1, marked 失败)`);
    const inbox = await page.locator('ul.inbox').innerText();
    const found = [...S.secrets, '"components"', '@path', 'dataRequests', 'surface.fetch_failed', 'could not be loaded'].filter((v) => inbox.includes(v));
    need(found.length === 0, `the inbox holds ${found.join(', ')}`);
    ok('U2f', `the inbox items of the two surface runs say 生成了一个界面, the failed run's says "${FAILURE}" and neither its code nor the follower's English, the refreshes left none, and the inbox holds no data value and nothing of the graph`);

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
  console.error(`requests of assets and API: ${requests.filter((r) => /\/assets\/|\/events|\/surface|invoke/.test(r.url)).map((r) => `${r.seq} ${r.method} ${new URL(r.url).pathname}`).join(' | ')}`);
  process.exitCode = 1;
} finally {
  await fetch(`${E.DATATOOL}/_test/config`, { method: 'POST', body: JSON.stringify({ fail: null, marker: null }) }).catch(() => {});
  await browser.close();
}
