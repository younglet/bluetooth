/* gravity.js —— gravityball（设备端游戏）的 JS 移植：纯逻辑，浏览器 / Node 都能跑。
 *
 * 与 Python 版 gravityball_app/{scene,levels,maze}.py 一一对应：
 *   scene.py  -> class Game / class Level / class Mover
 *   levels.py -> LEVELS（14 关）
 *   maze.py   -> Rng / gen_maze / build_maze_level（LCG 完全复现，关卡和 Python 完全一致）
 *
 * 坐标系：左上原点，x 向右，y 向下（和设备端一样）。
 * 画布逻辑尺寸 240x320，顶部 28px 是 HUD 条。
 */
(function (global) {
  'use strict';

  // ---------------- 常量（对应 scene.py） ----------------
  const WIDTH = 240;
  const HEIGHT = 320;
  const TOP_BAR = 28;
  const PLAY_TOP = TOP_BAR;
  const R_BALL = 8;

  const GRAV_GAIN = 1100.0;   // 90° 倾角时的加速度 px/s^2
  const DAMPING = 1.6;        // 线性阻尼 (1/s)
  const RESTITUTION = 0.30;   // 撞墙弹性
  const WALL_FRICTION = 0.92; // 撞墙后切向速度保留
  const MAX_SPEED = 520.0;
  const SUBSTEP = 1.0 / 120.0;
  const ICE_DAMP = 0.06;

  const clamp = (v, a, b) => (v < a ? a : (v > b ? b : v));

  // ---------------- Mover（对应 scene.py 的 Mover） ----------------
  class Mover {
    constructor(x0, y0, x1, y1, w = 26, h = 14, speed = 3.0, phase = 0.0, kind = 'hazard') {
      this.kind = kind;      // 'hazard' 红机关（即死） / 'platform' 蓝平台（可站）
      this.x0 = x0; this.y0 = y0; this.x1 = x1; this.y1 = y1;
      this.w = w; this.h = h; this.speed = speed; this.phase = phase;
    }
    _u(t) {
      let p = (t / this.speed + this.phase) % 2.0;
      if (p < 0) p += 2.0;
      return p <= 1.0 ? p : 2.0 - p;
    }
    rectAt(t) {                       // 返回 [x, y, w, h]（左上角）
      const u = this._u(t);
      const cx = this.x0 + (this.x1 - this.x0) * u;
      const cy = this.y0 + (this.y1 - this.y0) * u;
      return [cx - this.w / 2.0, cy - this.h / 2.0, this.w, this.h];
    }
    velAt(t) {                        // 返回 [vx, vy] px/s
      let p = (t / this.speed + this.phase) % 2.0;
      if (p < 0) p += 2.0;
      const sign = p <= 1.0 ? 1.0 : -1.0;
      const k = sign / this.speed;
      return [(this.x1 - this.x0) * k, (this.y1 - this.y0) * k];
    }
  }

  // ---------------- Level ----------------
  class Level {
    constructor(name, walls, holes, stars, start, goal, par = 30.0,
                movers = [], spikes = [], boost = [], ice = []) {
      this.name = name;
      this.walls = walls;     // [x, y, w, h]
      this.holes = holes;     // [x, y, r]
      this.stars = stars;     // [x, y]
      this.start = start;     // [x, y]
      this.goal = goal;       // [x, y, w, h]
      this.par = par;
      this.movers = movers;
      this.spikes = spikes;   // [x, y, r]
      this.boost = boost;     // [x, y, w, h, factor]
      this.ice = ice;         // [x, y, w, h]
    }
  }

  // ---------------- Game（对应 scene.py 的 Game） ----------------
  class Game {
    constructor(level) {
      this.level = level;
      this.reset();
    }

    reset() {
      this.x = this.level.start[0];
      this.y = this.level.start[1];
      this.vx = 0; this.vy = 0;
      this.collected = this.level.stars.map(() => false);
      this.starsLeft = this.level.stars.length;
      this.state = 'play';      // play / dead / win
      this.time = 0;
      this.deadTimer = 0;
      this.winTimer = 0;
      this.events = [];
      this.impact = 0;
      this.moverRects = [];
      this.moverVels = [];
      this.riding = -1;
      this.stuckTime = 0;
      this._lastPx = this.x;
      this._lastPy = this.y;
      this.zone = 'normal';
    }

    step(dt, gx, gy) {
      if (this.state !== 'play') {
        if (this.state === 'dead') this.deadTimer += dt;
        else if (this.state === 'win') this.winTimer += dt;
        return;
      }
      this.time += dt;
      this.events = [];
      this.impact = 0;
      this.moverRects = this.level.movers.map(m => m.rectAt(this.time));
      this.moverVels = this.level.movers.map(m => m.velAt(this.time));
      let remaining = dt;
      while (remaining > 1e-6) {
        const h = remaining > SUBSTEP ? SUBSTEP : remaining;
        remaining -= h;
        this._integrate(h, gx, gy);
        if (this.state !== 'play') break;
      }
      this._watchdog(dt, gx, gy);
    }

    _watchdog(dt, gx, gy) {
      const moved = Math.abs(this.x - this._lastPx) + Math.abs(this.y - this._lastPy);
      this._lastPx = this.x;
      this._lastPy = this.y;
      const tilt = Math.sqrt(gx * gx + gy * gy);
      if (tilt > 180.0 && moved < 0.6) {
        this.stuckTime += dt;
        if (this.stuckTime > 2.5) {
          this.stuckTime = 0;
          const k = 70.0 / Math.max(1.0, tilt);
          this.vx += gx * k + 30.0;
          this.vy += gy * k - 30.0;
          this.events.push(['unstick', 0]);
        }
      } else {
        this.stuckTime = 0;
      }
    }

    _zoneAt(x, y) {
      if (this.riding >= 0) return ['normal', 1.0];
      for (const [bx, by, bw, bh, f] of this.level.boost) {
        if (bx <= x && x <= bx + bw && by <= y && y <= by + bh) return ['boost', f];
      }
      for (const [ix, iy, iw, ih] of this.level.ice) {
        if (ix <= x && x <= ix + iw && iy <= y && y <= iy + ih) return ['ice', 1.0];
      }
      return ['normal', 1.0];
    }

    _integrate(h, gx, gy) {
      const [kind, factor] = this._zoneAt(this.x, this.y);
      this.zone = kind;
      const damp = DAMPING * (kind === 'ice' ? ICE_DAMP : 1.0);

      let ax = gx - damp * this.vx;
      let ay = gy - damp * this.vy;
      if (kind === 'boost') {
        ax += gx * (factor - 1.0);
        ay += gy * (factor - 1.0);
      }
      this.vx += ax * h;
      this.vy += ay * h;

      const sp = Math.sqrt(this.vx * this.vx + this.vy * this.vy);
      if (sp > MAX_SPEED) {
        const k = MAX_SPEED / sp;
        this.vx *= k; this.vy *= k;
      }

      this.x += this.vx * h;
      this.y += this.vy * h;

      this._collideWalls();
      this._collidePlatforms();
      this._checkStars();
      this._checkHoles();
      this._checkSpikes();
      this._checkMovers();
      this._checkGoal();
    }

    _collideRect(rx, ry, rw, rh) {
      const r = R_BALL;
      const cx = clamp(this.x, rx, rx + rw);
      const cy = clamp(this.y, ry, ry + rh);
      const dx = this.x - cx;
      const dy = this.y - cy;
      const d2 = dx * dx + dy * dy;
      if (d2 > r * r) return false;

      let nx, ny, pen;
      if (d2 > 1e-9) {
        const d = Math.sqrt(d2);
        nx = dx / d; ny = dy / d;
        pen = r - d;
      } else {
        const dl = this.x - rx;
        const dr = rx + rw - this.x;
        const dt = this.y - ry;
        const db = ry + rh - this.y;
        const m = Math.min(dl, dr, dt, db);
        if (m === dl) { nx = -1; ny = 0; pen = r + dl; }
        else if (m === dr) { nx = 1; ny = 0; pen = r + dr; }
        else if (m === dt) { nx = 0; ny = -1; pen = r + dt; }
        else { nx = 0; ny = 1; pen = r + db; }
      }

      this.x += nx * pen;
      this.y += ny * pen;

      const vn = this.vx * nx + this.vy * ny;
      const tx = -ny, ty = nx;
      let vt = this.vx * tx + this.vy * ty;
      let nvn = vn;
      if (nvn < 0) {
        if (-nvn > this.impact) this.impact = -nvn;
        nvn = -nvn * RESTITUTION;
      }
      vt *= WALL_FRICTION;
      this.vx = nx * nvn + tx * vt;
      this.vy = ny * nvn + ty * vt;
      return true;
    }

    _collideWalls() {
      for (const [rx, ry, rw, rh] of this.level.walls) this._collideRect(rx, ry, rw, rh);
      const r = R_BALL;
      if (this.x < r) { this.x = r; this.vx = -this.vx * RESTITUTION; }
      else if (this.x > WIDTH - r) { this.x = WIDTH - r; this.vx = -this.vx * RESTITUTION; }
      if (this.y < PLAY_TOP + r) { this.y = PLAY_TOP + r; this.vy = -this.vy * RESTITUTION; }
      else if (this.y > HEIGHT - r) { this.y = HEIGHT - r; this.vy = -this.vy * RESTITUTION; }
    }

    _checkStars() {
      for (let i = 0; i < this.level.stars.length; i++) {
        if (this.collected[i]) continue;
        const [sx, sy] = this.level.stars[i];
        const dx = this.x - sx, dy = this.y - sy;
        if (dx * dx + dy * dy < 144) {
          this.collected[i] = true;
          this.starsLeft--;
          this.events.push(['star', i]);
        }
      }
    }

    _checkHoles() {
      if (this.riding >= 0) return;
      for (const [hx, hy, hr] of this.level.holes) {
        const dx = this.x - hx, dy = this.y - hy;
        const rr = hr - 2;
        if (dx * dx + dy * dy < rr * rr) {
          this.state = 'dead'; this.deadTimer = 0;
          this.events.push(['hole', 0]);
          return;
        }
      }
    }

    _collidePlatforms() {
      this.riding = -1;
      for (let i = 0; i < this.level.movers.length; i++) {
        const m = this.level.movers[i];
        if (m.kind !== 'platform') continue;
        if (i >= this.moverRects.length) continue;
        const [rx, ry, rw, rh] = this.moverRects[i];
        if (this._collideRect(rx, ry, rw, rh)) {
          if (this.y < ry + rh / 2.0) {
            this.riding = i;
            const [vx, vy] = this.moverVels[i];
            this.x += vx * SUBSTEP;
            if (vy < 0) this.vy += vy * 0.5;
          }
        }
      }
    }

    _overlapsRect(rx, ry, rw, rh) {
      const r = R_BALL;
      const cx = clamp(this.x, rx, rx + rw);
      const cy = clamp(this.y, ry, ry + rh);
      const dx = this.x - cx, dy = this.y - cy;
      return dx * dx + dy * dy <= r * r;
    }

    _checkSpikes() {
      if (this.riding >= 0) return;
      for (const [sx, sy, sr] of this.level.spikes) {
        const dx = this.x - sx, dy = this.y - sy;
        const rr = sr + 4;
        if (dx * dx + dy * dy < rr * rr) {
          this.state = 'dead'; this.deadTimer = 0;
          this.events.push(['spike', 0]);
          return;
        }
      }
    }

    _checkMovers() {
      for (let i = 0; i < this.moverRects.length; i++) {
        const [rx, ry, rw, rh] = this.moverRects[i];
        if (i < this.level.movers.length && this.level.movers[i].kind !== 'hazard') continue;
        if (this._overlapsRect(rx, ry, rw, rh)) {
          this.state = 'dead'; this.deadTimer = 0;
          this.events.push(['hazard', 0]);
          return;
        }
      }
    }

    _checkGoal() {
      if (this.starsLeft > 0) return;
      const [gx, gy, gw, gh] = this.level.goal;
      if (gx <= this.x && this.x <= gx + gw && gy <= this.y && this.y <= gy + gh) {
        this.state = 'win'; this.winTimer = 0;
        this.events.push(['win', 0]);
      }
    }

    levelScore() {
      const timeBonus = Math.max(0, Math.trunc((this.level.par - this.time) * 10));
      return this.level.stars.length * 100 + timeBonus;
    }
  }

  // ---------------- 迷宫生成（对应 maze.py） ----------------
  const DELTAS = [[0, -1], [1, 0], [0, 1], [-1, 0]];

  class Rng {
    // 与 Python 版完全一致（LCG）；Python 用大整数，这里用 BigInt 保精度
    constructor(seed) {
      let s = (BigInt(Math.trunc(seed)) * 2654435761n + 12345n) & 0x7FFFFFFFn;
      this.s = Number(s);
    }
    below(n) {
      let s = (1103515245n * BigInt(this.s) + 12345n) & 0x7FFFFFFFn;
      this.s = Number(s);
      return Math.floor(this.s / 256) % Math.max(1, n);
    }
  }

  function genMaze(cols, rows, seed, cell = 40, ox = 20, oy = 40, wallT = 6) {
    const n = cols * rows;
    const openDirs = [];
    for (let i = 0; i < n; i++) openDirs.push([]);
    const visited = new Array(n).fill(false);
    const stack = [0];
    visited[0] = true;
    const rng = new Rng(seed);
    while (stack.length) {
      const cur = stack[stack.length - 1];
      const c = cur % cols, r = Math.floor(cur / cols);
      const cands = [];
      for (let d = 0; d < 4; d++) {
        const [dc, dr] = DELTAS[d];
        const nc = c + dc, nr = r + dr;
        if (nc >= 0 && nc < cols && nr >= 0 && nr < rows) {
          const ni = nr * cols + nc;
          if (!visited[ni]) cands.push([d, ni]);
        }
      }
      if (!cands.length) { stack.pop(); continue; }
      const [d, ni] = cands[rng.below(cands.length)];
      openDirs[cur].push(d);
      openDirs[ni].push((d + 2) % 4);
      visited[ni] = true;
      stack.push(ni);
    }

    const walls = [], centers = [];
    for (let r = 0; r < rows; r++) {
      for (let c = 0; c < cols; c++) {
        const i = r * cols + c;
        const x = ox + c * cell;
        const y = oy + r * cell;
        centers.push([x + Math.floor(cell / 2), y + Math.floor(cell / 2)]);
        const dirs = openDirs[i];
        if (dirs.indexOf(0) < 0) walls.push([x, y, cell, wallT]);
        if (dirs.indexOf(3) < 0) walls.push([x, y, wallT, cell]);
        if (r === rows - 1 && dirs.indexOf(2) < 0) walls.push([x, y + cell - wallT, cell, wallT]);
        if (c === cols - 1 && dirs.indexOf(1) < 0) walls.push([x + cell - wallT, y, wallT, cell]);
      }
    }
    return { walls, centers, openDirs };
  }

  function bfsDistances(cols, rows, openDirs, start = 0) {
    const dist = new Array(cols * rows).fill(-1);
    dist[start] = 0;
    const q = [start];
    let head = 0;
    while (head < q.length) {
      const cur = q[head++];
      const c = cur % cols, r = Math.floor(cur / cols);
      for (const d of openDirs[cur]) {
        const [dc, dr] = DELTAS[d];
        const ni = (r + dr) * cols + (c + dc);
        if (dist[ni] < 0) { dist[ni] = dist[cur] + 1; q.push(ni); }
      }
    }
    return dist;
  }

  function buildMazeLevel(name, cols, rows, seed, nStars = 4, nHoles = 3,
                         par = 70.0, cell = 40, ox = 20, oy = 40, startCell = 0) {
    const { walls, centers, openDirs } = genMaze(cols, rows, seed, cell, ox, oy);
    const dist = bfsDistances(cols, rows, openDirs, startCell);

    let far = 0, best = -1;
    for (let i = 0; i < cols * rows; i++) {
      if (i === startCell) continue;
      if (dist[i] > best) { best = dist[i]; far = i; }
    }
    const [gx, gy] = centers[far];
    const goal = [gx - 15, gy - 15, 30, 30];

    const order = [];
    for (let i = 0; i < cols * rows; i++) order.push(i);
    order.sort((a, b) => (dist[b] - dist[a]) || (a - b));

    const starCells = [];
    for (const i of order) {
      if (i === startCell || i === far) continue;
      const c = i % cols, r = Math.floor(i / cols);
      let ok = true;
      for (const s of starCells) {
        const sc = s % cols, sr = Math.floor(s / cols);
        if (Math.abs(c - sc) + Math.abs(r - sr) < 2) { ok = false; break; }
      }
      if (ok) starCells.push(i);
      if (starCells.length >= nStars) break;
    }
    const stars = starCells.map(i => centers[i]);

    const dead = [];
    for (let i = 0; i < cols * rows; i++) {
      if (i === startCell || i === far) continue;
      if (openDirs[i].length !== 1) continue;
      if (starCells.indexOf(i) >= 0) continue;
      dead.push(i);
    }
    const holes = [];
    if (dead.length) {
      const step = Math.max(1, Math.floor(dead.length / Math.max(1, nHoles)));
      for (let k = 0; k < dead.length; k += step) {
        if (holes.length >= nHoles) break;
        const c = centers[dead[k]];
        holes.push([c[0], c[1], 10]);
      }
    }

    return new Level(name, walls, holes, stars, centers[startCell], goal, par);
  }

  // ---------------- 关卡数据（对应 levels.py） ----------------
  const T = 6;
  const hwall = (x, y, w, t = T) => [x, y, w, t];
  const vwall = (x, y, h, t = T) => [x, y, t, h];

  const LEVELS = [
    new Level('L1 一击必过', [], [[150, 170, 13]], [], [120, 60], [100, 282, 40, 30], 15.0),

    new Level('L2 绕个洞', [hwall(0, 150, 170)], [[80, 240, 13]], [], [40, 60], [186, 282, 40, 30], 22.0),

    new Level('L3 热身', [
      hwall(0, 96, 168), hwall(72, 168, 168), vwall(48, 174, 90), hwall(48, 264, 96),
    ], [[128, 138, 12]], [[204, 62], [96, 112], [24, 232]], [120, 52], [188, 282, 44, 30], 35.0),

    new Level('L4 之字', [
      hwall(0, 90, 170), hwall(70, 155, 170), hwall(0, 220, 170),
    ], [[120, 122, 11], [120, 188, 11], [185, 268, 11]],
      [[205, 60], [40, 122], [205, 188], [40, 268]], [30, 52], [188, 282, 44, 30], 50.0),

    new Level('L5 回廊', [
      hwall(0, 76, 150), hwall(90, 128, 150), hwall(0, 180, 150), hwall(90, 232, 150),
    ], [[110, 102, 11], [110, 154, 11], [110, 206, 11], [140, 275, 11]],
      [[200, 50], [45, 100], [200, 152], [45, 204], [200, 275]],
      [200, 46], [6, 282, 40, 30], 65.0),

    new Level('L6 险径', [
      hwall(0, 70, 140), hwall(100, 116, 140), hwall(0, 162, 140),
      hwall(100, 208, 140), hwall(0, 254, 140),
    ], [[165, 93, 10], [60, 139, 10], [165, 185, 10], [60, 231, 10], [150, 285, 10]],
      [[200, 48], [45, 93], [200, 139], [45, 185], [200, 231]],
      [30, 46], [8, 286, 38, 28], 80.0),

    new Level('L7 红色机关', [
      hwall(0, 84, 150), hwall(90, 140, 150), hwall(0, 196, 150), hwall(90, 252, 150),
    ], [[60, 60, 11], [185, 168, 11]],
      [[205, 50], [195, 112], [55, 168], [60, 224]],
      [200, 48], [6, 282, 40, 30], 80.0,
      [
        new Mover(30, 112, 130, 112, 26, 14, 3.4, 0.0),
        new Mover(120, 146, 120, 190, 26, 14, 2.8, 0.35),
        new Mover(110, 224, 210, 224, 26, 14, 3.0, 0.6),
      ]),

    new Level('L8 地刺', [
      hwall(0, 90, 160), hwall(80, 150, 160), hwall(0, 210, 160),
    ], [[60, 120, 11], [120, 250, 11]],
      [[60, 50], [200, 120], [120, 180], [180, 250]],
      [200, 48], [6, 282, 40, 30], 75.0,
      [], [[120, 60, 6], [60, 180, 6], [180, 180, 6]]),

    new Level('L9 机关地刺', [
      hwall(0, 78, 130), hwall(110, 134, 130), hwall(0, 190, 130), hwall(110, 246, 130),
    ], [[200, 106, 11], [60, 218, 11], [190, 285, 11]],
      [[205, 50], [60, 162], [110, 218], [150, 300]],
      [205, 48], [6, 282, 40, 30], 95.0,
      [
        new Mover(20, 106, 120, 106, 26, 14, 2.6, 0.0),
        new Mover(170, 140, 170, 242, 26, 14, 2.4, 0.5),
        new Mover(110, 218, 220, 218, 26, 14, 3.0, 0.25),
        new Mover(20, 290, 120, 290, 26, 14, 3.4, 0.6),
      ],
      [[150, 60, 6], [90, 162, 6]], [], []),

    buildMazeLevel('L10 迷宫', 5, 7, 20260210, 5, 3, 110.0, 36, 20, 36),

    new Level('L11 蓝桥', [
      hwall(0, 96, 60), hwall(180, 96, 60),
    ], [[120, 200, 46], [40, 300, 11], [200, 300, 11]],
      [[30, 60], [210, 60], [120, 130]],
      [120, 46], [120, 288, 44, 26], 70.0,
      [new Mover(40, 190, 200, 190, 56, 12, 3.0, 0.0, 'platform')]),

    new Level('L12 加速带', [
      hwall(0, 120, 150), hwall(90, 210, 150),
    ], [[60, 260, 11], [200, 260, 11]],
      [[60, 70], [150, 165], [210, 190], [120, 300]],
      [30, 46], [150, 288, 44, 26], 85.0,
      [], [[60, 165, 6], [30, 300, 6]],
      [[0, 30, 240, 26, 2.4], [150, 130, 90, 26, 2.2]],
      [[0, 250, 90, 46]]),

    new Level('L13 冰桥', [
      hwall(0, 86, 140), hwall(100, 150, 140), hwall(0, 214, 140),
    ], [[120, 118, 13], [120, 182, 13], [180, 296, 12]],
      [[200, 60], [60, 160], [200, 224], [60, 250]],
      [30, 46], [200, 288, 40, 26], 100.0,
      [
        new Mover(150, 240, 30, 240, 60, 12, 2.6, 0.0, 'platform'),
        new Mover(30, 118, 210, 118, 26, 13, 3.2, 0.4),
      ],
      [[40, 118, 6], [200, 182, 6]], [],
      [[0, 250, 120, 46], [150, 96, 90, 46]]),

    new Level('L14 终局', [
      hwall(0, 76, 120), hwall(120, 132, 120), hwall(0, 188, 120), hwall(120, 244, 120),
    ], [[60, 104, 11], [180, 160, 11], [60, 216, 11], [180, 272, 11]],
      [[210, 50], [60, 160], [200, 190], [60, 290]],
      [30, 46], [120, 292, 44, 24], 120.0,
      [
        new Mover(20, 104, 110, 104, 26, 13, 2.4, 0.0),
        new Mover(150, 160, 150, 216, 26, 13, 2.0, 0.5),
        new Mover(130, 272, 220, 272, 60, 12, 2.8, 0.2, 'platform'),
      ],
      [[200, 100, 6], [40, 160, 6], [200, 216, 6]],
      [[0, 34, 240, 22, 2.0]],
      [[0, 292, 96, 24]]),
  ];

  // ---------------- 导出 ----------------
  global.GB = {
    WIDTH, HEIGHT, TOP_BAR, PLAY_TOP, R_BALL,
    GRAV_GAIN, DAMPING, RESTITUTION, WALL_FRICTION, MAX_SPEED, SUBSTEP, ICE_DAMP,
    Mover, Level, Game, Rng, genMaze, bfsDistances, buildMazeLevel,
    LEVELS, clamp,
  };
})(typeof window !== 'undefined' ? window : globalThis);
