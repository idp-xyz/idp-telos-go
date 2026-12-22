// PATH U1: the first browser path of the platform acceptance (KB5, idp-workspace D35 and D36). Chromium, driven by playwright-core, signs two members in through Keycloak (authorization code with PKCE, the
// shell's own flow) and uses the knowledge pages of the Workspace shell as they are, against the compose platform:
//   * dave, the manager of a department's base, sees 知识库管理; erin, who manages nothing, does not (both see 我的知识库);
//   * dave uploads a small Markdown file through the page (上传文件), opens its document page, reads a place (the text has a literal `<i>x</i>` that must stay text), and clicks 下载原件: it SAVES (a download
//     event, the page does not navigate);
//   * a conversation of each member has an answer with a knowledge source: 打开 on it lands on the outline entry of the document (the structured locator of idp-host 1.14.0), and its text is read;
//   * erin submits a report (报错) from that document page, and dave, the document's owner, sees it in his inbox under 知识库报错;
//   * no console message or `securitypolicyviolation` event says that a Content-Security-Policy refused something (in any page of the run).
// Read-mostly and quick (about a minute). On failure only: a screenshot of the page and the context's trace (Playwright trace zip) go to $U1_ARTIFACTS.
// Environment (deploy/compose/path_u1.sh sets it): WS_URL, DAVE_USER/DAVE_PASSWORD, ERIN_USER/ERIN_PASSWORD, UPLOAD_NAME, UPLOAD_TEXT, WORD (the word of the shared document), DOC_TITLE (its title),
// REPORT_TEXT, U1_ARTIFACTS, PLAYWRIGHT_CORE (the playwright-core package, idp-workspace/node_modules/playwright-core by default), CHROMIUM (a browser executable; else the headless shell of the local Playwright cache, else playwright-core's own).
import { E, fail, chromium, executable, csp, consoleErrors, nav, member } from './browser_lib.mjs';

// open the first conversation, and from its answer's knowledge source press 打开: the document page lands on an outline entry and reads it
async function openCitation(page, who) {
  await nav(page, '对话').click();
  const items = page.locator('.chat-item');
  await items.first().waitFor({ timeout: 20000 });
  // the member may have other conversations (earlier paths): the one of this path is the one that asked for the word; otherwise each conversation in turn until one's answer cites the document
  const mine = page.locator('.chat-item', { hasText: E.WORD });
  const count = await items.count();
  const order = (await mine.count()) > 0 ? [mine.first()] : Array.from({ length: count }, (_, k) => items.nth(k));
  for (const item of order) {
    await item.click();
    const open = page.getByRole('button', { name: '打开', exact: true }).first();
    try { await open.waitFor({ timeout: 15000 }); } catch { continue; }
    await open.click();
    const active = page.locator('nav[aria-label="大纲"] button.link.active');
    await active.waitFor({ timeout: 20000 });
    const text = await page.locator('pre.kb-text').first().textContent({ timeout: 20000 });
    if (!text.includes(E.WORD)) fail(`${who}: the place the citation opened does not hold ${E.WORD}: ${text.slice(0, 200)}`);
    return (await active.first().textContent()).trim();
  }
  return fail(`${who}: no conversation has an answer with a knowledge source to open (${count} conversations)`);
}

// H6 (idp-workspace D37): the member deletes the conversation of this path through the page: it leaves the list, the progress ends in the "deleted" notice, and no `idp.conversation-title/` key
// (the first question the older shell kept in localStorage as a title) is left in the browser
async function deleteConversation(page, who) {
  await nav(page, '对话').click();
  const item = page.locator('.chat-item', { hasText: E.WORD }).first();
  await item.waitFor({ timeout: 20000 });
  const before = await page.locator('.chat-item', { hasText: E.WORD }).count();
  await item.click();
  await page.getByRole('button', { name: '删除会话' }).click();
  await page.locator('.toast', { hasText: '会话已删除' }).waitFor({ timeout: 60000 });
  await page.waitForFunction((w) => ![...document.querySelectorAll('.chat-item')].some((e) => e.textContent.includes(w)), E.WORD, { timeout: 20000 });
  const keys = await page.evaluate(() => [...Object.keys(localStorage), ...Object.keys(sessionStorage)].filter((k) => k.startsWith('idp.conversation-title/')));
  if (keys.length) fail(`${who}: ${keys.length} idp.conversation-title/ key(s) are left in the browser after the deletion`);
  return before;
}

const browser = await chromium.launch({ ...(executable() ? { executablePath: executable() } : {}), args: ['--no-sandbox'] });
const t0 = Date.now();
let said = [];
try {
  // ---- erin: no 知识库管理; a citation opens at its place; she reports from the document page ----
  await member(browser, 'erin', E.ERIN_USER, E.ERIN_PASSWORD, async (page) => {
    if ((await nav(page, '知识库管理').count()) !== 0) fail('erin manages no base, and 知识库管理 is offered to her');
    if ((await nav(page, '我的知识库').count()) !== 1) fail('erin does not see 我的知识库');
    const entry = await openCitation(page, 'erin');
    await page.getByRole('button', { name: '报错', exact: true }).click();
    await page.locator('form.kb-report textarea').fill(E.REPORT_TEXT);
    await page.getByRole('button', { name: '提交报错' }).click();
    await page.locator('.toast', { hasText: '已报错' }).waitFor({ timeout: 20000 });
    await deleteConversation(page, 'erin');
    said.push(`erin: no 知识库管理, 我的知识库 offered; her citation 打开 landed on the outline entry "${entry}" and read it; the report was accepted; she deleted her conversation through the page (it left the list, 会话已删除, no idp.conversation-title/ key left in the browser)`);
  });

  // ---- dave: 知识库管理; upload, read a place with a literal <, download; a citation; the report in his inbox ----
  await member(browser, 'dave', E.DAVE_USER, E.DAVE_PASSWORD, async (page) => {
    if ((await nav(page, '知识库管理').count()) !== 1) fail('dave manages a base, and 知识库管理 is not offered to him');
    await nav(page, '我的知识库').click();
    await page.locator('input[aria-label="选择文件"]').setInputFiles({ name: E.UPLOAD_NAME, mimeType: 'text/markdown', buffer: Buffer.from(E.UPLOAD_TEXT, 'utf-8') });
    await page.locator('ul[aria-label="上传结果"] li.r-stored', { hasText: E.UPLOAD_NAME }).waitFor({ timeout: 60000 });
    await page.getByRole('button', { name: E.UPLOAD_NAME }).first().click({ timeout: 20000 });
    await page.locator('nav[aria-label="大纲"] button.link').first().click({ timeout: 20000 });
    const body = page.locator('pre.kb-text').first();
    const text = await body.textContent({ timeout: 20000 });
    if (!text.includes('<i>x</i>')) fail(`the literal <i>x</i> is not in the place's text: ${text.slice(0, 200)}`);
    if ((await page.locator('pre.kb-text i').count()) !== 0) fail('the literal <i> was rendered as an element');
    const url = page.url();
    const [download] = await Promise.all([page.waitForEvent('download', { timeout: 20000 }), page.getByRole('button', { name: '下载原件' }).click()]);
    // the Workspace names the saved file itself (idp-cmi stores the original as original-<id>.<ext>, the file's own name is not kept): a Markdown file keeps its extension
    if (!/^original-[0-9a-f-]+\.md$/.test(download.suggestedFilename())) fail(`the download is named ${download.suggestedFilename()}, want original-<id>.md`);
    if (page.url() !== url) fail(`the page navigated on 下载原件: ${url} -> ${page.url()}`);
    const saved = await download.createReadStream();
    let got = '';
    for await (const chunk of saved) got += chunk.toString('utf-8');
    if (got !== E.UPLOAD_TEXT) fail('the saved original is not the uploaded file');
    const entry = await (async () => { await page.getByRole('button', { name: '返回' }).first().click(); return openCitation(page, 'dave'); })();
    await nav(page, '收件箱').click();
    await page.getByText('知识库报错').first().waitFor({ timeout: 30000 });
    await page.getByText(E.REPORT_TEXT).first().waitFor({ timeout: 30000 });
    said.push(`dave: 知识库管理 offered; uploaded ${E.UPLOAD_NAME} through the page, read a place (the literal <i>x</i> stayed text), 下载原件 saved the exact file without navigating; his citation 打开 landed on "${entry}"; erin's report is in his inbox under 知识库报错`);
  });

  if (csp.length) fail(`Content-Security-Policy complaints: ${csp.slice(0, 5).join(' | ')}`);
  const notes = consoleErrors.filter((m) => !/favicon|Failed to load resource.*(401|404)/i.test(m));
  console.log(`${said.join('; ')}; no Content-Security-Policy violation in the console or as a securitypolicyviolation event (${consoleErrors.length} other console errors, ${notes.length} counted); ${Math.round((Date.now() - t0) / 1000)} s`);
} catch (e) {
  console.error(`FAIL: PATH U1 ${e.message}${csp.length ? ` (CSP: ${csp.slice(0, 3).join(' | ')})` : ''}`);
  process.exitCode = 1;
} finally {
  await browser.close();
}
