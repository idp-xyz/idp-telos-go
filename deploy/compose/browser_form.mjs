// The page of PATH BR4 (idp-workspace ADR-0001 D110 to D117; docs/adr/browser-forms-design.md 5.2): bob is asked about a web form the agent has filled in. In a run that has read nothing internal he refuses it; in one that has searched the
// knowledge base he is asked about the same form, warned, and allows it. Run by deploy/compose/path_br4.sh with Chromium (playwright-core); the sign-in, the member's context and the card's two buttons are browser_lib.mjs. Prints
// `run <id> <thread>` for each and the lines `BR4a<TAB>what it proved`, `BR4b<TAB>...`; the first failure goes to stderr as FAIL: PATH BR4x, exit 1, with a screenshot and a trace in U1_ARTIFACTS, where the screenshots of both cards stay
// in any case. Environment: what browser_lib.mjs reads, BOB_USER, BOB_PASSWORD, and BROWSE_SPEC, the file browse_check.py br4-before wrote: the messages, and what each card has to show, word for word.
import { mkdirSync, readFileSync } from 'node:fs';
import path from 'node:path';
import { E, fail, chromium, executable, csp, consoleErrors, member, shown, spaced, ask, refuse } from './browser_lib.mjs';

const S = JSON.parse(readFileSync(E.BROWSE_SPEC, 'utf-8'));
const need = (cond, msg) => { if (!cond) fail(msg); };
const say = (v) => JSON.stringify(v);
let step = 'BR4a';

/** Red when the card leaves out, cuts or renames anything that is sent, says another origin of a value than the HOST's, shows another address than the one it goes to, or keeps to itself what the page adds: values bob would send unseen. */
async function common(card, want) {
  for (const [id, text] of [['form-host', S.host], ['form-address', S.address], ['form-page', S.page], ['form-preset', S.preset], ['form-warning', want.warning ?? null], ['form-repeat', null]]) {
    need((await shown(card, id)) === text, `the card has as ${id} ${say(await shown(card, id))} (want ${say(text)})`);
  }
  const fields = (await card.getByTestId('form-field').allInnerTexts()).map(spaced);
  need(say(fields) === say(want.fields), `the card lists ${say(fields)} (want ${say(want.fields)})`);
  await card.getByTestId('form-added').locator('summary').click();   // the one part of the card that is folded
  const added = await shown(card, 'form-added'), text = spaced(await card.innerText());
  for (const t of S.added) need(added.includes(t), `what the page adds is ${say(added)} (want ${say(t)} in it)`);
  for (const t of [want.count, ...S.text]) need(text.includes(t), `the card does not say ${say(t)}: ${say(text)}`);
  return fields;
}

const browser = await chromium.launch({ ...(executable() ? { executablePath: executable() } : {}), args: ['--no-sandbox'] });
try {
  mkdirSync(E.U1_ARTIFACTS, { recursive: true });
  const picture = (card, name) => card.screenshot({ path: path.join(E.U1_ARTIFACTS, name) });
  await member(browser, 'bob-br4', E.BOB_USER, E.BOB_PASSWORD, async (page) => {
    // Red, too, when it warns although nothing internal was read (it would soon be read past), or when 拒绝 does not refuse.
    await page.setViewportSize({ width: 1280, height: 2600 });   // the card scrolls inside the conversation, and a picture has only what is in sight: this window holds all of it
    let card = await ask(page, S.label, S.refuse.message);
    const plain = await common(card, S.refuse);
    await picture(card, 'br4-refuse.png');
    await refuse(page, card);
    console.log(`BR4a\tin Chromium, bob is shown the host ${S.host}, the address the form goes to and the page it is on, the ${plain.length} fields that are filled in, each with its value, what is really sent and who wrote it, the one that is blank, the box the page `
      + 'had ticked out of sight and the two values it adds, and no warning; he presses 拒绝');

    // Red, too, when the warning is missing, or 允许 does not let the run go on to the answer of the site.
    step = 'BR4b';
    card = await ask(page, S.label, S.allow.message);
    const read = await common(card, S.allow);
    await picture(card, 'br4-allow.png');
    await card.getByRole('button', { name: '允许' }).click();
    await page.locator('.answer .text', { hasText: S.allow.figure }).last().waitFor({ timeout: 90000 });
    need((await card.count()) === 0, 'the card is still there after bob allowed the call');
    console.log(`BR4b\tfor the same form after a knowledge search the card warns him ("${S.allow.warning}"), says of each value where it stands (${read.join('; ')}) and marks all but his own; after 允许 the answer has what the site says (${S.allow.figure})`);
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
