// Parses every Mermaid diagram in the docs with the mermaid library in headless Chromium.
const fs = require('fs');
const path = require('path');
const { chromium } = require('playwright');

const root = path.resolve(__dirname, '..');
function mdFiles(dir) {
  return fs.readdirSync(dir, { withFileTypes: true }).flatMap(e => {
    const p = path.join(dir, e.name);
    return e.isDirectory() ? mdFiles(p) : (e.name.endsWith('.md') ? [p] : []);
  });
}

(async () => {
  const rootDocs = fs.readdirSync(root).filter(n => n.endsWith('.md')).map(n => path.join(root, n));
  const files = [...rootDocs, ...mdFiles(path.join(root, 'docs')), ...mdFiles(path.join(root, 'design'))];
  const diagrams = [];
  for (const f of files) {
    const text = fs.readFileSync(f, 'utf8');
    for (const m of text.matchAll(/```mermaid\n([\s\S]*?)```/g)) diagrams.push({ file: path.relative(root, f), src: m[1] });
  }
  const browser = await chromium.launch();
  const page = await browser.newPage();
  await page.setContent('<html><body></body></html>');
  await page.addScriptTag({ path: require.resolve('mermaid/dist/mermaid.min.js') });
  let bad = 0;
  for (const d of diagrams) {
    const err = await page.evaluate(async src => { try { await mermaid.parse(src); return null; } catch (e) { return String(e.message || e).split('\n')[0]; } }, d.src);
    if (err) { bad++; console.log(`${d.file}: ${err}`); }
  }
  await browser.close();
  console.log(`parsed ${diagrams.length} Mermaid diagrams: ${bad} error(s)`);
  process.exit(bad ? 1 : 0);
})().catch(e => { console.error(e); process.exit(1); });
