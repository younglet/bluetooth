/* tilt_protocol_test.js —— 业务协议（TILT v1）+ 传输层（Com-B）往返测试
 * 用法: node tests/tilt_protocol_test.js
 *
 * 覆盖：
 *   1) 设备端组帧（和 scripts/tilt_ball.py 同一算法）-> 网页端协议解析器
 *   2) 前面塞垃圾字节（模拟 Com-B 帧头/CRC）
 *   3) 拆包（一次只喂半个帧）
 *   4) CRC 错误必须被丢掉
 *   5) 传输层的脚本帧与 demo.html 的样本逐字节一致
 */
'use strict';
require('../web/transport.js');
require('../web/protocol.js');
require('../web/protocols/tilt_v1.js');
const T = globalThis.Transport;
const P = globalThis.Proto;

/* ---- 设备端组帧（与 scripts/tilt_ball.py 保持一致） ---- */
function putI16(buf, off, v) {
  v = v >= 0 ? Math.round(v) : -Math.round(-v);
  if (v < 0) v += 0x10000;
  buf[off] = (v >> 8) & 0xFF;
  buf[off + 1] = v & 0xFF;
}
function buildTilt(seq, flags, gx, gy, ax, ay) {
  const b = new Uint8Array(15);
  b[0] = 0xAA; b[1] = 0x55; b[2] = 1; b[3] = 1;
  b[4] = seq & 0xFF; b[5] = flags & 0xFF;
  putI16(b, 6, gx * 10000); putI16(b, 8, gy * 10000);
  putI16(b, 10, ax * 100); putI16(b, 12, ay * 100);
  let s = 0; for (let i = 0; i < 14; i++) s += b[i];
  b[14] = s & 0xFF;
  return b;
}

let pass = 0, fail = 0;
function check(name, cond) {
  if (cond) { pass++; console.log('  OK   ' + name); }
  else { fail++; console.log('  FAIL ' + name); }
}
function tiltParser(got, states) {
  return P.createParser((f) => {
    if (f.kind === 'tilt') got.push(f);
    else if (f.kind === 'status' && states) states.push(f);
  }, ['tilt_v1']);
}

/* CHECK 帧构造（框架保留的 type=3）：AA 55 01 03 len ascii crc8 */
function buildCheck(text) {
  const p = Buffer.from(text, 'utf8');
  const b = Buffer.alloc(5 + p.length + 1);
  b[0] = 0xAA; b[1] = 0x55; b[2] = 1; b[3] = 3; b[4] = p.length;
  p.copy(b, 5);
  let s = 0; for (let i = 0; i < 5 + p.length; i++) s += b[i];
  b[5 + p.length] = s & 0xFF;
  return new Uint8Array(b);
}

/* 1) 裸帧 */
{
  const got = [];
  tiltParser(got).push(buildTilt(7, 0x01, 0.25, -0.5, 1.23, -9.87));
  check('裸帧能解析', got.length === 1);
  if (got.length === 1) {
    const p = got[0];
    check('gx 正确 (' + p.gx + ')', Math.abs(p.gx - 0.25) < 1e-6);
    check('gy 正确 (' + p.gy + ')', Math.abs(p.gy + 0.5) < 1e-6);
    check('ax 正确 (' + p.ax + ')', Math.abs(p.ax - 1.23) < 1e-6);
    check('ay 正确 (' + p.ay + ')', Math.abs(p.ay + 9.87) < 1e-6);
    check('seq 正确', p.seq === 7);
    check('校准标志正确', p.calibrated === true);
  }
}

/* 2) 包在 Com-B 帧里（固件就是这么发的） */
{
  const got = [];
  tiltParser(got).push(T.buildComBFrame(buildTilt(1, 0x00, 0.1, 0.2, 0, 0), T.COMB_CMD_TRS));
  check('Com-B 包裹也能解析出来', got.length === 1);
}

/* 3) 垃圾前缀 + 拆包 */
{
  const got = [];
  const parser = tiltParser(got);
  const payload = buildTilt(2, 0x01, -0.33, 0.44, 3.21, -2.22);
  const junk = new Uint8Array([0xAE, 0xB0, 0x00, 0x10, 0xAA, 0x55, 0x01, 0x02, 0x03]);
  const stream = new Uint8Array(junk.length + payload.length);
  stream.set(junk, 0); stream.set(payload, junk.length);
  parser.push(stream.subarray(0, 5));
  check('半包时不出结果', got.length === 0);
  parser.push(stream.subarray(5, 9));
  check('仍然不出结果', got.length === 0);
  parser.push(stream.subarray(9));
  check('补齐后正确解析', got.length === 1);
  if (got.length === 1) {
    check('gx 正确', Math.abs(got[0].gx + 0.33) < 1e-6);
    check('gy 正确', Math.abs(got[0].gy - 0.44) < 1e-6);
  }
}

/* 4) CRC 错误必须丢弃 */
{
  const got = [];
  const bad = buildTilt(3, 0x01, 0.5, 0.5, 0, 0);
  bad[14] = (bad[14] + 1) & 0xFF;
  tiltParser(got).push(bad);
  check('CRC 错的帧被丢掉', got.length === 0);
}

/* 5) 传输层的脚本帧和 demo.html 的样本逐字节一致 */
{
  const content = new TextEncoder().encode('print(1)\n');
  const frames = T.scriptFrames('t1.py', content, 60, 1, true);
  const hex = a => Array.from(a).map(b => b.toString(16).padStart(2, '0').toUpperCase()).join(' ');
  const expect = [
    'AE B0 00 1A 0A 01 80 D3 01 01 00 00 00 09 3C E1 1E 06 05 74 31 2E 70 79 48 F8',
    'AE B0 00 17 0A 01 80 D3 02 01 00 00 70 72 69 6E 74 28 31 29 0A 81 89',
    'AE B0 00 0C 0A 01 80 D3 03 01 D4 CA',
    'AE B0 00 11 0A 01 80 D3 05 05 74 31 2E 70 79 94 D0',
  ];
  frames.forEach((f, i) => check('脚本帧 #' + (i + 1) + ' 与 demo.html 一致', hex(f) === expect[i]));
}

/* 6) 框架保留的 CHECK 帧（版本检查）必须能解析 */
{
  const got = [];
  const parser = P.createParser((f) => got.push(f), ['tilt_v1']);
  parser.push(buildCheck('tilt_ball=1.2.0;tilt_log=1.0.0'));
  check('CHECK 帧能解析', got.length === 1 && got[0].kind === 'check');
  if (got.length === 1) {
    check('CHECK 里 tilt_ball=1.2.0', got[0].items['tilt_ball'] === '1.2.0', got[0].text);
    check('CHECK 里 tilt_log=1.0.0', got[0].items['tilt_log'] === '1.0.0');
  }
}

/* 7) CHECK 和业务帧混在一条流里都要能拆出来 */
{
  const got = [];
  const parser = P.createParser((f) => got.push(f), ['tilt_v1']);
  const a = buildTilt(1, 0x01, 0.1, 0.2, 0, 0);
  const c = buildCheck('tilt_ball=1.0.0');
  const b = buildTilt(2, 0x01, 0.3, 0.4, 0, 0);
  const all = new Uint8Array(a.length + c.length + b.length);
  all.set(a, 0); all.set(c, a.length); all.set(b, a.length + c.length);
  parser.push(all);
  check('混流里拆出 3 帧', got.length === 3, 'got=' + got.length);
  check('混流顺序正确', got[0].kind === 'tilt' && got[1].kind === 'check' && got[2].kind === 'tilt');
}

console.log('\npass=' + pass + '  fail=' + fail);
process.exit(fail === 0 ? 0 : 1);
