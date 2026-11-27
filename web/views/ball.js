/* views/ball.js —— 「重力小球」互动的画面（view）
 *
 * 一个网页互动 = 一个设备脚本 + 一套协议 + 一个画面。
 * 本文件只负责：把协议帧变成画面（物理在 gravity.js，纯逻辑，可在 Node 里测）。
 *
 * 契约（app.js 调用）：
 *   window.view = {
 *     onFrame(frame),     收到业务帧时调用
 *     update(dt),         每帧推进逻辑
 *     draw(),             每帧绘制
 *   }
 */
(function (global) {
  'use strict';

  const GB = global.GB;

  let idx = 0, game = new GB.Game(GB.LEVELS[0]);
  let state = 'play', deadAt = 0, clearAt = 0, score = 0;
  let msgText = '', msgUntil = 0;
  let tilt = { gx: 0, gy: 0 };

  // 键盘也能玩（没设备时用）
  const keys = {};
  document.addEventListener('keydown', (e) => {
    if (['ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight'].indexOf(e.key) >= 0) e.preventDefault();
    keys[e.key] = true;
    if (e.key === 'r' || e.key === 'R') { game.reset(); state = 'play'; msgText = ''; }
  });
  document.addEventListener('keyup', (e) => { keys[e.key] = false; });

  function keyboardTilt() {
    let gx = 0, gy = 0;
    if (keys['ArrowLeft']) gx -= 1;
    if (keys['ArrowRight']) gx += 1;
    if (keys['ArrowUp']) gy -= 1;
    if (keys['ArrowDown']) gy += 1;
    return [gx, gy];
  }

  // ---------------- 画布 ----------------
  const cv = document.getElementById('game');
  const ctx = cv.getContext('2d');
  const CSS_W = 372, SCALE = CSS_W / GB.WIDTH;

  function fitCanvas() {
    const dpr = window.devicePixelRatio || 1;
    cv.width = Math.round(GB.WIDTH * SCALE * dpr);
    cv.height = Math.round(GB.HEIGHT * SCALE * dpr);
    cv.style.width = CSS_W + 'px';
    cv.style.height = (GB.HEIGHT * SCALE) + 'px';
    ctx.setTransform(SCALE * dpr, 0, 0, SCALE * dpr, 0, 0);
  }
  fitCanvas();
  window.addEventListener('resize', fitCanvas);

  const C = {
    bg: '#071727', hud: '#0B2233', edge: '#1D4A63', wall: '#14374F', wallEdge: '#3E9FB5',
    hole: '#03080F', holeEdge: '#1D4A63', star: '#FFC857', starEdge: '#FFB454',
    goal: '#10382C', goalEdge: '#4BE3A0', ball: '#7BF9F6', ballEdge: '#FFFFFF',
    ink: '#7BF9F6', hazard: '#D32F2F', hazardEdge: '#FF5252',
    spike: '#8E1111', spikeEdge: '#FF8A80', platform: '#1E5A99', platformEdge: '#4FC3F7',
    boost: '#5A4410', boostEdge: '#FFC857', ice: '#1B3E52', iceEdge: '#7BF9F6',
  };

  function roundRect(x, y, w, h, r) {
    ctx.beginPath();
    ctx.moveTo(x + r, y);
    ctx.arcTo(x + w, y, x + w, y + h, r);
    ctx.arcTo(x + w, y + h, x, y + h, r);
    ctx.arcTo(x, y + h, x, y, r);
    ctx.arcTo(x, y, x + w, y, r);
    ctx.closePath();
  }

  function drawStar(x, y, r) {
    ctx.beginPath();
    for (let i = 0; i < 10; i++) {
      const rr = i % 2 === 0 ? r : r * 0.45;
      const a = -Math.PI / 2 + i * Math.PI / 5;
      const px = x + Math.cos(a) * rr, py = y + Math.sin(a) * rr;
      i === 0 ? ctx.moveTo(px, py) : ctx.lineTo(px, py);
    }
    ctx.closePath();
    ctx.fillStyle = C.star; ctx.fill();
    ctx.strokeStyle = C.starEdge; ctx.lineWidth = 1; ctx.stroke();
  }

  function draw() {
    const L = game.level;
    ctx.clearRect(0, 0, GB.WIDTH, GB.HEIGHT);
    ctx.fillStyle = C.bg;
    ctx.fillRect(0, 0, GB.WIDTH, GB.HEIGHT);

    // 顶部 HUD：关卡名 + 星星
    ctx.fillStyle = C.hud;
    ctx.fillRect(0, 0, GB.WIDTH, GB.TOP_BAR);
    ctx.strokeStyle = C.edge; ctx.lineWidth = 1;
    ctx.strokeRect(0.5, 0.5, GB.WIDTH - 1, GB.TOP_BAR - 1);
    ctx.fillStyle = C.ink; ctx.font = 'bold 13px "Segoe UI",sans-serif';
    ctx.textBaseline = 'middle';
    ctx.fillText(L.name.slice(0, 8), 6, GB.TOP_BAR / 2);
    ctx.textAlign = 'right';
    ctx.fillStyle = C.star;
    ctx.fillText('★ ' + (L.stars.length - game.starsLeft) + '/' + L.stars.length,
                 GB.WIDTH - 6, GB.TOP_BAR / 2);
    ctx.textAlign = 'left';

    for (const [x, y, w, h] of L.ice) {
      ctx.fillStyle = C.ice; ctx.fillRect(x, y, w, h);
      ctx.strokeStyle = C.iceEdge; ctx.strokeRect(x + .5, y + .5, w - 1, h - 1);
    }
    for (const [x, y, w, h] of L.boost) {
      ctx.fillStyle = C.boost; ctx.fillRect(x, y, w, h);
      ctx.strokeStyle = C.boostEdge; ctx.strokeRect(x + .5, y + .5, w - 1, h - 1);
      ctx.beginPath();
      const ax = x + w / 2, ay = y + h / 2;
      ctx.moveTo(ax - 10, ay); ctx.lineTo(ax + 8, ay);
      ctx.moveTo(ax + 3, ay - 4); ctx.lineTo(ax + 8, ay); ctx.lineTo(ax + 3, ay + 4);
      ctx.stroke();
    }
    for (const [x, y, r] of L.holes) {
      ctx.beginPath(); ctx.arc(x, y, r, 0, Math.PI * 2);
      ctx.fillStyle = C.hole; ctx.fill();
      ctx.strokeStyle = C.holeEdge; ctx.lineWidth = 2; ctx.stroke();
    }
    for (const [x, y, w, h] of L.walls) {
      ctx.fillStyle = C.wall; ctx.fillRect(x, y, w, h);
      ctx.strokeStyle = C.wallEdge; ctx.lineWidth = 1;
      ctx.strokeRect(x + .5, y + .5, w - 1, h - 1);
    }
    const [gx, gy, gw, gh] = L.goal;
    ctx.fillStyle = C.goal; ctx.fillRect(gx, gy, gw, gh);
    ctx.strokeStyle = C.goalEdge; ctx.lineWidth = 2;
    ctx.strokeRect(gx + 1, gy + 1, gw - 2, gh - 2);
    for (const [sx, sy, sr] of L.spikes) {
      ctx.beginPath(); ctx.arc(sx, sy, sr, 0, Math.PI * 2);
      ctx.fillStyle = C.spike; ctx.fill();
      ctx.strokeStyle = C.spikeEdge; ctx.lineWidth = 1.5; ctx.stroke();
    }
    game.moverRects.forEach((rc, i) => {
      const m = L.movers[i];
      const [x, y, w, h] = rc;
      ctx.fillStyle = m.kind === 'platform' ? C.platform : C.hazard;
      roundRect(x, y, w, h, 3); ctx.fill();
      ctx.strokeStyle = m.kind === 'platform' ? C.platformEdge : C.hazardEdge;
      ctx.lineWidth = 2; ctx.stroke();
    });
    L.stars.forEach((s, i) => { if (!game.collected[i]) drawStar(s[0], s[1], 7); });

    const bx = game.x, by = game.y;
    const g = ctx.createRadialGradient(bx - 2.5, by - 3, 1, bx, by, GB.R_BALL);
    g.addColorStop(0, '#ffffff'); g.addColorStop(0.35, C.ball); g.addColorStop(1, '#2b9fb0');
    ctx.beginPath(); ctx.arc(bx, by, GB.R_BALL, 0, Math.PI * 2);
    ctx.fillStyle = g; ctx.fill();
    ctx.strokeStyle = C.ballEdge; ctx.lineWidth = 1; ctx.stroke();

    if (msgText) {
      ctx.fillStyle = 'rgba(4,18,30,0.82)';
      ctx.fillRect(0, 140, GB.WIDTH, 40);
      ctx.fillStyle = C.ink; ctx.font = 'bold 16px "Segoe UI","Microsoft YaHei",sans-serif';
      ctx.textAlign = 'center';
      ctx.fillText(msgText, GB.WIDTH / 2, 160);
      ctx.textAlign = 'left';
    }
  }

  // ---------------- 音效 ----------------
  let actx = null;
  function beep(freq, dur, type, vol) {
    try {
      if (!actx) actx = new (window.AudioContext || window.webkitAudioContext)();
      const o = actx.createOscillator(), g = actx.createGain();
      o.type = type || 'sine'; o.frequency.value = freq;
      g.gain.setValueAtTime(vol || 0.08, actx.currentTime);
      g.gain.exponentialRampToValueAtTime(0.0001, actx.currentTime + dur);
      o.connect(g); g.connect(actx.destination);
      o.start(); o.stop(actx.currentTime + dur);
    } catch (e) { /* 静音 */ }
  }
  const SFX = {
    star: () => { beep(880, 0.12, 'sine', 0.09); setTimeout(() => beep(1320, 0.14), 90); },
    dead: () => beep(300, 0.35, 'sawtooth', 0.07),
    win: () => { [523, 659, 784, 1046].forEach((f, i) => setTimeout(() => beep(f, 0.16), i * 110)); },
  };

  // ---------------- 对外契约 ----------------
  global.view = {
    onFrame(frame) {
      if (frame.kind === 'tilt') { tilt.gx = frame.gx; tilt.gy = frame.gy; }
    },
    update(dt, now) {
      const [kx, ky] = keyboardTilt();
      const useKey = kx !== 0 || ky !== 0;
      const gx = (useKey ? kx : tilt.gx) * GB.GRAV_GAIN;
      const gy = (useKey ? ky : tilt.gy) * GB.GRAV_GAIN;

      if (state === 'play') {
        game.step(dt, gx, gy);
        for (const [kind] of game.events) {
          if (kind === 'star') SFX.star();
          else if (kind === 'hole' || kind === 'spike' || kind === 'hazard') SFX.dead();
          else if (kind === 'win') SFX.win();
        }
        if (game.state === 'dead') {
          state = 'dead'; deadAt = now;
          msgText = '掉下去了，马上重来'; msgUntil = now + 1200;
        } else if (game.state === 'win') {
          state = 'clear'; clearAt = now;
          score += game.levelScore();
          msgText = '过关！' + game.levelScore() + ' 分'; msgUntil = now + 1500;
        }
      } else if (state === 'dead') {
        if (now - deadAt > 1200) { game.reset(); state = 'play'; msgText = ''; }
      } else if (state === 'clear') {
        if (now - clearAt > 1500) {
          idx = (idx + 1 < GB.LEVELS.length) ? idx + 1 : 0;
          game = new GB.Game(GB.LEVELS[idx]);
          state = 'play'; msgText = '';
        }
      }
      if (msgText && now > msgUntil) msgText = '';
    },
    draw,
  };
})(typeof window !== 'undefined' ? window : globalThis);
