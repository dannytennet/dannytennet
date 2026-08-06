/* app.js — Rivals Cooldown Caller
 *
 * Flow: pick hero -> start rear camera -> calibrate ROI boxes over the ability
 * icons on the TV -> detection loop watches each box's brightness. When a timed
 * ability's icon dims (you used it), a countdown starts and the ability name is
 * spoken when it finishes. Charge/resource abilities are spoken when their icon
 * visibly lights back up.
 *
 * No keyboard/console access is used — everything is read from the camera image.
 */

'use strict';

/* ------------------------------------------------------------------ */
/* State + persistence                                                */
/* ------------------------------------------------------------------ */
const LS = {
  get(key, fallback) {
    try { const v = localStorage.getItem(key); return v == null ? fallback : JSON.parse(v); }
    catch { return fallback; }
  },
  set(key, val) { try { localStorage.setItem(key, JSON.stringify(val)); } catch {} }
};

const DEFAULT_SETTINGS = {
  voice: true, rate: 1.1, sensitivity: 0.18,
  announceUse: false, wake: true
};

const state = {
  heroId: LS.get('rivals.hero', 'iron_man'),
  settings: Object.assign({}, DEFAULT_SETTINGS, LS.get('rivals.settings', {})),
  stream: null,
  running: false,
  calibrating: false,
  wakeLock: null,
  abilities: [],     // effective abilities for current hero
  detect: {},        // runtime detection state keyed by ability id
  loopTimer: null
};

// merge default ability data with per-hero user overrides (cd + key label)
function getAbilities(heroId) {
  const base = HEROES[heroId].abilities;
  const ov = LS.get('rivals.cd.' + heroId, {});
  return base.map(a => {
    const o = ov[a.id] || {};
    return Object.assign({}, a, {
      cd: (o.cd != null ? o.cd : a.cd),
      key: (o.key != null ? o.key : a.key)
    });
  });
}
function saveOverride(heroId, abilityId, patch) {
  const ov = LS.get('rivals.cd.' + heroId, {});
  ov[abilityId] = Object.assign({}, ov[abilityId], patch);
  LS.set('rivals.cd.' + heroId, ov);
}

// ROI positions (fractions of the stage), per hero
function getROIs(heroId) { return LS.get('rivals.roi.' + heroId, null); }
function saveROIs(heroId, map) { LS.set('rivals.roi.' + heroId, map); }

/* ------------------------------------------------------------------ */
/* DOM refs                                                           */
/* ------------------------------------------------------------------ */
const $ = sel => document.querySelector(sel);
const setupEl = $('#setup');
const liveEl = $('#live');
const video = $('#video');
const roiLayer = $('#roiLayer');
const stage = document.querySelector('.stage');
const toastEl = $('#toast');

/* ------------------------------------------------------------------ */
/* Setup screen: hero grid                                            */
/* ------------------------------------------------------------------ */
function buildHeroGrid() {
  const grid = $('#heroGrid');
  grid.innerHTML = '';
  HERO_ORDER.forEach(id => {
    const h = HEROES[id];
    const card = document.createElement('button');
    card.className = 'hero-card' + (id === state.heroId ? ' selected' : '');
    card.innerHTML =
      `<span class="hc-name">${h.name}</span>` +
      `<span class="hc-role">${h.role}</span>` +
      `<span class="hc-swatch" style="background:${h.color}"></span>`;
    card.addEventListener('click', () => {
      state.heroId = id;
      LS.set('rivals.hero', id);
      buildHeroGrid();
    });
    grid.appendChild(card);
  });
}

/* ------------------------------------------------------------------ */
/* Camera                                                             */
/* ------------------------------------------------------------------ */
async function startCamera() {
  if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
    toast('Camera not supported in this browser.'); return false;
  }
  try {
    state.stream = await navigator.mediaDevices.getUserMedia({
      video: { facingMode: { ideal: 'environment' }, width: { ideal: 1280 }, height: { ideal: 720 } },
      audio: false
    });
    video.srcObject = state.stream;
    await video.play().catch(() => {});
    return true;
  } catch (e) {
    toast('Camera blocked. Allow camera access and try again.');
    return false;
  }
}
function stopCamera() {
  if (state.stream) { state.stream.getTracks().forEach(t => t.stop()); state.stream = null; }
}

/* ------------------------------------------------------------------ */
/* Wake lock                                                          */
/* ------------------------------------------------------------------ */
async function requestWake() {
  if (!state.settings.wake) return;
  try {
    if ('wakeLock' in navigator) state.wakeLock = await navigator.wakeLock.request('screen');
  } catch {}
}
function releaseWake() { try { state.wakeLock && state.wakeLock.release(); } catch {} state.wakeLock = null; }
document.addEventListener('visibilitychange', () => {
  if (document.visibilityState === 'visible' && state.running) requestWake();
});

/* ------------------------------------------------------------------ */
/* Voice                                                              */
/* ------------------------------------------------------------------ */
let voiceReady = false;
function unlockVoice() {
  // iOS requires speech to be kicked off from a user gesture once.
  try {
    const u = new SpeechSynthesisUtterance(' ');
    u.volume = 0; speechSynthesis.speak(u); voiceReady = true;
  } catch {}
}
function speak(text) {
  if (!state.settings.voice) return;
  try {
    const u = new SpeechSynthesisUtterance(text);
    u.rate = state.settings.rate; u.pitch = 1; u.volume = 1;
    speechSynthesis.speak(u);
  } catch {}
}

/* ------------------------------------------------------------------ */
/* ROI boxes: build, drag, resize                                     */
/* ------------------------------------------------------------------ */
function defaultRoiFor(index, count) {
  // lay boxes in a row toward the bottom-right as a starting guess
  const w = 0.085, h = 0.13;
  const startX = 0.5;
  const gap = (0.98 - startX - w) / Math.max(1, count - 1);
  return { x: Math.min(0.9, startX + index * gap), y: 0.8, w, h };
}

function buildROIs() {
  roiLayer.innerHTML = '';
  state.abilities = getAbilities(state.heroId);
  state.detect = {};
  let saved = getROIs(state.heroId) || {};
  const count = state.abilities.length;
  const outMap = {};

  state.abilities.forEach((ab, i) => {
    const rect = saved[ab.id] || defaultRoiFor(i, count);
    outMap[ab.id] = rect;

    const el = document.createElement('div');
    el.className = 'roi';
    el.dataset.id = ab.id;
    el.innerHTML =
      `<div class="roi-fill"></div>` +
      `<div class="roi-label">${ab.name}</div>` +
      `<div class="roi-key">${ab.key}</div>` +
      `<div class="roi-timer"></div>` +
      `<div class="roi-meter"><i></i></div>` +
      `<div class="roi-handle"></div>`;
    positionROI(el, rect);
    roiLayer.appendChild(el);

    attachROIInteractions(el, ab);

    state.detect[ab.id] = {
      ability: ab, el, rect,
      timerEl: el.querySelector('.roi-timer'),
      meterEl: el.querySelector('.roi-meter i'),
      readyLevel: null,     // adaptive "bright/ready" luminance
      lum: 0,
      status: 'ready',      // 'ready' | 'cooling'
      dropFrames: 0, riseFrames: 0,
      cdEndsAt: 0, cooldownStartedAt: 0,
      lastCallout: 0
    };
  });
  saveROIs(state.heroId, outMap);
  updateHeroPill();
}

function positionROI(el, rect) {
  el.style.left = (rect.x * 100) + '%';
  el.style.top = (rect.y * 100) + '%';
  el.style.width = (rect.w * 100) + '%';
  el.style.height = (rect.h * 100) + '%';
}

function attachROIInteractions(el, ab) {
  const handle = el.querySelector('.roi-handle');
  let mode = null, sx = 0, sy = 0, orig = null;

  const stageRect = () => stage.getBoundingClientRect();

  function down(e, m) {
    if (!state.calibrating && m !== 'tap') return;
    const p = point(e);
    mode = m; sx = p.x; sy = p.y;
    const d = state.detect[ab.id];
    orig = Object.assign({}, d.rect);
    el.setPointerCapture && el.setPointerCapture(e.pointerId);
    e.preventDefault(); e.stopPropagation();
  }
  function move(e) {
    if (!mode || mode === 'tap') return;
    const p = point(e), r = stageRect();
    const dx = (p.x - sx) / r.width, dy = (p.y - sy) / r.height;
    const d = state.detect[ab.id];
    if (mode === 'drag') {
      d.rect.x = clamp(orig.x + dx, 0, 1 - d.rect.w);
      d.rect.y = clamp(orig.y + dy, 0, 1 - d.rect.h);
    } else if (mode === 'resize') {
      d.rect.w = clamp(orig.w + dx, 0.03, 1 - d.rect.x);
      d.rect.h = clamp(orig.h + dy, 0.04, 1 - d.rect.y);
    }
    positionROI(el, d.rect);
  }
  function up(e) {
    if (mode === 'tap' && !state.calibrating) manualTrigger(state.detect[ab.id].ability);
    if (mode === 'drag' || mode === 'resize') {
      const map = getROIs(state.heroId) || {};
      map[ab.id] = state.detect[ab.id].rect;
      saveROIs(state.heroId, map);
    }
    mode = null;
  }
  function point(e) { return { x: e.clientX, y: e.clientY }; }

  el.addEventListener('pointerdown', e => down(e, e.target === handle ? 'resize' : (state.calibrating ? 'drag' : 'tap')));
  el.addEventListener('pointermove', move);
  el.addEventListener('pointerup', up);
  el.addEventListener('pointercancel', () => { mode = null; });
}

// Manual fallback: tap a box (when not calibrating) to start its cooldown now.
function manualTrigger(ab) {
  const d = state.detect[ab.id];
  if (ab.mode === 'timer' && ab.cd) {
    startCooldown(d, ab, true);
    toast(`${ab.name}: cooldown started`);
  } else {
    speak(ab.callout);
  }
}

/* ------------------------------------------------------------------ */
/* Detection loop                                                     */
/* ------------------------------------------------------------------ */
const canvas = document.createElement('canvas');
const ctx = canvas.getContext('2d', { willReadFrequently: true });

function sampleLuminance(rect) {
  const cw = canvas.width, ch = canvas.height;
  const x0 = Math.max(0, Math.floor(rect.x * cw));
  const y0 = Math.max(0, Math.floor(rect.y * ch));
  const x1 = Math.min(cw, Math.floor((rect.x + rect.w) * cw));
  const y1 = Math.min(ch, Math.floor((rect.y + rect.h) * ch));
  if (x1 <= x0 || y1 <= y0) return 0;
  let sum = 0, n = 0;
  const img = ctx.getImageData(x0, y0, x1 - x0, y1 - y0).data;
  const stride = 4 * 2; // sample every 2nd pixel for speed
  for (let i = 0; i < img.length; i += stride) {
    sum += 0.299 * img[i] + 0.587 * img[i + 1] + 0.114 * img[i + 2];
    n++;
  }
  return n ? sum / n : 0;
}

function detectTick() {
  if (!state.running) return;
  const vw = video.videoWidth, vh = video.videoHeight;
  if (!vw || !vh) return;

  // downscale draw for cheap sampling
  const targetW = 320;
  canvas.width = targetW;
  canvas.height = Math.round(targetW * vh / vw);
  try { ctx.drawImage(video, 0, 0, canvas.width, canvas.height); }
  catch { return; }

  const now = performance.now();
  const sens = state.settings.sensitivity;

  Object.values(state.detect).forEach(d => {
    const ab = d.ability;
    const lum = sampleLuminance(d.rect);
    d.lum = lum;

    // adaptive ready level
    if (d.readyLevel == null) d.readyLevel = lum;
    if (d.status === 'ready') {
      // track the bright/ready brightness, adapt slowly to lighting drift
      d.readyLevel = d.readyLevel * 0.9 + lum * 0.1;
    }
    const ref = Math.max(8, d.readyLevel);
    const ratio = lum / ref;

    // live meter (calibration aid): fill = brightness vs ready level
    if (d.meterEl) d.meterEl.style.width = Math.min(100, ratio * 100) + '%';

    if (d.status === 'ready') {
      // Detect activation: icon dims meaningfully for a few frames
      if (ratio < 1 - sens) {
        d.dropFrames++;
        if (d.dropFrames >= 3) startCooldown(d, ab, false);
      } else {
        d.dropFrames = 0;
      }
    } else { // cooling
      if (ab.mode === 'timer' && ab.cd) {
        // timed abilities become ready when the countdown finishes
        const remain = (d.cdEndsAt - now) / 1000;
        d.timerEl.textContent = remain > 0 ? Math.ceil(remain) : '';
        if (remain <= 0) becomeReady(d, ab);
      } else {
        // charge/resource abilities: ready when the icon lights back up
        const active = now - d.cooldownStartedAt;
        if (active > 800 && ratio > 1 - sens * 0.6) {
          d.riseFrames++;
          if (d.riseFrames >= 3) becomeReady(d, ab);
        } else {
          d.riseFrames = 0;
        }
      }
    }
  });
}

function startCooldown(d, ab, manual) {
  d.status = 'cooling';
  d.dropFrames = 0; d.riseFrames = 0;
  d.cooldownStartedAt = performance.now();
  d.el.classList.remove('ready'); d.el.classList.add('cooling');
  if (ab.mode === 'timer' && ab.cd) {
    d.cdEndsAt = performance.now() + ab.cd * 1000;
  } else {
    d.cdEndsAt = 0;
    d.timerEl.textContent = '';
  }
  if (!manual && state.settings.announceUse) speak(ab.name + ' used');
}

function becomeReady(d, ab) {
  const now = performance.now();
  d.status = 'ready';
  d.dropFrames = 0; d.riseFrames = 0;
  d.timerEl.textContent = '';
  d.el.classList.remove('cooling'); d.el.classList.add('ready');
  // reset the adaptive baseline toward the current (now-bright) reading
  d.readyLevel = d.lum;
  if (now - d.lastCallout > 700) {
    d.lastCallout = now;
    speak(ab.callout);
    flash(d.el);
  }
}

function flash(el) {
  el.animate(
    [{ boxShadow: '0 0 0 0 rgba(67,209,122,.9)' }, { boxShadow: '0 0 0 14px rgba(67,209,122,0)' }],
    { duration: 600, easing: 'ease-out' }
  );
}

/* ------------------------------------------------------------------ */
/* Baseline capture                                                   */
/* ------------------------------------------------------------------ */
function captureBaseline() {
  const vw = video.videoWidth, vh = video.videoHeight;
  if (!vw || !vh) { toast('Camera not ready yet.'); return; }
  const targetW = 320;
  canvas.width = targetW; canvas.height = Math.round(targetW * vh / vw);
  ctx.drawImage(video, 0, 0, canvas.width, canvas.height);
  Object.values(state.detect).forEach(d => {
    d.readyLevel = sampleLuminance(d.rect);
    d.status = 'ready';
    d.el.classList.remove('cooling'); d.el.classList.add('ready');
    d.timerEl.textContent = '';
  });
  toast('Baseline set — make sure all abilities are OFF cooldown right now.');
}

/* ------------------------------------------------------------------ */
/* Start / stop live                                                  */
/* ------------------------------------------------------------------ */
async function goLive() {
  unlockVoice();
  const ok = await startCamera();
  if (!ok) return;
  setupEl.style.display = 'none';
  liveEl.classList.add('active');
  state.running = true;
  buildROIs();
  markReadyAll();
  await requestWake();
  clearInterval(state.loopTimer);
  state.loopTimer = setInterval(detectTick, 90);
  // start in calibration mode the first time this hero has no saved ROIs
  const hadRois = !!getROIs(state.heroId);
  setCalibrating(!hadRois);
  if (!hadRois) toast('Drag each box onto its ability icon on the TV, then tap Calibrate to finish.');
}

function markReadyAll() {
  Object.values(state.detect).forEach(d => { d.status = 'ready'; d.el.classList.add('ready'); });
}

function exitLive() {
  state.running = false;
  clearInterval(state.loopTimer);
  stopCamera();
  releaseWake();
  liveEl.classList.remove('active');
  setupEl.style.display = '';
  buildHeroGrid();
}

function setCalibrating(on) {
  state.calibrating = on;
  liveEl.classList.toggle('calibrating', on);
  $('#calibrateBtn').classList.toggle('on', on);
  $('#calibrateBtn').textContent = on ? '✅ Done calibrating' : '🎚️ Calibrate';
  $('#liveHint').textContent = on
    ? 'Drag boxes onto each ability icon. Drag the yellow corner to resize.'
    : 'Watching for cooldowns. Tap a box to start its timer manually if needed.';
}

function updateHeroPill() {
  const h = HEROES[state.heroId];
  $('#heroName').textContent = h.name;
  $('#heroDot').style.background = h.color;
}

/* ------------------------------------------------------------------ */
/* Settings sheet                                                     */
/* ------------------------------------------------------------------ */
function openSettings() {
  buildAbilityList();
  $('#settingsHeroName').textContent = '· ' + HEROES[state.heroId].name;
  $('#voiceToggle').checked = state.settings.voice;
  $('#rateRange').value = state.settings.rate;
  $('#sensRange').value = state.settings.sensitivity;
  $('#announceUseToggle').checked = state.settings.announceUse;
  $('#wakeToggle').checked = state.settings.wake;
  $('#settingsSheet').classList.add('open');
}
function closeSettings() { $('#settingsSheet').classList.remove('open'); }

function buildAbilityList() {
  const list = $('#abilityList');
  list.innerHTML = '';
  getAbilities(state.heroId).forEach(ab => {
    const row = document.createElement('div');
    row.className = 'ability-row';
    const timed = ab.mode === 'timer' && ab.cd != null;
    row.innerHTML =
      `<input type="text" class="ar-key" value="${ab.key}" data-key="${ab.id}" maxlength="5" />` +
      `<div class="ar-main">` +
        `<div class="ar-name">${ab.name}${ab.approx ? '<span class="badge">approx</span>' : ''}</div>` +
        `<div class="ar-sub">${timed ? 'Cooldown timer' : 'Charge / resource — called out when it lights up'}</div>` +
      `</div>` +
      `<div class="ar-cd">` +
        (timed
          ? `<input type="number" min="1" max="120" step="0.5" value="${ab.cd}" data-cd="${ab.id}" /> <span style="color:var(--muted)">s</span>`
          : `<span style="color:var(--muted);font-size:13px">—</span>`) +
      `</div>`;
    list.appendChild(row);
  });

  list.querySelectorAll('input[data-cd]').forEach(inp => {
    inp.addEventListener('change', () => {
      const val = parseFloat(inp.value);
      if (!isNaN(val) && val > 0) {
        saveOverride(state.heroId, inp.dataset.cd, { cd: val });
        refreshAbilitiesLive();
      }
    });
  });
  list.querySelectorAll('input[data-key]').forEach(inp => {
    inp.addEventListener('change', () => {
      saveOverride(state.heroId, inp.dataset.key, { key: inp.value.trim() || '?' });
      refreshAbilitiesLive();
    });
  });
}

// Apply cd/label edits to the running detection without losing ROI positions.
function refreshAbilitiesLive() {
  const fresh = getAbilities(state.heroId);
  fresh.forEach(ab => {
    const d = state.detect[ab.id];
    if (!d) return;
    d.ability = ab;
    d.el.querySelector('.roi-key').textContent = ab.key;
    d.el.querySelector('.roi-label').textContent = ab.name;
  });
  state.abilities = fresh;
}

/* ------------------------------------------------------------------ */
/* Small helpers                                                      */
/* ------------------------------------------------------------------ */
function clamp(v, a, b) { return Math.max(a, Math.min(b, v)); }
let toastTimer = null;
function toast(msg) {
  toastEl.textContent = msg;
  toastEl.classList.add('show');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => toastEl.classList.remove('show'), 2600);
}

/* ------------------------------------------------------------------ */
/* Wire up controls                                                   */
/* ------------------------------------------------------------------ */
function bind() {
  $('#startBtn').addEventListener('click', goLive);
  $('#closeBtn').addEventListener('click', exitLive);
  $('#calibrateBtn').addEventListener('click', () => setCalibrating(!state.calibrating));
  $('#baselineBtn').addEventListener('click', captureBaseline);
  $('#testVoiceBtn').addEventListener('click', () => { unlockVoice(); speak('Voice test. Domain ready.'); });

  $('#settingsBtn').addEventListener('click', openSettings);
  document.querySelectorAll('[data-close-sheet]').forEach(b => b.addEventListener('click', closeSettings));
  $('#settingsSheet').addEventListener('click', e => { if (e.target.id === 'settingsSheet') closeSettings(); });

  const muteBtn = $('#muteBtn');
  const syncMute = () => { muteBtn.textContent = state.settings.voice ? '🔊' : '🔇'; muteBtn.classList.toggle('on', !state.settings.voice); };
  muteBtn.addEventListener('click', () => {
    state.settings.voice = !state.settings.voice;
    LS.set('rivals.settings', state.settings); syncMute();
    toast(state.settings.voice ? 'Voice on' : 'Voice muted');
  });
  syncMute();

  $('#voiceToggle').addEventListener('change', e => { state.settings.voice = e.target.checked; persistSettings(); syncMute(); });
  $('#rateRange').addEventListener('input', e => { state.settings.rate = parseFloat(e.target.value); persistSettings(); });
  $('#sensRange').addEventListener('input', e => { state.settings.sensitivity = parseFloat(e.target.value); persistSettings(); });
  $('#announceUseToggle').addEventListener('change', e => { state.settings.announceUse = e.target.checked; persistSettings(); });
  $('#wakeToggle').addEventListener('change', e => {
    state.settings.wake = e.target.checked; persistSettings();
    if (state.running) { state.settings.wake ? requestWake() : releaseWake(); }
  });

  $('#resetCdBtn').addEventListener('click', () => {
    localStorage.removeItem('rivals.cd.' + state.heroId);
    buildAbilityList(); refreshAbilitiesLive();
    toast('Cooldowns reset to defaults.');
  });
}
function persistSettings() { LS.set('rivals.settings', state.settings); }

/* ------------------------------------------------------------------ */
/* Init                                                               */
/* ------------------------------------------------------------------ */
buildHeroGrid();
bind();

// register service worker for add-to-home-screen / offline (optional)
if ('serviceWorker' in navigator) {
  navigator.serviceWorker.register('sw.js').catch(() => {});
}
