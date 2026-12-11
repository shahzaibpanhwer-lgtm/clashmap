// Records the ClashMap demo video, paced by the narration.
//
//   python scripts/demo/narrate.py MODEL.onnx VOICES.bin clips/      # voice first
//   APP_URL=http://localhost:5173/ SITE_LABEL=my-project.web.app \
//     node scripts/record-demo.cjs out/ clips/timing.json           # then video
//   scripts/demo/mix.sh out/ clips/ docs/clashmap-demo.mp4           # then mix
//
// Every scene is held at least as long as its narration, and the time each
// scene starts in the video is written to out/marks.json for mix.sh.
// Needs Playwright with Chromium, a backend with the gold sample's recorded
// run (REPLAY_SECONDS=19 makes the replay end with its narration), and a
// working Gemini setup for the live "Ask the sources" step. The captions and
// narration describe the gold replay: re-check them if that recording changes.
const fs = require('fs');
const path = require('path');
const { chromium } = require('playwright');
const OUT = process.argv[2];
const TIMING = JSON.parse(fs.readFileSync(process.argv[3], 'utf8'));
const GAP = 700; // ms of quiet between scenes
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
  const t0 = Date.now();
  const errors = [];
  p.on('pageerror', e => errors.push(e.message));
  p.on('console', m => { if (m.type() === 'error') errors.push(m.text()); });
  const marks = {};
  let current = null;
  const now = () => (Date.now() - t0) / 1000;
  const cap = (h) => p.evaluate(h => window.__cap && window.__cap(h), h).catch(() => {});
  const wait = (ms) => p.waitForTimeout(ms);
  function scene(id) { current = id; marks[id] = now(); console.log(marks[id].toFixed(1), id, TIMING[id] + 's'); }
  async function hold(extra = 0) {
    const until = marks[current] + TIMING[current] + (GAP + extra) / 1000;
    const left = until - now();
    if (left > 0) await wait(left * 1000);
  }
  // wait until a fraction of the current scene's narration has played
  async function at(frac) {
    const left = marks[current] + TIMING[current] * frac - now();
    if (left > 0) await wait(left * 1000);
  }
  async function moveTo(loc) {
    await loc.scrollIntoViewIfNeeded();
    const bb = await loc.boundingBox();
    await p.mouse.move(bb.x + bb.width / 2, bb.y + bb.height / 2, { steps: 30 });
    await wait(250);
  }
  async function click(loc) { await moveTo(loc); await loc.click(); }
  const nav = (re) => p.getByRole('link', { name: re }).or(p.getByRole('button', { name: re })).first();

  scene('title');
  await p.setContent(card(`<p class="e rise">BUILDERSPACE 2026 · PS-04</p><h1 class="rise" style="--i:1">ClashMap</h1>
<h2 class="rise" style="--i:2;margin-top:28px">Upload the reports. See exactly where they disagree.</h2>
<p class="l rise" style="--i:3">Six Gemini agents read your sources, find the contradictions, and a verifier re-checks every one before you see it.</p>`), { waitUntil: 'networkidle' });
  await hold(300);

  scene('problem');
  await p.setContent(card(`<p class="e rise">THE PROBLEM</p><h2 class="rise" style="--i:1">Three gold outlooks for 2027. $3,800, $2,600 and $3,100 an ounce.</h2>
<p class="l rise" style="--i:2">Some of those differences are real disagreements. Others are different scenarios, a newer forecast, or the same number written two ways. An analyst has to read all three to know which is which.</p>`), { waitUntil: 'networkidle' });
  await hold();

  scene('home');
  await p.goto(APP);
  const start = p.getByRole('button', { name: /Watch the recorded run/ });
  await start.waitFor();
  await cap('Upload 2 to 4 documents, or try the <b>gold 2027</b> sample');
  await p.mouse.move(W / 2, H / 2, { steps: 10 });
  await at(0.5);
  await cap('A <b>real recorded run</b>, replayed. Results are exactly as recorded.');
  await moveTo(start);
  await hold(-400);
  await start.click();
  await p.waitForURL(/#\/a\//);

  scene('agents');
  await wait(700);
  await click(nav(/Agents & trace/));
  await cap('Six agents: <b>ingest, extract, align, judge, verify, report</b>');
  await at(0.45);
  await cap('The aligner uses <b>Gemini embeddings</b> to pair up claims about the same thing');
  await at(0.72);
  await cap('The <b>verifier</b> re-checks every clash the judge flagged, on a stronger model');
  await hold();
  await p.getByText('From upload to report').first().waitFor({ timeout: 60000 }).catch(() => {});
  // the export links appear only once the analysis is complete
  await p.getByRole('link', { name: /Markdown/ }).first().waitFor({ timeout: 60000 }).catch(() => {});
  await wait(800);

  scene('stats');
  await p.mouse.move(W * 0.45, H * 0.3, { steps: 20 });
  await cap('Every Gemini call, token and second is traced');
  await hold();

  scene('overview');
  await click(nav(/^Overview/));
  await cap('<b>4 genuine contradictions</b>, 2 explained, 4 points of agreement');
  await hold();

  scene('evidence');
  await click(nav(/^Contradictions/));
  await cap('Every contradiction is typed, and opens to its evidence');
  await wait(1200);
  await click(p.locator('[id^="finding-"]').first().locator('button, a').first());
  await at(0.45);
  await cap('The exact quotes, side by side, with the paragraph they came from');
  await at(0.8);
  await p.mouse.wheel(0, 350);
  await hold();

  scene('explained');
  await click(nav(/^Explained/));
  await cap('The judge flagged 6 clashes. <b>The verifier overruled 2</b> of them.');
  await at(0.42);
  await cap('A newer forecast and a different scenario: shown as <b>explained</b>, with the reason');
  await hold();

  scene('ask');
  await click(nav(/^Ask the sources/));
  await cap('Ask the sources a question, answered <b>live by Gemini</b>');
  const box = p.getByPlaceholder(/Which source is most bullish/);
  await click(box);
  await box.pressSequentially('Which source is most bullish on gold in 2027, and what is it assuming?', { delay: 30 });
  await click(p.getByRole('button', { name: /^Ask$/ }));
  await at(0.55);
  await cap('Every quote is <b>checked against the source in code</b>');
  await p.getByText(/quotes? checked against the sources/i).first().waitFor({ timeout: 60000 }).catch(() => {});
  await hold(-300);

  scene('answer');
  await cap('Each citation names its source and paragraph');
  await p.mouse.wheel(0, 380);
  await hold();

  scene('export');
  await p.mouse.wheel(0, -3000);
  await wait(400);
  const pdf = p.getByRole('link', { name: /Save as PDF/ }).first();
  if (await pdf.count()) await moveTo(pdf);
  await cap('Export the report to <b>Markdown</b> or <b>PDF</b>');
  await hold();
  await cap(null);

  scene('results');
  await p.setContent(card(`<p class="e rise">MEASURED ON A LABELLED GOLD SET</p><h2 class="rise" style="--i:1">The verifier took precision from 80% to 100%.</h2>
<div class="g rise" style="--i:2;grid-template-columns:repeat(4,1fr)">
<div class="s"><p class="n">100%</p><p class="t">precision after the verifier</p></div>
<div class="s"><p class="n">100%</p><p class="t">recall, all 4 real contradictions</p></div>
<div class="s"><p class="n">3 / 3</p><p class="t">traps caught</p></div>
<div class="s"><p class="n">4 / 4</p><p class="t">contradiction types correct</p></div></div>
<p class="l rise" style="--i:3">The answer key was written before any agent existed.</p>`), { waitUntil: 'networkidle' });
  await hold();

  scene('cloud');
  await p.setContent(card(`<p class="e rise">BUILT ON GOOGLE CLOUD</p><h2 class="rise" style="--i:1">One script deploys all of it.</h2>
<div class="g" style="grid-template-columns:repeat(3,1fr)">
<div class="v k rise" style="--i:2"><h3>Cloud Run</h3><p>FastAPI and the six agents</p></div>
<div class="v k rise" style="--i:3"><h3>Gemini on Vertex AI</h3><p>Flash-Lite, Flash, embeddings</p></div>
<div class="v rise" style="--i:4"><h3>Cloud Tasks</h3><p>Queued, retried analysis jobs</p></div>
<div class="v rise" style="--i:5"><h3>Firestore + Cloud Storage</h3><p>Analyses, traces, uploads</p></div>
<div class="v rise" style="--i:6"><h3>Firebase Hosting</h3><p>The React app</p></div>
<div class="v rise" style="--i:7"><h3>Agent Development Kit</h3><p>The agents as an ADK SequentialAgent</p></div></div>`), { waitUntil: 'networkidle' });
  await hold();

  scene('close');
  await p.setContent(card(`<h1 class="rise">ClashMap</h1><h2 class="rise" style="--i:1;margin-top:28px">Don't read three reports. Read where they disagree.</h2>
<p class="l rise" style="--i:2">${SITE}</p>`), { waitUntil: 'networkidle' });
  await hold(1800);

  marks.end = now();
  fs.writeFileSync(path.join(OUT, 'marks.json'), JSON.stringify(marks, null, 2));
  console.log('errors', JSON.stringify(errors));
  const v = p.video();
  await ctx.close();
  fs.renameSync(await v.path(), path.join(OUT, 'demo.webm'));
  console.log('video', path.join(OUT, 'demo.webm'), 'length', marks.end.toFixed(1));
  await b.close();
})();
