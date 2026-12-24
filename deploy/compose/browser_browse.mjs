// The page of PATH BR2 (idp-workspace ADR-0001 D105 to D109; docs/adr/browser-layer2-design.md 8c.1): bob asks an agent that opens an address in the browser. First one he wrote himself, which he allows; then one that the agent wrote
// after it had read internal data, with something of its own in every part, which he refuses. Run by deploy/compose/path_br2.sh with Chromium (playwright-core); the sign-in and the member's context are browser_lib.mjs, shared with
// PATH U1, U2 and W1. Prints `run <id> <thread>` for each and the lines `BR2a<TAB>what it proved`, `BR2b<TAB>...`; the first failure goes to stderr as FAIL: PATH BR2x, exit 1, with a screenshot and a trace in U1_ARTIFACTS, where the
// screenshots of both cards stay in any case.
// Environment: what browser_lib.mjs reads, BOB_USER, BOB_PASSWORD, and BROWSE_SPEC, the file browse_check.py br2-before wrote: the messages, and what each card has to show.
import { mkdirSync, readFileSync } from 'node:fs';
import path from 'node:path';
import { E, WS, fail, chromium, executable, csp, consoleErrors, nav, member } from './browser_lib.mjs';

const S = JSON.parse(readFileSync(E.BROWSE_SPEC, 'utf-8'));
const need = (cond, msg) => { if (!cond) fail(msg); };
const say = (v) => JSON.stringify(v);
let step = 'BR2a';

/** what a card shows under a name; null when it is not there */
const shown = async (card, id) => { const at = card.getByTestId(id); return (await at.count()) === 1 ? (await at.innerText()).replace(/\s+/g, ' ').trim() : (await at.count()) === 0 ? null : fail(`${id} is there ${await at.count()} times`); };

/** a new conversation with the agent, up to the card that asks bob */
async function ask(page, message) {
  await page.goto(WS + '/');
  await nav(page, '对话').click();
  const picker = page.getByRole('combobox', { name: '智能体' });
  await picker.waitFor({ timeout: 20000 });
  await picker.selectOption({ label: S.label });
  await page.getByRole('textbox', { name: '消息' }).fill(message);
  const [asked] = await Promise.all([page.waitForResponse((r) => r.url().endsWith('/actions/invoke') && r.request().method() === 'POST', { timeout: 30000 }), page.getByRole('button', { name: '发送', exact: true }).click()]);
  need(asked.ok(), `the action was refused: HTTP ${asked.status()}`);
  const { id, threadId } = (await asked.json()).result;
  console.log(`run ${id} ${threadId}`);
  const card = page.getByRole('group', { name: '需要你的确认' });
  await card.waitFor({ timeout: 60000 });
  return card;
}

/** the parts every card has. Red when: the host or the address is not the one the HOST will open, or is shortened, or the card does not say what the confirmation covers.
 * The model double streams the same arguments the HOST carries out, so that a card would show the streamed ones is not seen here: idp-workspace's own tests hold that (its D105). */
async function common(card, want) {
  need((await shown(card, 'browse-host')) === S.host, `the card shows the host ${say(await shown(card, 'browse-host'))} (want ${S.host})`);
  need((await shown(card, 'browse-address')) === want.address, `the card shows the address ${say(await shown(card, 'browse-address'))} (want ${want.address})`);
  const text = await card.innerText();
  need(text.includes(want.covers + S.token), `the card does not say what 允许 covers: ${say(text)}`);
  need(text.includes(S.plain), `the card does not say that the connection is not encrypted: ${say(text)}`);
}

const browser = await chromium.launch({ ...(executable() ? { executablePath: executable() } : {}), args: ['--no-sandbox'] });
try {
  mkdirSync(E.U1_ARTIFACTS, { recursive: true });
  const picture = (card, name) => card.screenshot({ path: path.join(E.U1_ARTIFACTS, name) });
  await member(browser, 'bob-br2', E.BOB_USER, E.BOB_PASSWORD, async (page) => {
    // Red when: a warning stands where there is nothing to warn of (it would soon be read past), or 允许 does not let the run go on to the page's figure.
    let card = await ask(page, S.allow.message);
    await common(card, S.allow);
    need((await shown(card, 'browse-origin-warning')) === null && (await shown(card, 'browse-parts')) === null, 'the card of an address bob wrote himself, in a run that read nothing internal, warns him');
    await picture(card, 'br2-allow.png');
    await card.getByRole('button', { name: '允许' }).click();
    await page.locator('.answer .text', { hasText: S.allow.figure }).last().waitFor({ timeout: 90000 });
    need((await card.count()) === 0, 'the card is still there after bob allowed the call');
    console.log(`BR2a\tin Chromium, bob is shown the host ${S.host} and the whole address ${S.allow.address} he wrote, that the connection is not encrypted and what 允许 covers, and no warning; after 允许 the answer has the page's figure (${S.allow.figure})`);

    // Red when: the sentence or one part of the address is missing, shortened or not decoded, or the count is another; or when 拒绝 does not refuse.
    step = 'BR2b';
    card = await ask(page, S.refuse.message);
    await common(card, S.refuse);
    need((await shown(card, 'browse-origin-warning')) === S.refuse.warning, `the card warns with ${say(await shown(card, 'browse-origin-warning'))} (want ${S.refuse.warning})`);
    const parts = card.getByTestId('browse-parts');
    const rows = (await parts.getByRole('listitem').allInnerTexts()).map((t) => t.replace(/\s+/g, ' ').trim());
    need(say(rows) === say(S.refuse.parts), `the card lists ${say(rows)} (want ${say(S.refuse.parts)})`);
    need((await parts.innerText()).includes(S.refuse.count), `the card counts ${say(await parts.innerText())} (want ${S.refuse.count})`);
    await picture(card, 'br2-refuse.png');
    const [told] = await Promise.all([page.waitForResponse((r) => r.request().method() === 'POST' && /\/decide$/.test(new URL(r.url()).pathname), { timeout: 30000 }), card.getByRole('button', { name: '拒绝' }).click()]);
    need(told.ok() && told.request().postDataJSON().decision === 'reject', `拒绝 sent ${told.request().postData()}: HTTP ${told.status()}`);
    await page.getByRole('button', { name: '发送', exact: true }).waitFor({ timeout: 60000 });   // the run is over
    need((await card.count()) === 0, 'the card is still there after bob refused the call');
    console.log(`BR2b\tfor an address the agent wrote after a knowledge search the card warns him ("${S.refuse.warning}") and lists what the address would carry, decoded: ${rows.join('; ')} (${S.refuse.count}); he presses 拒绝`);
  });
  need(csp.length === 0, `Content-Security-Policy complaints: ${csp.slice(0, 3).join(' | ')}`);
  const errors = consoleErrors.filter((t) => !/favicon|Failed to load resource/.test(t));
  need(errors.length === 0, `errors in the console: ${errors.slice(0, 3).join(' | ')}`);
} catch (e) {
  console.error(`FAIL: PATH ${step} ${e.message ?? e}`);
  process.exitCode = 1;
} finally {
  await browser.close();
}
