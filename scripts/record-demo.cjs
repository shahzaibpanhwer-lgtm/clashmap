// Records the ClashMap demo video (about 2 minutes, captions burned in).
//
//   APP_URL=http://localhost:5173/ SITE_LABEL=my-project.web.app node scripts/record-demo.cjs out/
//   ffmpeg -i out/*.webm -vf "scale=1920:1080:flags=lanczos,fps=30" -c:v libx264 -crf 20 \
//     -pix_fmt yuv420p -movflags +faststart -an clashmap-demo.mp4
//
// Needs Playwright with Chromium, a backend with the gold sample's recorded run
// (REPLAY_SECONDS=16 gives a watchable replay), and a working Gemini setup for
// the live "Ask the sources" step. Captions describe the gold replay: re-check
// them if that recording changes.
const { chromium } = require('playwright');
const OUT = process.argv[2];
const W = 1440, H = 810;
const APP = process.env.APP_URL || 'http://localhost:5173/';
const SITE = process.env.SITE_LABEL || '[your-project].web.app';

const overlay = `
(() => {
  const ready = () => {
    if (document.getElementById('__cap')) return;
    const st = document.createElement('style');
    st.textContent = \`
      #__cap{position:fixed;left:50%;bottom:28px;transform:translateX(-50%);max-width:1100px;padding:14px 26px;border-radius:14px;
        background:rgba(16,20,24,.88);color:#F4F5F7;font:600 22px/1.35 Manrope,system-ui,sans-serif;text-align:center;z-index:2147483647;
        opacity:0;transition:opacity .35s ease;pointer-events:none;box-shadow:0 8px 30px rgba(0,0,0,.25)}
      #__cap.on{opacity:1}
      #__cap b{color:#5CC6BF}
      #__cur{position:fixed;width:22px;height:22px;margin:-11px 0 0 -11px;border-radius:50%;background:rgba(11,110,114,.35);
        border:2px solid #0B6E72;z-index:2147483646;pointer-events:none;left:-50px;top:-50px;transition:transform .15s}
      #__cur.down{transform:scale(.7)}\`;
    document.head.appendChild(st);
    const c = document.createElement('div'); c.id='__cap'; document.body.appendChild(c);
    const k = document.createElement('div'); k.id='__cur'; document.body.appendChild(k);
    addEventListener('mousemove', e => { k.style.left=e.clientX+'px'; k.style.top=e.clientY+'px'; }, true);
    addEventListener('mousedown', () => k.classList.add('down'), true);
    addEventListener('mouseup', () => k.classList.remove('down'), true);
    window.__cap = (html) => { if (!html) { c.classList.remove('on'); return; } c.innerHTML = html; c.classList.add('on'); };
  };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', ready); else ready();
})();`;

function card(inner, dark = true) {
  return `<!doctype html><html><head><link rel="preconnect" href="https://fonts.gstatic.com">
<link href="https://fonts.googleapis.com/css2?family=Manrope:wght@400;600;700;800&display=swap" rel="stylesheet">
<style>html,body{margin:0;height:100%}body{display:flex;flex-direction:column;justify-content:center;padding:0 110px;box-sizing:border-box;
background:${dark ? '#101418' : '#FBFBF9'};color:${dark ? '#F4F5F7' : '#101418'};font-family:Manrope,system-ui,sans-serif}
.e{font-size:18px;font-weight:700;letter-spacing:3px;color:${dark ? '#5CC6BF' : '#0B6E72'};margin:0 0 18px}
h1{font-size:76px;font-weight:800;letter-spacing:-3px;margin:0;line-height:1}
h2{font-size:46px;font-weight:800;letter-spacing:-1.5px;margin:0;line-height:1.12;max-width:1150px}
p.l{font-size:24px;line-height:1.45;color:${dark ? '#B8C4CC' : '#4A5560'};margin:26px 0 0;max-width:1100px}
.g{display:grid;gap:18px;margin-top:40px}
.s{border-top:3px solid #5CC6BF;padding-top:14px}.s .n{font-size:64px;font-weight:800;letter-spacing:-2px;margin:0}.s .t{font-size:18px;color:#B8C4CC;margin:6px 0 0}
.v{background:#1B2228;border:2px solid #2B353D;border-radius:16px;padding:20px 22px}.v.k{border-color:#5CC6BF}
.v h3{margin:0;font-size:24px}.v p{margin:6px 0 0;font-size:17px;color:#B8C4CC;line-height:1.35}
.rise{animation:r .7s cubic-bezier(.16,1,.3,1) both;animation-delay:calc(var(--i,0)*140ms)}@keyframes r{from{opacity:0;transform:translateY(24px)}}
</style></head><body>${inner}</body></html>`;
}

(async () => {
  const b = await chromium.launch();
  const ctx = await b.newContext({ viewport: { width: W, height: H }, deviceScaleFactor: 1, recordVideo: { dir: OUT, size: { width: W, height: H } } });
  await ctx.addInitScript(overlay);
  const p = await ctx.newPage();
  const errors = [];
  p.on('pageerror', e => errors.push(e.message));
  p.on('console', m => { if (m.type() === 'error') errors.push(m.text()); });
  const t0 = Date.now();
  const mark = (s) => console.log(((Date.now() - t0) / 1000).toFixed(1), s);
  const cap = (h) => p.evaluate(h => window.__cap && window.__cap(h), h);
  const wait = (ms) => p.waitForTimeout(ms);
  async function moveTo(loc) {
    await loc.scrollIntoViewIfNeeded();
    const bb = await loc.boundingBox();
    await p.mouse.move(bb.x + bb.width / 2, bb.y + bb.height / 2, { steps: 30 });
    await wait(250);
  }
  async function click(loc) { await moveTo(loc); await loc.click(); }

  // 1. title
  mark('title');
  await p.setContent(card(`<p class="e rise">BUILDERSPACE 2026 · PS-04</p><h1 class="rise" style="--i:1">ClashMap</h1>
<h2 class="rise" style="--i:2;margin-top:28px">Upload the reports. See exactly where they disagree.</h2>
<p class="l rise" style="--i:3">Six Gemini agents read your sources, find the contradictions, and a verifier re-checks every one before you see it.</p>`), { waitUntil: 'networkidle' });
  await wait(5000);
  // 2. problem
  mark('problem');
  await p.setContent(card(`<p class="e rise">THE PROBLEM</p><h2 class="rise" style="--i:1">Three gold outlooks for 2027. $3,800, $2,600 and $3,100 an ounce.</h2>
<p class="l rise" style="--i:2">Some of those differences are real disagreements. Others are different scenarios, a newer forecast, or the same number written two ways. An analyst has to read all three to know which is which.</p>`), { waitUntil: 'networkidle' });
  await wait(7000);

  // 3. home
  mark('home');
  await p.goto(APP);
  const start = p.getByRole('button', { name: /Watch the recorded run/ });
  await start.waitFor();
  await wait(600);
  await cap('Upload 2 to 4 documents, or try the <b>gold 2027</b> sample');
  await p.mouse.move(W / 2, H / 2, { steps: 10 });
  await wait(3500);
  await cap('This is a <b>real recorded run</b>, replayed. Results are exactly as recorded.');
  await wait(1500);
  await click(start);
  await p.waitForURL(/#\/a\//);
  const aid = p.url().match(/#\/a\/([^/]+)/)[1];
  mark('analysis ' + aid);

  // 4. agents
  await wait(1200);
  await click(p.getByRole('link', { name: /Agents & trace/ }).or(p.getByRole('button', { name: /Agents & trace/ })).first());
  await cap('Six agents: <b>ingest, extract, align, judge, verify, report</b>. Every call is traced.');
  await wait(6000);
  await cap('The aligner uses <b>Gemini embeddings</b> to cut hundreds of claim pairs to a few dozen');
  await wait(5000);
  await cap('The <b>verifier</b> re-checks every clash the judge flagged, on a stronger model');
  await p.getByText('Executive summary').or(p.getByText('From upload to report')).first().waitFor({ timeout: 60000 }).catch(() => {});
  await p.waitForFunction(() => !/Checking|running/i.test(document.querySelector('header')?.innerText || ''), null, { timeout: 30000 }).catch(() => {});
  await wait(4000);
  mark('done');
  await p.mouse.wheel(0, 0);
  await cap('Done: time, Gemini calls, tokens and self-corrections for the whole run');
  await wait(4000);

  // 5. overview
  await click(p.getByRole('link', { name: /^Overview/ }).or(p.getByRole('button', { name: /^Overview/ })).first());
  await cap('The answer: <b>4 genuine contradictions</b>, 2 explained, 4 points of agreement');
  await wait(5500);

  // 6. contradictions + evidence
  await click(p.getByRole('link', { name: /^Contradictions/ }).or(p.getByRole('button', { name: /^Contradictions/ })).first());
  await cap('Every contradiction is typed, and opens to its evidence');
  await wait(2500);
  const first = p.locator('[id^="finding-"]').first();
  await click(first.locator('button, a').first());
  await wait(800);
  await cap('The exact quotes, side by side, with the paragraph they came from');
  await wait(6000);
  await p.mouse.wheel(0, 350);
  await wait(3000);

  // 7. explained: what the verifier overruled
  await click(p.getByRole('link', { name: /^Explained/ }).or(p.getByRole('button', { name: /^Explained/ })).first());
  await cap('The judge flagged 6 clashes. <b>The verifier overruled 2</b> of them.');
  await wait(4000);
  await cap('A newer forecast and a different scenario: shown as <b>explained</b>, with the reason');
  await wait(6000);

  // 8. ask
  await click(p.getByRole('link', { name: /^Ask the sources/ }).or(p.getByRole('button', { name: /^Ask the sources/ })).first());
  await cap('Ask the sources a question: answered <b>live by Gemini</b>');
  await wait(1500);
  const box = p.getByPlaceholder(/Which source is most bullish/);
  await click(box);
  await box.pressSequentially('Which source is most bullish on gold in 2027, and what is it assuming?', { delay: 35 });
  await wait(500);
  await click(p.getByRole('button', { name: /^Ask$/ }));
  await cap('Every quote in the answer is <b>checked against the source in code</b>');
  await p.getByText(/sources disagree|cited|¶/i).first().waitFor({ timeout: 45000 }).catch(() => {});
  await wait(1500);
  mark('answer');
  await wait(6000);
  await p.mouse.wheel(0, 400);
  await wait(3000);

  // 9. export
  await p.mouse.wheel(0, -2000);
  const pdf = p.getByRole('link', { name: /Save as PDF/ }).first();
  if (await pdf.count()) { await moveTo(pdf); }
  await cap('Export the report to <b>Markdown</b> or <b>PDF</b>');
  await wait(3500);
  await cap(null);

  // 10. results
  mark('results');
  await p.setContent(card(`<p class="e rise">MEASURED ON A LABELLED GOLD SET</p><h2 class="rise" style="--i:1">The verifier took precision from 80% to 100%.</h2>
<div class="g rise" style="--i:2;grid-template-columns:repeat(4,1fr)">
<div class="s"><p class="n">100%</p><p class="t">precision after the verifier</p></div>
<div class="s"><p class="n">100%</p><p class="t">recall, all 4 real contradictions</p></div>
<div class="s"><p class="n">3 / 3</p><p class="t">traps caught</p></div>
<div class="s"><p class="n">4 / 4</p><p class="t">contradiction types correct</p></div></div>
<p class="l rise" style="--i:3">The answer key was written before any agent existed.</p>`), { waitUntil: 'networkidle' });
  await wait(7000);
  // 11. cloud
  mark('cloud');
  await p.setContent(card(`<p class="e rise">BUILT ON GOOGLE CLOUD</p><h2 class="rise" style="--i:1">One script deploys all of it.</h2>
<div class="g" style="grid-template-columns:repeat(3,1fr)">
<div class="v rise" style="--i:2"><h3>Firebase Hosting</h3><p>The React app</p></div>
<div class="v k rise" style="--i:3"><h3>Cloud Run</h3><p>FastAPI and the six agents</p></div>
<div class="v k rise" style="--i:4"><h3>Gemini on Vertex AI</h3><p>Flash-Lite, Flash, embeddings</p></div>
<div class="v rise" style="--i:5"><h3>Cloud Tasks</h3><p>Queued, retried analysis jobs</p></div>
<div class="v rise" style="--i:6"><h3>Firestore + Cloud Storage</h3><p>Analyses, traces, uploads</p></div>
<div class="v rise" style="--i:7"><h3>Agent Development Kit</h3><p>The agents as an ADK SequentialAgent</p></div></div>`), { waitUntil: 'networkidle' });
  await wait(7000);
  // 12. close
  mark('close');
  await p.setContent(card(`<h1 class="rise">ClashMap</h1><h2 class="rise" style="--i:1;margin-top:28px">Don't read three reports. Read where they disagree.</h2>
<p class="l rise" style="--i:2">${SITE}</p>`), { waitUntil: 'networkidle' });
  await wait(5000);
  mark('end');
  console.log('errors', JSON.stringify(errors));
  const v = p.video();
  await ctx.close();
  console.log('video', await v.path());
  await b.close();
})();
