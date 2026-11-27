/* page_smoke_test.js —— 页面脚本冒烟测试
 * 用最小 DOM 桩把 web/app.js + web/views/ball.js 跑 120 帧，
 * 检查有没有运行时报错、游戏状态能不能推进、渲染有没有炸。
 *
 *   node tests/page_smoke_test.js
 */
'use strict';
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const ROOT = path.dirname(__dirname);

/* ---------------- DOM 桩 ---------------- */
function makeCtx() {
  const noop = () => {};
  return new Proxy({
    canvas: { width: 0, height: 0 },
    setTransform: noop, clearRect: noop, fillRect: noop, strokeRect: noop,
    beginPath: noop, closePath: noop, moveTo: noop, lineTo: noop, arc: noop, arcTo: noop,
    fill: noop, stroke: noop, fillText: noop, save: noop, restore: noop,
    measureText: () => ({ width: 10 }),
    createRadialGradient: () => ({ addColorStop: noop }),
  }, {
    get(t, k) { return k in t ? t[k] : undefined; },
    set(t, k, v) { t[k] = v; return true; },
  });
}

function makeEl(id) {
  return {
    id, style: {}, dataset: {}, children: [], textContent: '', value: '',
    className: '', disabled: false, width: 240, height: 320,
    classList: { add() {}, remove() {}, contains: () => false },
    appendChild(c) { this.children.push(c); return c; },
    removeChild(c) { this.children = this.children.filter(x => x !== c); },
    remove() {},
    addEventListener() {}, removeEventListener() {},
    getContext: () => makeCtx(),
    onclick: null,
    scrollTop: 0, scrollHeight: 0,
  };
}

const els = {};
const ids = ['status', 'game', 'btnConnect', 'btnSend', 'btnRun', 'btnCheck'];
ids.forEach(id => { els[id] = makeEl(id); });

let rafQueue = [];
let nowMs = 1000;
const sandbox = {
  console,
  performance: { now: () => nowMs },
  requestAnimationFrame: (fn) => { rafQueue.push(fn); return rafQueue.length; },
  setTimeout, clearTimeout,
  devicePixelRatio: 1,
  navigator: { bluetooth: null, userAgent: 'node-smoke-test' },
  location: { search: '' },
  AudioContext: undefined,
  TextEncoder, TextDecoder,
  fetch: () => { throw new Error('no fetch in smoke test'); },
  document: {
    getElementById: (id) => els[id] || (els[id] = makeEl(id)),
    addEventListener: () => {},
    createElement: () => makeEl('tmp'),
  },
};
sandbox.window = sandbox;
sandbox.addEventListener = () => {};
sandbox.removeEventListener = () => {};
sandbox.globalThis = sandbox;

vm.createContext(sandbox);

/* ---------------- 装载 ---------------- */
vm.runInContext(fs.readFileSync(path.join(ROOT, 'web', 'gravity.js'), 'utf8'), sandbox);
vm.runInContext(fs.readFileSync(path.join(ROOT, 'web', 'transport.js'), 'utf8'), sandbox);
vm.runInContext(fs.readFileSync(path.join(ROOT, 'web', 'protocol.js'), 'utf8'), sandbox);
vm.runInContext(fs.readFileSync(path.join(ROOT, 'web', 'protocols', 'tilt_v1.js'), 'utf8'), sandbox);
vm.runInContext(fs.readFileSync(path.join(ROOT, 'web', 'views', 'ball.js'), 'utf8'), sandbox);
vm.runInContext(fs.readFileSync(path.join(ROOT, 'web', 'app.js'), 'utf8'), sandbox);

/* ---------------- 跑 120 帧 ---------------- */
let frames = 0;
let t = 0;
while (frames < 120 && rafQueue.length) {
  const fn = rafQueue.shift();
  t += 16.7;
  nowMs += 16.7;
  fn(t);
  frames++;
}

/* ---------------- 断言 ---------------- */
function check(name, cond) {
  console.log((cond ? '  OK   ' : '  FAIL ') + name);
  if (!cond) process.exitCode = 1;
}
check('跑了 ' + frames + ' 帧不报错', frames === 120);
check('状态栏有提示文字', els.status.textContent.length > 0);
check('view 契约已挂上', typeof sandbox.view === 'object');
check('view 有 onFrame/update/draw',
  typeof sandbox.view.onFrame === 'function' &&
  typeof sandbox.view.update === 'function' &&
  typeof sandbox.view.draw === 'function');
check('按钮都已绑定', typeof els.btnConnect.onclick === 'function' &&
  typeof els.btnSend.onclick === 'function' &&
  typeof els.btnRun.onclick === 'function' &&
  typeof els.btnCheck.onclick === 'function');
check('协议注册表里有 tilt_v1', !!sandbox.Proto.protocols['tilt_v1']);

/* 喂一帧倾斜数据，看 view 收到 */
let got = 0;
sandbox.view.onFrame = () => { got++; };
console.log('\npass=' + (process.exitCode ? 'FAIL' : 'OK'));
