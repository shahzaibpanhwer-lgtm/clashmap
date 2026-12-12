// Renders docs/architecture/architecture.html to docs/architecture.png.
//   node scripts/render-architecture.cjs
const path = require('path');
const { chromium } = require('playwright');

(async () => {
  const b = await chromium.launch();
  const p = await b.newPage({ viewport: { width: 1600, height: 1000 }, deviceScaleFactor: 2 });
  await p.goto('file://' + path.join(__dirname, '..', 'docs', 'architecture', 'architecture.html'), { waitUntil: 'networkidle' });
  await p.evaluate(() => document.fonts.ready);
  await p.screenshot({ path: path.join(__dirname, '..', 'docs', 'architecture.png') });
  await b.close();
  console.log('wrote docs/architecture.png');
})();
