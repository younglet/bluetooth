/* page_flow_test.js —— 页面流程端到端测试（用假 BLE 设备跑真实的 app.js）
 *
 * 假设备会：
 *   * 校验每一帧的 Com-B 结构和 CRC16
 *   * 对 BEGIN/DATA/END/EXEC 回真实格式的应答
 *   * 回 TILT v1 数据帧
 * 目的：验证 app.js 的「连接 → 发送 → 运行 → 收数据」整条逻辑没写错。
 *
 *   node tests/page_flow_test.js
 */
'use strict';
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const ROOT = path.dirname(__dirname);

/* ---------------- 假 BLE 设备 ---------------- */
function makeDevice(transport) {
  const NUS = '6e400001-b5a3-f393-e0a9-e50e24dcca9e';
  const NOTIFY = '6e400003-b5a3-f393-e0a9-e50e24dcca9e';
  const WRITE = '6e400002-b5a3-f393-e0a9-e50e24dcca9e';

  function notify(bytes) {
    const listeners = transport.notifyListeners;
    for (const fn of listeners) fn({ target: { value: bytes } });
  }

  // Com-B 应答：AE B0 | len | 01 0A | 00 D3 | session | sub | result | seq(2) | crc16
  function reply(sub, result, seq) {
    const body = [0x01, 0x0A, 0x00, 0xD3, 0x01, sub, result, (seq >> 8) & 0xFF, seq & 0xFF];
    const total = 2 + 2 + body.length + 2;
    const f = new Uint8Array(total);
    f[0] = 0xAE; f[1] = 0xB0;
    f[2] = (total >> 8) & 0xFF; f[3] = total & 0xFF;
    f.set(body, 4);
    const c = transport.crc16(f.subarray(0, total - 2));
    f[total - 2] = (c >> 8) & 0xFF; f[total - 1] = c & 0xFF;
    return f;
  }

  const dev = {
    id: 'fake-device',
    name: 'whalesbot_TEST',
    gatt: {
      connected: true,
      connect: async () => {},
      disconnect: async () => {
        // 断开后设备上的脚本会在几秒内自己退出 -> 假设备模拟这个行为
        setTimeout(() => { transport.busy = false; }, 50);
      },
      getPrimaryService: async (uuid) => {
        if (uuid !== NUS) throw new Error('no service ' + uuid);
        return {
          uuid,
          getCharacteristics: async () => ([
            {
              uuid: WRITE,
              properties: ['write'],
              writeValue: async (bytes) => {
                const b = new Uint8Array(bytes.buffer ? bytes.buffer : bytes);
                transport.written.push(b);
                handleFrame(b);
              },
            },
            {
              uuid: NOTIFY,
              properties: ['notify'],
              addEventListener: (t, fn) => { transport.notifyListeners.push(fn); },
              removeEventListener: () => {},
              startNotifications: async () => {},
            },
          ]),
        };
      },
    },
    addEventListener: () => {},
  };

  let seq = 0;
  let curName = null, curData = [];
  // 脚本通道帧：AE B0 | len(2) | 0A | session | 80 D3 | sub | session | ...
  //   sub 在第 8 字节；BEGIN 载荷 = sub|session|size(4)|crc32(4)|nameLen|name
  //   DATA  载荷 = sub|session|fragIndex(2)|data...
  //   EXEC  载荷 = sub|nameLen|name（无 session）
  function handleFrame(frame) {
    if (frame[0] !== 0xAE || frame[1] !== 0xB0) { transport.errors.push('帧头不对'); return; }
    const len = (frame[2] << 8) | frame[3];
    if (len !== frame.length) { transport.errors.push('长度字段不对'); return; }
    const crc = transport.crc16(frame.subarray(0, len - 2));
    if (((crc >> 8) & 0xFF) !== frame[len - 2] || (crc & 0xFF) !== frame[len - 1]) {
      transport.errors.push('CRC16 不对'); return;
    }
    const cmd = (frame[6] << 8) | frame[7];
    if (cmd !== 0x80D3) { transport.errors.push('cmd 不对: ' + cmd.toString(16)); return; }
    const sub = frame[8];
    seq++;
    // transport.busy = 模拟「设备上有脚本在跑」-> 固件无视一切脚本命令（零应答）
    if (transport.busy) return;

    if (sub === 0x01) {                    // BEGIN
      const nameLen = frame[18];
      curName = Buffer.from(frame.slice(19, 19 + nameLen)).toString();
      curData = [];
      transport.begins.push(curName);
      transport.fragIndex = 0;
      if (curName === 'srun.py') {
        transport.launcherPresent = true;
        transport.srunVersion = LOCAL_SRUN_VER;   // 装上新的 = 最新版
      }
      notify(reply(0x01, 0, seq));
    } else if (sub === 0x02) {             // DATA
      const idx = (frame[10] << 8) | frame[11];
      if (idx !== transport.fragIndex) { transport.errors.push('fragIndex 跳号: ' + idx); }
      transport.fragIndex = idx + 1;
      transport.fragments++;
      curData.push(Buffer.from(frame.slice(12, frame.length - 2)));  // 去掉帧尾 crc16
      notify(reply(0x02, 0, seq));
    } else if (sub === 0x03) {             // END
      transport.ended = true;
      transport.files[curName] = Buffer.concat(curData).toString('utf8');
      notify(reply(0x03, 0, seq));
    } else if (sub === 0x05) {             // EXEC: sub | nameLen | name
      const nameLen = frame[9];
      const name = Buffer.from(frame.slice(10, 10 + nameLen)).toString();
      transport.execs.push(name);
      // 模拟启动器 srun.py：读 /_cmd.py 的内容并行动
      if (name === 'srun.py') {
        if (!transport.launcherPresent) {
          // 设备根目录没有启动器 -> result=2（网页应自举：把 srun.py 传上去）
          notify(reply(0x05, 2, seq));
          return;
        }
        notify(reply(0x05, 0, seq));
        const cmdText = (transport.files['_cmd.py'] || '').trim();
        const parts = cmdText.split(/\s+/);
        // 同步执行（简化时序；真机是异步的，但断言只看最终状态）
        if (parts[0] === 'check') {
          const items = Object.assign({}, transport.deviceVersions || {});
          items['srun'] = transport.srunVersion;     // 启动器自己的版本
          const text = Object.keys(items).map(k => k + '=' + items[k]).join(';');
          notify(buildCheck(text || 'EMPTY'));
        } else if (parts[0] === 'install') {
          transport.installs.push(parts[1]);
        } else if (parts[0] === 'install_common') {
          transport.installs.push('common');
        } else if (parts[0] === 'run') {
          transport.runs.push(parts[1]);
          if (!transport.noTilt) setTimeout(() => transport.pushTilt(), 10);
        }
      } else {
        notify(reply(0x05, 0, seq));
      }
    }
  }
  return dev;
}

/* TILT v1 数据帧（裸帧，网页解析器能直接从字节流里扫出来） */
function buildTilt(seq, gx, gy) {
  const b = new Uint8Array(15);
  b[0] = 0xAA; b[1] = 0x55; b[2] = 1; b[3] = 1;
  b[4] = seq & 0xFF; b[5] = 0x01;
  const put = (o, v) => { const x = Math.round(v * 10000); b[o] = (x >> 8) & 0xFF; b[o + 1] = x & 0xFF; };
  put(6, gx); put(8, gy);
  let s = 0; for (let i = 0; i < 14; i++) s += b[i];
  b[14] = s & 0xFF;
  return b;
}

/* CHECK 帧（变长）：AA 55 | 01 | 03 | len | ascii | crc8 */
function buildCheck(text) {
  const p = Buffer.from(text, 'utf8');
  const b = Buffer.alloc(5 + p.length + 1);
  b[0] = 0xAA; b[1] = 0x55; b[2] = 1; b[3] = 3; b[4] = p.length;
  p.copy(b, 5);
  let s = 0; for (let i = 0; i < 5 + p.length; i++) s += b[i];
  b[5 + p.length] = s & 0xFF;
  return new Uint8Array(b);
}

/* ---------------- DOM 桩 ---------------- */
function makeCtx() {
  const noop = () => {};
  return new Proxy({
    setTransform: noop, clearRect: noop, fillRect: noop, strokeRect: noop,
    beginPath: noop, closePath: noop, moveTo: noop, lineTo: noop, arc: noop, arcTo: noop,
    fill: noop, stroke: noop, fillText: noop,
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
    remove() {}, addEventListener() {}, removeEventListener() {},
    getContext: () => makeCtx(), onclick: null,
    scrollTop: 0, scrollHeight: 0,
  };
}

/* ---------------- 沙箱 ---------------- */
const els = {};
['status', 'game', 'btnConnect', 'btnSend', 'btnRun', 'btnCheck'].forEach(id => { els[id] = makeEl(id); });

// status 每次被写都记一笔，方便断言中间步骤
const STATUS_LOG = [];
(() => {
  const el = els.status;
  let text = '';
  Object.defineProperty(el, 'textContent', {
    get() { return text; },
    set(v) { text = v; STATUS_LOG.push(String(v)); },
  });
})();

/* 本地 scripts/srun.py 的版本（假设备用它当“设备上的启动器版本”） */
const LOCAL_SRUN_VER = (fs.readFileSync(path.join(ROOT, 'scripts', 'srun.py'), 'utf8')
  .match(/SRUN_VERSION\s*=\s*["']([^"']+)["']/) || [])[1];

const transport = {
  written: [], notifyListeners: [], errors: [],
  begins: [], fragments: 0, ended: false, execs: [],
  files: {}, installs: [], runs: [],
  crc16: null, fragIndex: 0, tiltSeq: 0, busy: false,
  launcherPresent: true,                 // 假装设备根目录里有 srun.py
  srunVersion: LOCAL_SRUN_VER,           // 设备上启动器的版本
  noTilt: false,                         // true = 模拟“脚本没发数据帧”
  deviceVersions: { tilt_ball: '1.0.0' },   // 假装设备上是旧版本
  pushTilt() {
    this.tiltSeq++;
    const f = buildTilt(this.tiltSeq, 0.25, -0.5);
    for (const fn of this.notifyListeners) fn({ target: { value: f } });
  },
};

const sandbox = {
  console,
  performance: { now: () => Date.now() },
  requestAnimationFrame: () => 0,
  setTimeout, clearTimeout,
  devicePixelRatio: 1,
  location: { search: '' },
  TextEncoder, TextDecoder,
  URLSearchParams,
  navigator: {
    bluetooth: {
      requestDevice: async () => makeDevice(transport),
    },
    userAgent: 'node-flow-test',
  },
  fetch: async (url) => {
    // 页面请求 ../build/x.py 或 ../scripts/x/y.py -> 仓库里对应文件
    const p = path.join(ROOT, url.replace('../', ''));
    if (fs.existsSync(p)) return { ok: true, status: 200, text: async () => fs.readFileSync(p, 'utf8') };
    return { ok: false, status: 404, text: async () => '' };
  },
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
vm.runInContext(fs.readFileSync(path.join(ROOT, 'web', 'gravity.js'), 'utf8'), sandbox);
vm.runInContext(fs.readFileSync(path.join(ROOT, 'web', 'transport.js'), 'utf8'), sandbox);
vm.runInContext(fs.readFileSync(path.join(ROOT, 'web', 'protocol.js'), 'utf8'), sandbox);
vm.runInContext(fs.readFileSync(path.join(ROOT, 'web', 'protocols', 'tilt_v1.js'), 'utf8'), sandbox);
transport.crc16 = sandbox.Transport.crc16;
vm.runInContext(fs.readFileSync(path.join(ROOT, 'web', 'views', 'ball.js'), 'utf8'), sandbox);
vm.runInContext(fs.readFileSync(path.join(ROOT, 'web', 'app.js'), 'utf8'), sandbox);

/* ---------------- 跑流程 ---------------- */
let pass = 0, fail = 0;
function check(name, cond) {
  if (cond) { pass++; console.log('  OK   ' + name); }
  else { fail++; console.log('  FAIL ' + name); }
}

(async () => {
  // 1) 连接
  await els.btnConnect.onclick();
  check('连接后状态栏显示已连接', /已连接/.test(els.status.textContent));

  // 2) 发送：BLE 上传 main.py 到根目录中转 + 写 _cmd.py(install) + EXEC srun.py
  await els.btnSend.onclick();
  check('发送时没有协议错误', transport.errors.length === 0,
    transport.errors.slice(0, 3).join(' | '));
  check('上传了 _x_tilt_ball.py 中转文件', transport.begins.indexOf('_x_tilt_ball.py') >= 0,
    transport.begins.join(','));
  check('写了 _cmd.py 命令文件', transport.begins.indexOf('_cmd.py') >= 0,
    transport.begins.join(','));
  check('有 DATA 分片', transport.fragments > 0);
  check('有 END', transport.ended);
  check('启动器被执行', transport.execs.indexOf('srun.py') >= 0, transport.execs.join(','));
  check('启动器收到 install 命令', transport.installs.indexOf('tilt_ball') >= 0,
    JSON.stringify(transport.installs));
  check('发送后状态栏提示可运行', /已装到/.test(els.status.textContent), els.status.textContent);

  // 3) 运行
  transport.execs.length = 0;
  transport.runs.length = 0;
  await els.btnRun.onclick();
  check('运行走启动器 srun.py', transport.execs.indexOf('srun.py') >= 0, transport.execs.join(','));
  check('启动器收到 run 命令', transport.runs.indexOf('tilt_ball') >= 0,
    JSON.stringify(transport.runs));
  check('运行后状态栏提示已启动', /已启动/.test(els.status.textContent), els.status.textContent);

  // 4) 收数据 -> view
  const got = [];
  sandbox.view.onFrame = (f) => got.push(f);
  transport.pushTilt();
  transport.pushTilt();
  check('view 收到 2 帧', got.length === 2);
  check('gx 解析正确', got.length === 2 && Math.abs(got[0].gx - 0.25) < 1e-6);
  check('gy 解析正确', got.length === 2 && Math.abs(got[0].gy + 0.5) < 1e-6);

  // 5) 设备被脚本占住（所有脚本命令无应答）-> 网页应自己腾出设备重试
  transport.busy = true;
  transport.begins.length = 0;
  transport.fragments = 0;
  transport.ended = false;
  transport.execs.length = 0;
  els.status.textContent = '';
  await els.btnSend.onclick();
  check('设备忙时会自己断开重连再重试', transport.begins.length >= 1);
  check('重试后最终发送成功', transport.ended && transport.fragments > 0,
    els.status.textContent);
  check('重试后状态栏恢复提示', /已装到/.test(els.status.textContent), els.status.textContent);

  // 6) check_and_run：检查 -> 版本 -> 传输 -> 运行
  transport.busy = false;
  transport.begins.length = 0;
  transport.fragments = 0;
  transport.execs.length = 0;
  transport.installs.length = 0;
  transport.runs.length = 0;
  transport.deviceVersions = { tilt_ball: '0.0.1', common: '0.0.1' };   // 设备上是旧版本
  els.status.textContent = '';
  STATUS_LOG.length = 0;
  await els.btnCheck.onclick();
  check('① 走启动器做检查', transport.execs.indexOf('srun.py') >= 0, transport.execs.join(','));
  const sawMismatch = STATUS_LOG.some(x => /≠/.test(x));
  check('② 发现版本不一致', sawMismatch, STATUS_LOG.slice(-8).join(' | '));
  check('③ 传输（install）', transport.installs.indexOf('tilt_ball') >= 0,
    JSON.stringify(transport.installs));
  check('④ 运行（run）', transport.runs.indexOf('tilt_ball') >= 0,
    JSON.stringify(transport.runs));
  check('✓ 全部完成', /完成/.test(els.status.textContent), els.status.textContent);

  // 7) 版本一致时跳过传输
  const realVer = (fs.readFileSync(path.join(ROOT, 'scripts', 'tilt_ball', 'version.py'), 'utf8')
    .match(/VERSION\s*=\s*["']([^"']+)["']/) || [])[1];
  const realCommonVer = (fs.readFileSync(path.join(ROOT, 'scripts', 'common', 'version.py'), 'utf8')
    .match(/VERSION\s*=\s*["']([^"']+)["']/) || [])[1];
  transport.deviceVersions = { tilt_ball: realVer, common: realCommonVer, srun: '1.1.0' };
  transport.begins.length = 0;
  transport.execs.length = 0;
  transport.installs.length = 0;
  transport.runs.length = 0;
  els.status.textContent = '';
  STATUS_LOG.length = 0;
  await els.btnCheck.onclick();
  check('版本一致时跳过传输（没有 install）', transport.installs.length === 0,
    JSON.stringify(transport.installs));
  check('版本一致时仍然运行', transport.runs.indexOf('tilt_ball') >= 0,
    JSON.stringify(transport.runs));

  // 8. 设备根目录没有启动器 -> 网页自举（把 srun.py 传上去再重试）
  transport.launcherPresent = false;
  transport.begins.length = 0;
  transport.execs.length = 0;
  transport.installs.length = 0;
  transport.runs.length = 0;
  els.status.textContent = '';
  STATUS_LOG.length = 0;
  await els.btnCheck.onclick();
  check('启动器缺失时自动安装 srun.py', transport.begins.indexOf('srun.py') >= 0,
    transport.begins.join(','));
  check('自举后仍然完成 check_and_run', /完成/.test(els.status.textContent),
    els.status.textContent);

  // 9. 设备没有启动器时点「发送」-> 也应该自举，而不是直接报 result=2
  transport.launcherPresent = false;
  transport.begins.length = 0;
  transport.execs.length = 0;
  transport.installs.length = 0;
  els.status.textContent = '';
  STATUS_LOG.length = 0;
  await els.btnSend.onclick();
  check('发送时启动器缺失也会自举', transport.begins.indexOf('srun.py') >= 0,
    transport.begins.join(','));
  check('自举后发送成功', transport.installs.indexOf('tilt_ball') >= 0,
    JSON.stringify(transport.installs) + ' | ' + els.status.textContent);

  // 10. 设备上的启动器版本旧了 -> 自动升级（换新板子/旧固件都要能用）
  transport.srunVersion = '0.0.1';
  transport.begins.length = 0;
  transport.execs.length = 0;
  transport.runs.length = 0;
  els.status.textContent = '';
  await els.btnCheck.onclick();
  check('启动器版本旧时自动升级', transport.begins.indexOf('srun.py') >= 0,
    transport.begins.join(','));
  check('升级后仍然完成 check_and_run', /完成/.test(els.status.textContent),
    els.status.textContent);
  transport.srunVersion = LOCAL_SRUN_VER;

  // 11. 脚本没发数据帧 -> 不能谎报“已启动”，要报失败
  transport.noTilt = true;
  transport.runs.length = 0;
  els.status.textContent = '';
  await els.btnRun.onclick();
  check('没数据帧时报失败而不是“已启动”',
    /没收到数据帧/.test(els.status.textContent) && !/已启动/.test(els.status.textContent),
    els.status.textContent);
  transport.noTilt = false;

  console.log('\npass=' + pass + '  fail=' + fail);
  process.exit(fail === 0 ? 0 : 1);
})();
