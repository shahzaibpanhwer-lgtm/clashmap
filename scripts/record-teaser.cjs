// Records a 30-second square teaser for LinkedIn, paced by its narration.
//
//   python scripts/demo/narrate.py MODEL.onnx VOICES.bin tclips/ scripts/demo/teaser.json
//   ANALYSIS_ID=<a completed gold replay> node scripts/record-teaser.cjs tout/ tclips/timing.json
//   python scripts/demo/mix.py tout/ tclips/ docs/clashmap-teaser.mp4 1080x1350
//
// The default is the 4:5 portrait cut, which fills more of the mobile feed;
// SIZE=1080x1080 records a square one. Frames come straight from Chrome (CDP screencast, JPEG quality 95) at
// DPR times the size (2x by default) and are scaled down when mixed, so text
// stays sharp: Playwright's own recordVideo is a low-bitrate VP8 stream.
//
// LinkedIn plays video muted until tapped, so every scene carries a large
// caption that says what the voice says.
const fs = require('fs');
const path = require('path');
const { chromium } = require('playwright');
const OUT = process.argv[2];
const TIMING = JSON.parse(fs.readFileSync(process.argv[3], 'utf8'));
const [W, H] = (process.env.SIZE || '1080x1350').split('x').map(Number);
const DPR = Number(process.env.DPR || 2);
const APP = process.env.APP_URL || 'http://localhost:5173/';
const ID = process.env.ANALYSIS_ID;
const LIVE = process.env.SITE_LABEL || 'clashmap-684311129497.us-central1.run.app';
const ANSWER = fs.readFileSync(path.join(__dirname, 'demo', 'chatbot_answer.txt'), 'utf8');
const GAP = 500;

const overlay = `
(() => {
  const ready = () => {
    if (document.getElementById('__cap')) return;
    const st = document.createElement('style');
    st.textContent = \`
      #__cap{position:fixed;left:50%;bottom:54px;transform:translateX(-50%);width:900px;padding:22px 30px;border-radius:20px;
        background:rgba(16,20,24,.92);color:#F4F5F7;font:800 34px/1.25 Manrope,system-ui,sans-serif;text-align:center;z-index:2147483647;
        opacity:0;transition:opacity .3s ease;pointer-events:none;box-shadow:0 10px 40px rgba(0,0,0,.3)}
      #__cap.on{opacity:1}
      #__cap b{color:#5CC6BF}\`;
    document.head.appendChild(st);
    const c = document.createElement('div'); c.id='__cap'; document.body.appendChild(c);
    window.__cap = (html) => { if (!html) { c.classList.remove('on'); return; } c.innerHTML = html; c.classList.add('on'); };
  };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', ready); else ready();
})();`;

function card(inner) {
  return `<!doctype html><html><head>
<link href="https://fonts.googleapis.com/css2?family=Manrope:wght@400;600;700;800&display=swap" rel="stylesheet">
<style>html,body{margin:0;height:100%}body{display:flex;flex-direction:column;justify-content:center;padding:0 80px;box-sizing:border-box;
background:#101418;color:#F4F5F7;font-family:Manrope,system-ui,sans-serif}
.e{font-size:22px;font-weight:800;letter-spacing:4px;color:#5CC6BF;margin:0 0 22px}
h1{font-size:120px;font-weight:800;letter-spacing:-5px;margin:0;line-height:1}
h2{font-size:64px;font-weight:800;letter-spacing:-2px;margin:0;line-height:1.08}
p.l{font-size:30px;line-height:1.4;color:#B8C4CC;margin:30px 0 0}
.n{display:grid;grid-template-columns:1fr 1fr;gap:26px;margin-top:46px}
.s{border-top:4px solid #5CC6BF;padding-top:16px}.s .b{font-size:110px;font-weight:800;letter-spacing:-4px;margin:0;line-height:1}
.s .t{font-size:26px;color:#B8C4CC;margin:10px 0 0}.s.m{border-color:#4A5560}.s.m .b{color:#7D8790}
.u{display:inline-block;margin-top:40px;padding:18px 26px;border-radius:16px;background:#0B6E72;font-size:30px;font-weight:800}
.chip{display:inline-block;margin:0 10px 10px 0;padding:10px 18px;border-radius:999px;border:2px solid #2B353D;font-size:24px;color:#B8C4CC}
.big{display:flex;gap:22px;margin-top:40px}.big div{flex:1;border-radius:20px;background:#1B2228;border:2px solid #2B353D;padding:24px}
.big .k{font-size:70px;font-weight:800;margin:0}.big .w{font-size:22px;color:#B8C4CC;margin:6px 0 0}
.rise{animation:r .6s cubic-bezier(.16,1,.3,1) both;animation-delay:calc(var(--i,0)*120ms)}@keyframes r{from{opacity:0;transform:translateY(28px)}}
</style></head><body>${inner}</body></html>`;
}

(async () => {
  const b = await chromium.launch();
  const ctx = await b.newContext({ viewport: { width: W, height: H }, deviceScaleFactor: DPR });
  await ctx.addInitScript(overlay);
  const p = await ctx.newPage();
  const errors = [];
  p.on('pageerror', e => errors.push(e.message));
  await p.setContent('<body style="margin:0;background:#101418"></body>');

  // Every frame Chrome paints, with the time it was painted. A still screen
  // sends none, so each frame is held until the next one (see frames.ffconcat).
  const FRAMES = path.join(OUT, 'frames');
  fs.rmSync(FRAMES, { recursive: true, force: true });
  fs.mkdirSync(FRAMES, { recursive: true });
  const frames = [];
  const cdp = await ctx.newCDPSession(p);
  cdp.on('Page.screencastFrame', ({ data, metadata, sessionId }) => {
    const name = `f${String(frames.length).padStart(5, '0')}.jpg`;
    fs.writeFileSync(path.join(FRAMES, name), Buffer.from(data, 'base64'));
    frames.push([name, metadata.timestamp * 1000]);
    cdp.send('Page.screencastFrameAck', { sessionId }).catch(() => {});
  });
  const cast = () => cdp.send('Page.startScreencast', { format: 'jpeg', quality: 95, maxWidth: W * DPR, maxHeight: H * DPR, everyNthFrame: 1 });
  p.on('framenavigated', f => { if (f === p.mainFrame()) cast().catch(() => {}); });
  await cast();
  await p.waitForTimeout(300);
  const t0 = Date.now();
  const marks = {};
  let current = null;
  const now = () => (Date.now() - t0) / 1000;
  const cap = (h) => p.evaluate(h => window.__cap && window.__cap(h), h).catch(() => {});
  const wait = (ms) => p.waitForTimeout(ms);
  function scene(id) { current = id; marks[id] = now(); console.log(marks[id].toFixed(1), id); }
  async function hold(extra = 0) {
    const left = marks[current] + TIMING[current] + (GAP + extra) / 1000 - now();
    if (left > 0) await wait(left * 1000);
  }
  const nav = (re) => p.getByRole('link', { name: re }).or(p.getByRole('button', { name: re })).first();

  scene('t_hook');
  await p.setContent(card(`<p class="e rise">FOR ANALYSTS</p><h2 class="rise" style="--i:1">Three reports.<br>Three different numbers.</h2>
<div class="big rise" style="--i:2"><div><p class="k">$3,800</p><p class="w">Northbridge</p></div><div><p class="k">$2,600</p><p class="w">Meridian</p></div><div><p class="k">$3,450</p><p class="w">Aurum</p></div></div>
<p class="l rise" style="--i:3">Which ones <b style="color:#F4F5F7">really</b> disagree?</p>`), { waitUntil: 'networkidle' });
  await hold(400);

  scene('t_app');
  await p.goto(`${APP}#/a/${ID}/contradictions`);
  // Lay the app out as on a ~1300-1380px screen, so the evidence columns stay
  // readable; the taller portrait frame has room for slightly larger text.
  // The page behind the zoomed app takes the app's own background colour.
  await p.evaluate((zoom) => {
    const r = document.getElementById('root');
    if (!r) return;
    r.style.zoom = String(zoom);
    const bg = getComputedStyle(r.firstElementChild || r).backgroundColor;
    if (bg && bg !== 'rgba(0, 0, 0, 0)') document.documentElement.style.background = document.body.style.background = bg;
  }, H > W ? 0.84 : 0.78);
  await p.locator('[id^="finding-"]').first().waitFor();
  await cap('<b>6 Gemini agents</b> find every contradiction');
  await wait(900);
  await p.locator('[id^="finding-"]').first().locator('button, a').first().click();
  await wait(TIMING.t_app * 450);
  await cap('...with the <b>exact quotes</b> from each source');
  await p.mouse.wheel(0, 380);
  await hold(600);

  scene('t_check');
  await cap('It even <b>checks ChatGPT’s answer</b>');
  await nav(/^Check an AI answer/).click();
  await p.locator('#check-input').fill(ANSWER);
  await p.getByRole('button', { name: /Check every quote and figure/ }).click();
  const miss = p.getByText(/Did it find every contradiction/).first();
  await miss.waitFor({ timeout: 15000 });
  await miss.evaluate(el => el.scrollIntoView({ block: 'start' }));
  await p.mouse.wheel(0, -40);
  await wait(TIMING.t_check * 500);
  // Room below the last card, so the reworded quote can scroll up clear of the caption.
  await p.evaluate(() => { document.body.style.paddingBottom = '520px'; });
  const rew = p.getByText(/What the source actually says/).first();
  await rew.evaluate(el => el.scrollIntoView({ behavior: 'smooth', block: 'center' }));
  await cap('What it <b>missed</b>, and the quote it <b>changed</b>');
  await hold(700);
  await cap(null);

  scene('t_proof');
  await p.setContent(card(`<p class="e rise">MEASURED, SAME GEMINI MODEL</p><h2 class="rise" style="--i:1">On long reports:</h2>
<div class="n rise" style="--i:2"><div class="s"><p class="b">21/23</p><p class="t">planted items found by ClashMap</p></div>
<div class="s m"><p class="b">14/23</p><p class="t">found by one prompt</p></div></div>
<p class="l rise" style="--i:3">And 427 of 427 quotes checked word for word against the source.</p>`), { waitUntil: 'networkidle' });
  await hold(300);

  scene('t_close');
  await p.setContent(card(`<h1 class="rise">ClashMap</h1><h2 class="rise" style="--i:1;margin-top:26px;font-size:50px">Read where your sources disagree.</h2>
<div class="rise" style="--i:2"><span class="u">Try it live → ${LIVE}</span></div>
<div class="rise" style="--i:3;margin-top:34px"><span class="chip">Gemini</span><span class="chip">Cloud Run</span><span class="chip">Firestore</span><span class="chip">AI Studio</span></div>
<p class="l rise" style="--i:4;font-size:24px">#BuilderSpace2026 · GDGoC IST × GDG Islamabad</p>`), { waitUntil: 'networkidle' });
  await hold(3200);

  marks.end = now();
  fs.writeFileSync(path.join(OUT, 'marks.json'), JSON.stringify(marks, null, 2));
  console.log('errors', JSON.stringify(errors));
  await cdp.send('Page.stopScreencast').catch(() => {});
  await ctx.close();
  // Frames as an ffmpeg concat list on the same clock as marks.json.
  const shots = frames.map(([n, ms]) => [n, (ms - t0) / 1000]).sort((a, b) => a[1] - b[1]);
  const first = Math.max(0, shots.findLastIndex(([, t]) => t <= 0));
  const kept = shots.slice(first);
  kept[0][1] = 0;
  const lines = ['ffconcat version 1.0'];
  kept.forEach(([n, t], i) => {
    const next = i + 1 < kept.length ? kept[i + 1][1] : marks.end;
    lines.push(`file 'frames/${n}'`, `duration ${Math.max(next - t, 0.001).toFixed(4)}`);
  });
  lines.push(`file 'frames/${kept[kept.length - 1][0]}'`);
  fs.writeFileSync(path.join(OUT, 'frames.ffconcat'), lines.join('\n') + '\n');
  const gaps = kept.slice(1).map(([, t], i) => t - kept[i][1]);
  console.log('frames', kept.length, 'avg fps', (kept.length / marks.end).toFixed(1), 'longest gap', Math.max(...gaps).toFixed(2) + 's');
  console.log('length', marks.end.toFixed(1));
  await b.close();
})();
