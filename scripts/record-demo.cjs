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
const SITE = process.env.SITE_LABEL || 'github.com/shahzaibpanhwer-lgtm/clashmap';
const ANSWER = fs.readFileSync(path.join(__dirname, 'demo', 'chatbot_answer.txt'), 'utf8');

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

  scene('gap');
  await p.setContent(card(`<p class="e rise">THE GAP</p><h2 class="rise" style="--i:1">One prompt to a chatbot is fast. It is not enough.</h2>
<div class="g" style="grid-template-columns:repeat(3,1fr)">
<div class="v k rise" style="--i:2"><h3>It misses things in long reports</h3><p>Three long chip reports: one prompt missed 2nm timing, automotive demand and a $17bn memory gap, on every run.</p></div>
<div class="v k rise" style="--i:3"><h3>Its quotes go unchecked</h3><p>On our copper set it quoted a sentence that is in no source. Nothing caught it.</p></div>
<div class="v k rise" style="--i:4"><h3>No way to audit it</h3><p>No link to the paragraph, no trace of how it decided, no check of what it left out.</p></div></div>
<p class="l rise" style="--i:5">Measured on our labelled test sets, same Gemini model on both sides.</p>`), { waitUntil: 'networkidle' });
  await hold();

  scene('home');
  await p.goto(APP);
  const start = p.getByRole('button', { name: /Watch the recorded run/ });
  await start.waitFor();
  await cap('<b>So we built ClashMap.</b> Upload 2 to 4 documents.');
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

  await p.mouse.move(W * 0.45, H * 0.3, { steps: 20 });
  await cap('Every Gemini call, token and second is traced');
  await wait(1500);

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

  scene('check');
  await click(nav(/^Check an AI answer/));
  await cap('Why not just ask ChatGPT? <b>Check its answer.</b>');
  const box = p.locator('#check-input');
  await click(box);
  await at(0.45);
  await cap('A sample chatbot answer <b>we wrote</b>, with 3 common mistakes');
  await box.fill(ANSWER);
  await at(0.85);
  await click(p.getByRole('button', { name: /Check every quote and figure/ }));
  await p.getByText(/Did it find every contradiction/).first().waitFor({ timeout: 20000 }).catch(() => {});
  await hold(-300);

  scene('check_result');
  await moveTo(p.getByText(/Did it find every contradiction/).first());
  await p.mouse.wheel(0, 120);
  await cap('<b>Missing:</b> the mine supply clash. The answer never mentions it.');
  await at(0.45);
  const expl = p.getByText(/not a real contradiction/i).first();
  if (await expl.count()) { await expl.scrollIntoViewIfNeeded(); await p.mouse.wheel(0, 160); }
  await cap('<b>Explained:</b> a newer forecast and a different scenario, not contradictions');
  await hold();

  scene('check_quote');
  const score = p.getByText(/Is what it says in the sources/).first();
  await moveTo(score);
  await p.mouse.wheel(0, 100);
  await cap('Every quote and figure looked up <b>in code</b>. No model involved.');
  await at(0.5);
  const rew = p.getByText(/What the source actually says/).first();
  if (await rew.count()) {
    await rew.evaluate(el => el.scrollIntoView({ behavior: 'smooth', block: 'center' }));
    await wait(700);
    const bb = await rew.boundingBox();
    if (bb) await p.mouse.move(bb.x + 120, bb.y + bb.height / 2, { steps: 25 });
  }
  await cap('<b>Reworded:</b> the source never says “sharply”');
  await hold();
  await cap(null);

  scene('vsprompt');
  await p.setContent(card(`<p class="e rise">CLASHMAP VS ONE PROMPT, SAME GEMINI MODEL</p><h2 class="rise" style="--i:1">Close on short reports. Far ahead on long ones.</h2>
<div class="g rise" style="--i:2;grid-template-columns:repeat(4,1fr)">
<div class="s"><p class="n">21 / 14</p><p class="t">of 23 planted items, chips: 3 long PDFs</p></div>
<div class="s"><p class="n">13 / 11</p><p class="t">of 16, copper: 3 long reports</p></div>
<div class="s"><p class="n">13 / 12</p><p class="t">of 13, gold: 3 short reports</p></div>
<div class="s"><p class="n">12 / 12</p><p class="t">of 12, EV: 3 short PDFs. A tie.</p></div></div>
<p class="l rise" style="--i:3">ClashMap first, one prompt second. Answer keys were committed to git before their documents. Chips: the run after our fixes.</p>`), { waitUntil: 'networkidle' });
  await hold();

  scene('proof');
  await p.setContent(card(`<p class="e rise">PROOF, NOT TRUST</p><h2 class="rise" style="--i:1">Every quote is checked against its source, in code.</h2>
<div class="g rise" style="--i:2;grid-template-columns:repeat(3,1fr)">
<div class="s"><p class="n">427 / 427</p><p class="t">quotes found word for word in the named source</p></div>
<div class="s"><p class="n">7 → 1</p><p class="t">false alarms, before and after the verifier</p></div>
<div class="s"><p class="n">367</p><p class="t">backend tests, plus an eval harness anyone can re-run</p></div></div>`), { waitUntil: 'networkidle' });
  await hold();

  scene('cloud');
  await p.setContent(card(`<p class="e rise">BUILT ON GOOGLE CLOUD</p><h2 class="rise" style="--i:1">Live today on Cloud Run.</h2>
<div class="g" style="grid-template-columns:repeat(3,1fr)">
<div class="v k rise" style="--i:2"><h3>Cloud Run</h3><p>The API, six agents and the web app</p></div>
<div class="v k rise" style="--i:3"><h3>Gemini + AI Studio</h3><p>Flash-Lite, Flash and embeddings</p></div>
<div class="v k rise" style="--i:4"><h3>Firestore + Cloud Storage</h3><p>Analyses, traces, uploads</p></div>
<div class="v k rise" style="--i:5"><h3>Secret Manager</h3><p>The API key, never in the image</p></div>
<div class="v rise" style="--i:6"><h3>Cloud Tasks</h3><p>Job queue, ready to switch on</p></div>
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
