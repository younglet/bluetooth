/* transport.js —— 传输层：BLE NUS + Com-B（网页 ↔ 设备）
 *
 * 这一层是**所有网页互动共用的**，跟业务协议无关。
 *
 * BLE：服务 6e400001 / 写 6e400002 / 通知 6e400003
 * Com-B 帧：
 *   AE B0 | len(u16 BE, 含全帧) | 0A | session(u8) | cmd(u16 BE) | payload… | crc16(u16 BE)
 *
 * 脚本通道（cmd = 0x80D3，真机逐字节验证过）：
 *   BEGIN : 01 | session | size(u32 BE) | crc32(BE) | nameLen | name
 *   DATA  : 02 | session | fragIndex(u16 BE) | data…
 *   END   : 03 | session
 *   EXEC  : 05 | nameLen | name
 *   STOP  : 06
 *
 * 硬约束（实测）：
 *   * session 固定 1
 *   * fragIndex 必须大端递增 0,1,2…
 *   * 分片 ≤ 60 字节，每片间隔 ≥ 40ms（120 字节会丢包）
 *   * 上传的文件名必须以 .py 结尾，否则 BEGIN 直接 result=2
 *   * 设备上有脚本在跑时，所有脚本命令**一个应答都没有**
 */
(function (global) {
  'use strict';

  const NUS_SERVICE = '6e400001-b5a3-f393-e0a9-e50e24dcca9e';
  const NUS_WRITE = '6e400002-b5a3-f393-e0a9-e50e24dcca9e';
  const NUS_NOTIFY = '6e400003-b5a3-f393-e0a9-e50e24dcca9e';

  const COMB_CMD_TRS = 0x80D2;     // 设备→PC 透传（业务协议数据走这里）
  const COMB_CMD_SCRIPT = 0x80D3;  // 网页→设备 脚本通道

  // ---------------- CRC ----------------
  function rev8(b) {
    return ((b & 0x01) << 7) | ((b & 0x02) << 5) | ((b & 0x04) << 3) | ((b & 0x08) << 1) |
           ((b & 0x10) >> 1) | ((b & 0x20) >> 3) | ((b & 0x40) >> 5) | ((b & 0x80) >> 7);
  }
  function rev16(v) {
    let r = 0;
    for (let i = 0; i < 16; i++) if (v & (1 << i)) r |= 1 << (15 - i);
    return r & 0xFFFF;
  }
  function crc16(bytes) {
    let crc = 0xFFFF;
    for (let i = 0; i < bytes.length; i++) {
      crc ^= (rev8(bytes[i]) << 8) & 0xFFFF;
      for (let k = 0; k < 8; k++) {
        crc = (crc & 0x8000) ? (((crc << 1) ^ 0x8005) & 0xFFFF) : ((crc << 1) & 0xFFFF);
      }
    }
    return rev16(crc);
  }
  function crc32(bytes) {
    let c = 0xFFFFFFFF;
    for (let i = 0; i < bytes.length; i++) {
      c ^= bytes[i];
      for (let k = 0; k < 8; k++) c = (c & 1) ? ((c >>> 1) ^ 0xEDB88320) : (c >>> 1);
    }
    return (c ^ 0xFFFFFFFF) >>> 0;
  }

  // ---------------- Com-B 帧 ----------------
  function buildComBFrame(payload, cmd, session = 1) {
    const body = [0x0A, session & 0xFF, (cmd >> 8) & 0xFF, cmd & 0xFF];
    for (let i = 0; i < payload.length; i++) body.push(payload[i] & 0xFF);
    const total = 4 + body.length + 2;
    const frame = new Uint8Array(total);
    frame[0] = 0xAE; frame[1] = 0xB0;
    frame[2] = (total >> 8) & 0xFF; frame[3] = total & 0xFF;
    frame.set(body, 4);
    const c = crc16(frame.subarray(0, total - 2));
    frame[total - 2] = (c >> 8) & 0xFF;
    frame[total - 1] = c & 0xFF;
    return frame;
  }

  // ---------------- 脚本下发 ----------------
  // 只写文件：BEGIN + DATA* + END（END 之后文件已落在设备 flash 根目录）
  function scriptFrames(name, content, chunk = 60, session = 1, withExec = false) {
    const nameBytes = new TextEncoder().encode(name);
    const frames = [];

    const size = content.length;
    const c32 = crc32(content);
    const begin = [
      0x01, session & 0xFF,
      (size >>> 24) & 0xFF, (size >>> 16) & 0xFF, (size >>> 8) & 0xFF, size & 0xFF,
      (c32 >>> 24) & 0xFF, (c32 >>> 16) & 0xFF, (c32 >>> 8) & 0xFF, c32 & 0xFF,
      nameBytes.length & 0xFF,
    ];
    for (const b of nameBytes) begin.push(b);
    frames.push(buildComBFrame(begin, COMB_CMD_SCRIPT));

    let idx = 0;
    for (let off = 0; off < content.length; off += chunk) {
      const slice = content.subarray(off, Math.min(off + chunk, content.length));
      const p = [0x02, session & 0xFF, (idx >> 8) & 0xFF, idx & 0xFF];
      for (const b of slice) p.push(b);
      frames.push(buildComBFrame(p, COMB_CMD_SCRIPT));
      idx++;
    }

    frames.push(buildComBFrame([0x03, session & 0xFF], COMB_CMD_SCRIPT));
    if (withExec) frames.push(execFrame(name, session));
    return frames;
  }

  // 只发一个 EXEC 帧：让设备按名字跑它 flash 根目录里的脚本
  function execFrame(name, session = 1) {
    const nb = new TextEncoder().encode(name);
    const payload = [0x05, nb.length & 0xFF];
    for (const b of nb) payload.push(b);
    return buildComBFrame(payload, COMB_CMD_SCRIPT, session);
  }

  function stopFrame() { return buildComBFrame([0x06], COMB_CMD_SCRIPT); }
  function abortFrame(session = 1) { return buildComBFrame([0x04, session & 0xFF], COMB_CMD_SCRIPT); }

  // 解析设备的脚本应答：AE B0 | len | 01 0A | 00 D3 | session | sub | result | seq(2) | crc
  function parseScriptReply(buf) {
    if (!buf || buf.length < 14) return null;
    if (buf[0] !== 0xAE || buf[1] !== 0xB0) return null;
    if (buf[6] !== 0x00 || buf[7] !== 0xD3) return null;
    const subs = { 0x01: 'BEGIN', 0x02: 'DATA', 0x03: 'END', 0x04: 'ABORT', 0x05: 'EXEC', 0x06: 'STOP' };
    return {
      session: buf[8],
      sub: buf[9],
      subName: subs[buf[9]] || ('0x' + buf[9].toString(16)),
      result: buf[10],
      seq: (buf[11] << 8) | buf[12],
      ok: buf[10] === 0,
    };
  }

  global.Transport = {
    NUS_SERVICE, NUS_WRITE, NUS_NOTIFY,
    COMB_CMD_TRS, COMB_CMD_SCRIPT,
    crc16, crc32,
    buildComBFrame, scriptFrames, execFrame, stopFrame, abortFrame,
    parseScriptReply,
  };
})(typeof window !== 'undefined' ? window : globalThis);
