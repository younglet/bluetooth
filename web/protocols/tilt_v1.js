/* protocols/tilt_v1.js —— 业务协议【本案例 · 自定义】
 *
 * 这是「重力小球」这个互动自己的协议，只用到框架的信封：
 *
 *     AA 55 | ver=1 | type | ... | crc8
 *
 * 本协议定义两种帧（type 3 是框架保留的 CHECK，这里不用管）：
 *
 *   type = 1  TILT 数据帧（15 字节）
 *     +0  AA 55          帧头（信封）
 *     +2  ver = 1
 *     +3  type = 1
 *     +4  seq            递增序号（u8 回绕）
 *     +5  flags          bit0 已校准 / bit1 屏幕朝下
 *     +6  gx  i16        倾斜 x（-1.00 ~ +1.00，比例 10000）
 *     +8  gy  i16        倾斜 y（比例 10000）
 *     +10 ax  i16        原始加速度 x（m/s²，比例 100）
 *     +12 ay  i16        原始加速度 y（比例 100）
 *     +14 crc8
 *
 *   type = 2  STATUS 状态帧（10 字节）
 *     +4  seq
 *     +5  angle i16      角度（×10）
 *     +7  peak  i16      峰值（×100）
 *     +9  crc8
 *
 * 坐标约定：gx > 0 = 网页画面里球往右滚，gy > 0 = 往下滚。
 */
(function (global) {
  'use strict';

  const P = global.Proto;
  const TYPE_TILT = 1, TYPE_STATUS = 2;
  const TILT_LEN = 15, STATUS_LEN = 10;

  const s16 = (v) => (v >= 0x8000 ? v - 0x10000 : v);
  const rd16 = (b, o) => (b[o] << 8) | b[o + 1];

  P.createProtocol('tilt_v1', {
    // ---- 数据帧 ----
    [TYPE_TILT]: {
      length: () => TILT_LEN,
      parse(buf, off) {
        return {
          kind: 'tilt',
          ver: buf[off + 2],
          seq: buf[off + 4],
          flags: buf[off + 5],
          calibrated: !!(buf[off + 5] & 0x01),
          gx: s16(rd16(buf, off + 6)) / 10000,
          gy: s16(rd16(buf, off + 8)) / 10000,
          ax: s16(rd16(buf, off + 10)) / 100,
          ay: s16(rd16(buf, off + 12)) / 100,
        };
      },
    },
    // ---- 状态帧 ----
    [TYPE_STATUS]: {
      length: () => STATUS_LEN,
      parse(buf, off) {
        return {
          kind: 'status',
          seq: buf[off + 4],
          angle: s16(rd16(buf, off + 5)) / 10.0,
          peak: s16(rd16(buf, off + 7)) / 100.0,
        };
      },
    },
  });

  global.TiltV1 = { TYPE_TILT, TYPE_STATUS, TILT_LEN, STATUS_LEN };
})(typeof window !== 'undefined' ? window : globalThis);
