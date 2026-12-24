// Smoke test for design/prototype/index.html at desktop and phone widths:
// no page errors, no sideways scrolling, and the main click targets respond.
const path = require('path');
const { chromium } = require('playwright');

const file = 'file://' + path.resolve(__dirname, '..', 'design/prototype/index.html');
const views = ['console', 'schedule', 'spend', 'gate-1', 'gate-2', 'client-link', 'brief', 'feedback', 'rounds', 'replan', 'edit-ai'];
const sizes = [['desktop', { width: 1360, height: 900 }], ['phone', { width: 390, height: 844 }]];

(async () => {
  const browser = await chromium.launch();
  const failures = [];
  for (const [name, viewport] of sizes) {
    const page = await browser.newPage({ viewport });
    page.on('pageerror', e => failures.push(`${name}: page error: ${e.message}`));
    for (const view of views) {
      await page.goto(`${file}#${view}`);
      await page.waitForTimeout(150);
      const sideways = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
      if (sideways > 1) failures.push(`${name}: ${view} scrolls sideways by ${sideways}px`);
    }
    const expect = (label, actual, wanted) => { if (actual !== wanted) failures.push(`${name}: ${label}: got ${JSON.stringify(actual)}, expected ${JSON.stringify(wanted)}`); };
    await page.goto(`${file}#console`);
    await page.click('button.stat[data-act="problems"]');
    expect('problems list', await page.locator('.problems .srow').count(), 2);
    await page.click('a.stat[href="#schedule"]'); await page.waitForTimeout(100);
    expect('stat tile opens the schedule', await page.evaluate(() => location.hash), '#schedule');
    await page.click('.ev.post >> nth=0');
    expect('schedule event opens details', await page.evaluate(() => !document.getElementById('sheet').hidden), true);
    await page.keyboard.press('Escape');
    expect('Escape closes details', await page.evaluate(() => document.getElementById('sheet').hidden), true);
    await page.goto(`${file}#gate-1`);
    await page.click('.day[data-v="18"]'); await page.waitForTimeout(400);
    expect('calendar day opens its post', await page.locator('#c4 .details').count(), 1);
    await page.click('#c1 h3');
    expect('card click opens details', await page.locator('#c1 .details').count(), 1);
    await page.click('[data-act="approve"][data-id="2"]');
    expect('approve marks the card', await page.locator('#c2[data-state="approved"]').count(), 1);
    await page.goto(`${file}#spend`);
    await page.click('tbody tr.link >> nth=1'); await page.waitForTimeout(100);
    expect('spend row opens the client', await page.evaluate(() => location.hash), '#gate-2');
    await page.click('.tile.clickable[data-act="framenext"]');
    expect('carousel moves on', await page.locator('.frames .badge').innerText(), '2 / 4');
    await page.goto(`${file}#client-link`);
    await page.click('.tile.clickable[data-act="clwhy"] >> nth=0');
    expect('client link shows why', await page.locator('details[open]').count(), 1);
    if (name === 'phone') await page.click('#menuBtn');
    await page.click('button.create'); await page.waitForTimeout(100);
    expect('new campaign opens the brief', await page.evaluate(() => location.hash), '#brief');
    await page.click('[data-act="brread"]');
    expect('reading the brief lists fields with sources', await page.locator('.fields .src').count(), 9);
    await page.goto(`${file}#feedback`);
    await page.click('[data-act="fbread"]');
    expect('client feedback becomes per-post proposals', await page.locator('.fb').count(), 3);
    await page.goto(`${file}#rounds`);
    await page.click('[data-act="rdask"]');
    expect('a third round asks for an outcome', await page.locator('.opts .opt').count(), 4);
    await page.goto(`${file}#replan`);
    await page.click('[data-act="rpopen"]'); await page.click('[data-act="rpsave"]');
    expect('reopening the plan marks only the changed post', await page.locator('.plan li.stale').count(), 1);
    await page.goto(`${file}#edit-ai`);
    await page.click('[data-act="easugg"][data-v="1"]'); await page.click('#eaForm button[type=submit]');
    expect('Edit with AI proposes a typed change', await page.locator('.prop b').innerText(), 'Text and layout');
    await page.click('#asstBtn'); await page.click('#asstClip'); await page.click('#askForm button[type=submit]');
    expect('the assistant reads an attached brief', await page.locator('[data-act="asbrief"]').count(), 1);
    await page.close();
  }
  await browser.close();
  failures.forEach(f => console.log(f));
  console.log(`prototype smoke test: ${failures.length} failure(s)`);
  process.exit(failures.length ? 1 : 0);
})().catch(e => { console.error(e); process.exit(1); });
