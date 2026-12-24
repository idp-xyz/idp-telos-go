// The page of PATH W1 (idp-workspace D121, D122): erin asks the agent whose tool wants her confirmation, says something to the run while it waits, confirms, and reads the answer; then she reloads the page. Run by
// deploy/compose/path_w1.sh with Chromium (playwright-core); the sign-in and the member's context are browser_lib.mjs, shared with PATH U1 and PATH U2. Prints `run <id> <thread>` and one line `W1g<TAB>what it proved`; the first
// failure goes to stderr as FAIL: PATH W1g, exit 1, with a screenshot and a trace in U1_ARTIFACTS.
// Environment: what browser_lib.mjs reads, ERIN_USER, ERIN_PASSWORD, and STEER_SPEC: a file {label (of the agent in the picker), message, mark (a word of the message, by which the conversation is found), words}.
import { readFileSync } from 'node:fs';
import { E, fail, chromium, executable, csp, consoleErrors, nav, member } from './browser_lib.mjs';

const S = JSON.parse(readFileSync(E.STEER_SPEC, 'utf-8'));
const need = (cond, msg) => { if (!cond) fail(msg); };
const say = (v) => JSON.stringify(v);

/** what the conversation shows, from top to bottom: [kind, text] of each question, interjection, tool card and answer */
const shown = (page) => page.locator('.turn.user .bubble, .said, .answer .text, .tool-head').evaluateAll((els) => els.map((e) =>
  e.matches('.said') ? ['said', e.querySelector('.bubble').textContent, e.querySelector('.said-fate span').textContent]
    : [e.matches('.tool-head') ? 'tool' : e.matches('.bubble') ? 'question' : 'answer', e.matches('.tool-head') ? '' : e.textContent.trim()]));

/** the conversation comes to show this and nothing else, within a while. Red when: the interjection is missing, twice, elsewhere (after the answer, before the tool card), or its fate is another. */
async function comes(page, want, what, seconds = 30) {
  let now;
  for (const t0 = Date.now(); Date.now() - t0 < seconds * 1000;) {
    now = await shown(page).catch((e) => String(e));
    if (say(now) === say(want)) return;
    await new Promise((r) => setTimeout(r, 200));
  }
  fail(`${what}: the conversation shows ${say(now)} (want ${say(want)})`);
}

const browser = await chromium.launch({ ...(executable() ? { executablePath: executable() } : {}), args: ['--no-sandbox'] });
try {
  await member(browser, 'erin-w1', E.ERIN_USER, E.ERIN_PASSWORD, async (page) => {
    await nav(page, '对话').click();
    const picker = page.getByRole('combobox', { name: '智能体' });
    await picker.waitFor({ timeout: 20000 });
    await picker.selectOption({ label: S.label });
    const box = page.getByRole('textbox', { name: '消息' });
    const send = page.getByRole('button', { name: '发送', exact: true });
    const steer = page.getByRole('button', { name: '插话', exact: true });
    await box.fill(S.message);
    const [asked] = await Promise.all([page.waitForResponse((r) => r.url().endsWith('/actions/invoke') && r.request().method() === 'POST', { timeout: 30000 }), send.click()]);
    need(asked.ok(), `the action was refused: HTTP ${asked.status()}`);
    const { id, threadId } = (await asked.json()).result;
    console.log(`run ${id} ${threadId}`);

    // Red when: the box is locked, or offers 发送 (a second question), while the run waits for the member.
    const approval = page.getByRole('group', { name: '需要你的确认' });
    await approval.waitFor({ timeout: 40000 });
    need(await box.isEditable(), 'the message box cannot be written in while the run waits for a confirmation');
    await box.fill(S.words);
    need((await steer.count()) === 1 && (await steer.isEnabled()) && (await send.count()) === 0, `while the run waits the buttons are 插话 ${await steer.count()}, 发送 ${await send.count()} (want 插话, enabled, and no 发送)`);
    const [told] = await Promise.all([page.waitForResponse((r) => r.request().method() === 'POST' && /\/messages$/.test(new URL(r.url()).pathname), { timeout: 30000 }), steer.click()]);
    need(told.status() === 202 && new URL(told.url()).pathname === `/v1/workspaces/us-ops/runs/${encodeURIComponent(id)}/messages`, `插话 asked ${new URL(told.url()).pathname}: HTTP ${told.status()} (want 202 of the run's messages)`);
    await comes(page, [['question', S.message], ['tool', ''], ['said', S.words, '等你处理完上面的确认后送达']], 'after 插话');
    need((await box.inputValue()) === '', 'the box still holds the words that were sent');
    need((await approval.count()) === 1, 'the confirmation is gone though nobody decided it');

    await approval.getByRole('button', { name: '允许' }).click();
    const final = [['question', S.message], ['tool', ''], ['said', S.words, '已送达'], ['answer', `Echo: ${S.words}`]];
    await comes(page, final, 'after 允许', 60);
    await send.waitFor({ timeout: 20000 });   // the run is over: the box asks a new question again
    need((await steer.count()) === 0, '插话 is still offered after the run');

    await page.reload();
    await nav(page, '对话').click();
    const mine = page.locator('.chat-item', { hasText: S.mark }).first();
    await mine.waitFor({ timeout: 20000 });
    await mine.click();
    await comes(page, final, 'after a reload');
  });
  need(csp.length === 0, `Content-Security-Policy complaints: ${csp.slice(0, 3).join(' | ')}`);
  const errors = consoleErrors.filter((t) => !/favicon|Failed to load resource/.test(t));   // erin's older conversations may be gone (their titles are asked for)
  need(errors.length === 0, `errors in the console: ${errors.slice(0, 3).join(' | ')}`);
  console.log('W1g\tin Chromium, erin writes to a run that waits for her confirmation: the box can be written in and its button is 插话; her words stand below the tool card with "等你处理完上面的确认后送达"; after 允许 they are "已送达", '
    + 'between the tool card and the answer to them, and in the same place after a reload; the page then offers 发送 again');
} catch (e) {
  console.error(`FAIL: PATH W1g ${e.message ?? e}`);
  process.exitCode = 1;
} finally {
  await browser.close();
}
