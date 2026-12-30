// The page of a client's selection in a real browser (3.2, orders 4-11): node try.mjs <page of the selection> [folder for screen pictures]
// Needs playwright (NODE_PATH) and a Chromium (CHROME, else the one playwright has). The page is opened as a file, with the network cut off.
import { createRequire } from 'node:module';
import { statSync } from 'node:fs';
import { pathToFileURL } from 'node:url';
import { join } from 'node:path';
const { chromium } = createRequire(process.env.NODE_PATH ? process.env.NODE_PATH + '/' : import.meta.url)('playwright');
const [file, shots] = process.argv.slice(2);
const address = pathToFileURL(file).href;
const browser = await chromium.launch({ executablePath: process.env.CHROME || undefined });
let failed = 0;
const check = (what, is, wanted) => { const ok = JSON.stringify(is) === JSON.stringify(wanted); failed += !ok; console.log(ok ? 'ok  ' : 'FAIL', what, ok ? '' : `is ${JSON.stringify(is)}, wanted ${JSON.stringify(wanted)}`); };
for (const [name, size, touch] of [['computer', { width: 1280, height: 860 }, false], ['phone', { width: 390, height: 780 }, true]]) {
  console.log(name);
  const context = await browser.newContext({ viewport: size, hasTouch: touch, isMobile: touch, deviceScaleFactor: touch ? 3 : 1, offline: true });
  await context.grantPermissions(['clipboard-read', 'clipboard-write']).catch(() => {});
  const page = await context.newPage(), asked = [], problems = [];
  page.on('request', request => { if (!request.url().startsWith('data:')) asked.push(request.url()); });
  page.on('console', message => { if (message.type() === 'error') problems.push(message.text()); });
  page.on('pageerror', error => problems.push(String(error)));
  if (touch) await (await context.newCDPSession(page)).send('Emulation.setCPUThrottlingRate', { rate: 6 });     // (about a phone of some years ago)
  let begun = Date.now();
  await page.goto(address);
  const opened = Date.now() - begun, count = await page.locator('figure').count();
  await page.waitForFunction(() => { const i = document.querySelector('figure img'); return i.complete && i.naturalWidth > 0; });
  console.log('     opened in', opened, 'ms, first picture after', Date.now() - begun, 'ms,', count, 'photos, page', (statSync(file).size / 1e6).toFixed(1), 'MB');
  check('the title is text, not markup', [await page.locator('h1 b').count(), (await page.locator('h1').textContent()).includes('<b>')], [0, true]);
  check('nothing chosen', await page.locator('#count').textContent(), `已選 0 / ${count}`);
  await page.locator('figure[data-n="3"] input').check();
  await page.locator('figure[data-n="12"] label').click();
  await page.locator('figure[data-n="5"] .see').click();
  check('the large view', [await page.locator('#big').isVisible(), await page.locator('#which').textContent()], [true, '5']);
  if (shots) await page.screenshot({ path: join(shots, `client_${name}_large.png`) });
  await page.keyboard.press(' '); await page.keyboard.press('ArrowRight'); await page.keyboard.press('ArrowRight');
  check('arrow keys go on', await page.locator('#which').textContent(), '7');
  await page.keyboard.press('Enter'); await page.keyboard.press('Enter'); await page.keyboard.press('Escape');
  check('Esc closes', await page.locator('#big').isVisible(), false);
  check('three chosen', await page.locator('#count').textContent(), `已選 3 / ${count}`);
  await page.locator('#copy').click();
  await page.waitForFunction(() => document.getElementById('told').textContent.length > 0);
  const text = await page.locator('#text').inputValue();
  check('the text', /^[A-Z]{5}: 3, 5, 12 \(3\)$/.test(text), true);
  console.log('     says', JSON.stringify(await page.locator('#told').textContent()));
  const board = await page.evaluate(() => navigator.clipboard ? navigator.clipboard.readText().catch(() => null) : null);
  if (board !== null) check('the clipboard has it', board, text);
  if (shots) { await page.evaluate(() => scrollTo(0, 0)); await page.screenshot({ path: join(shots, `client_${name}.png`) }); }
  await page.locator('#only').click();
  check('only the chosen ones', await page.locator('figure:visible').count(), 3);
  await page.close();
  const once_more = await context.newPage();
  await once_more.goto(address);
  check('the ticks are there after it was closed', await once_more.locator('#count').textContent(), `已選 3 / ${count}`);
  once_more.on('dialog', dialog => dialog.accept());
  await once_more.locator('#clear').click();
  check('all taken back', await once_more.locator('#count').textContent(), `已選 0 / ${count}`);
  begun = Date.now();
  for (let at = 0; at < 40; at++) await once_more.mouse.wheel(0, 900);
  await once_more.waitForTimeout(400);
  const memory = await once_more.evaluate(() => performance.memory ? performance.memory.usedJSHeapSize : 0);
  console.log('     scrolled through,', (memory / 1e6).toFixed(0), 'MB of script memory');
  check('wider than the screen', await once_more.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
  const elsewhere = asked.filter(url => !url.startsWith('file:'));
  check('asked of the network', elsewhere, []);
  check('errors of the page', problems, []);
  // What an injected script could do, if one ever got in: nothing.
  const blocked = await once_more.evaluate(async () => { const s = document.createElement('script'); s.textContent = 'window.gone = 1'; document.body.append(s); let sent = 'sent'; try { await fetch('https://example.com/'); } catch { sent = 'refused'; } return [window.gone === undefined, sent]; });
  check('a script that is not ours does not run, and nothing can be sent', blocked, [true, 'refused']);
  await context.close();
  const plain = await browser.newContext({ viewport: size, javaScriptEnabled: false }), without = await plain.newPage();
  await without.goto(address);
  check('without scripts: the pictures, the numbers, and what to do', [await without.locator('#plain').isVisible(), await without.locator('#bar').isVisible(), await without.locator('figure b').first().textContent()], [true, false, '1']);
  if (shots) await without.screenshot({ path: join(shots, `client_${name}_plain.png`) });
  await plain.close();
}
await browser.close();
console.log(failed ? `${failed} failed` : 'all as wanted');
process.exit(failed ? 1 : 0);
