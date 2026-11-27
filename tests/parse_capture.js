/* parse_capture.js —— 用网页端的协议解析器解析真机抓下来的原始字节
 *
 *   node tests/parse_capture.js [build/bt_capture.bin]
 *
 * 输出：解出来的 TILT 帧数 + 前几帧的 gx/gy/ax/ay。
 */
'use strict';
const fs = require('fs');
const path = require('path');
require('../web/protocol.js');
require('../web/protocols/tilt_v1.js');
const P = globalThis.Proto;

const file = process.argv[2] || path.join(__dirname, '..', 'build', 'bt_capture.bin');
if (!fs.existsSync(file)) {
  console.log('没有抓包文件：' + file);
  process.exit(1);
}
const buf = new Uint8Array(fs.readFileSync(file));

const frames = [];
const states = [];
const parser = P.createParser((f) => {
  if (f.kind === 'tilt') frames.push(f);
  else if (f.kind === 'status') states.push(f);
}, ['tilt_v1']);
parser.push(buf);

console.log('文件 %s：%d 字节', path.basename(file), buf.length);
console.log('解析出 %d 个 TILT 帧、%d 个 STATUS 帧', frames.length, states.length);
frames.slice(0, 8).forEach((f, i) => {
  const s = (v, n) => (v >= 0 ? '+' : '') + v.toFixed(n);
  console.log('  #' + i + ' seq=' + f.seq + ' gx=' + s(f.gx, 3) + ' gy=' + s(f.gy, 3)
    + ' ax=' + s(f.ax, 2) + ' ay=' + s(f.ay, 2) + ' 已校准=' + (f.calibrated ? 'Y' : 'N'));
});
if (frames.length) {
  const gxs = frames.map(f => f.gx), gys = frames.map(f => f.gy);
  const avg = a => a.reduce((x, y) => x + y, 0) / a.length;
  const f2 = v => (v >= 0 ? '+' : '') + v.toFixed(3);
  console.log('平均 gx=' + f2(avg(gxs)) + ' gy=' + f2(avg(gys))
    + '  范围 gx[' + f2(Math.min(...gxs)) + ',' + f2(Math.max(...gxs)) + ']'
    + ' gy[' + f2(Math.min(...gys)) + ',' + f2(Math.max(...gys)) + ']');
}
if (states.length) {
  const s = states[states.length - 1];
  console.log('最后一个 STATUS: 角度 %.1f°  峰值 %.2f', s.angle, s.peak);
}
process.exit(frames.length > 0 ? 0 : 1);
