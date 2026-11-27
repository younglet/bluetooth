/* protocol.js —— 协议层【框架 · 复用】
 *
 * 这里只有「信封」和「拆包器」，**不含任何某个互动的具体协议**。
 * 每个互动把自己的协议写在 web/protocols/<name>.js 里。
 *
 * ---------------------------------------------------------------- 信封
 * 所有业务帧共用同一个信封（这样一条字节流里能混多种帧）：
 *
 *     AA 55 | ver | type | ... | crc8(=前面所有字节和 & 0xFF)
 *     └ 帧头 ┘      └─ 由各协议自己定义 ─┘   └ 校验在最后 1 字节
 *
 * type 分配（重要约定）：
 *     0x01 .. 0x0F   由各互动协议定义（见 web/protocols/*.js）
 *     0x03           **框架保留** = CHECK 帧（版本检查，check_and_run 用）
 *
 * CHECK 帧由框架直接解析，互动协议不需要关心它，也不会收到它。
 *
 * ---------------------------------------------------------------- 用法
 *   // 每个互动协议（web/protocols/tilt_v1.js）
 *   Proto.createProtocol('tilt_v1', {
 *     1: { length: () => 15, parse: (b,o) => ({...}) },   // 数据帧
 *     2: { length: () => 10, parse: (b,o) => ({...}) },   // 状态帧
 *   });
 *
 *   // 网页（web/app.js）
 *   const parser = Proto.createParser(onFrame, ['tilt_v1']);
 *   parser.push(bytes);
 */
(function (global) {
  'use strict';

  // ---------------------------------------------------------------- 信封
  const MAGIC = [0xAA, 0x55];
  const PROTO_VER = 1;
  const TYPE_CHECK = 3;          // 框架保留：版本检查帧
  const CHECK_HEADER = 5;        // AA 55 ver type len

  const protocols = {};          // name -> {name, types}

  function sum8(buf, off, len) {
    let s = 0;
    for (let i = 0; i < len - 1; i++) s += buf[off + i];
    return s & 0xFF;
  }

  // ---------------------------------------------------------------- CHECK 帧
  // 变长：AA 55 | ver | 03 | len | ascii("id=ver;id2=ver2") | crc8
  function checkLength(buf, off) {
    return CHECK_HEADER + buf[off + 4] + 1;
  }

  function parseCheck(buf, off, len) {
    let text = '';
    for (let i = off + CHECK_HEADER; i < off + len - 1; i++) {
      text += String.fromCharCode(buf[i]);
    }
    const items = {};
    for (const part of text.split(';')) {
      if (!part) continue;
      const eq = part.indexOf('=');
      if (eq > 0) items[part.slice(0, eq)] = part.slice(eq + 1);
    }
    return { kind: 'check', text, items };
  }

  // ---------------------------------------------------------------- 注册协议
  // types: { typeNum: { length(buf, off) -> int, parse(buf, off, len) -> obj } }
  function createProtocol(name, types) {
    protocols[name] = { name, types: types || {} };
    return protocols[name];
  }

  // ---------------------------------------------------------------- 拆包器
  // onFrame(frame, protocolName)
  // only: 限定的协议名列表（默认全部）
  function createParser(onFrame, only) {
    let buf = new Uint8Array(0);
    const names = only || Object.keys(protocols);

    // 按 type 找一个「长度 + 解析」的实现（框架的 CHECK 优先）
    function resolve(type) {
      if (type === TYPE_CHECK) {
        return { length: checkLength, parse: parseCheck };
      }
      for (const n of names) {
        const p = protocols[n];
        if (!p) continue;
        const t = p.types[type];
        if (t && t.length && t.parse) return t;
      }
      return null;
    }

    function isMagic(off) {
      return buf[off] === MAGIC[0] && buf[off + 1] === MAGIC[1];
    }

    return {
      push(chunk) {
        if (!chunk || !chunk.length) return;
        const merged = new Uint8Array(buf.length + chunk.length);
        merged.set(buf, 0);
        merged.set(chunk, buf.length);
        buf = merged;

        for (;;) {
          // 1) 找帧头
          let i = 0;
          while (i + 1 < buf.length && !isMagic(i)) i++;
          if (i + 1 >= buf.length) {              // 没完整帧头，留最后 1 字节
            buf = buf.subarray(buf.length ? buf.length - 1 : 0);
            return;
          }
          if (i > 0) buf = buf.subarray(i);

          // 2) 信封头要够 5 字节
          if (buf.length < CHECK_HEADER) return;
          if (buf[2] !== PROTO_VER) { buf = buf.subarray(1); continue; }

          // 3) 按 type 找实现
          const type = buf[3];
          const impl = resolve(type);
          if (!impl) { buf = buf.subarray(1); continue; }   // 不认识的 type

          const len = impl.length(buf, 0);
          if (!len || len < CHECK_HEADER) { buf = buf.subarray(1); continue; }
          if (buf.length < len) return;                     // 还没收全

          // 4) 校验 + 解析
          if (sum8(buf, 0, len) !== buf[0 + len - 1]) { buf = buf.subarray(1); continue; }
          const obj = impl.parse(buf, 0, len);
          const isCheck = (type === TYPE_CHECK);
          buf = buf.subarray(len);
          if (obj) onFrame(obj, isCheck ? 'check' : names.join(','));
        }
      },
      reset() { buf = new Uint8Array(0); },
    };
  }

  global.Proto = {
    MAGIC, PROTO_VER, TYPE_CHECK, CHECK_HEADER,
    createProtocol, createParser,
    protocols,
  };
})(typeof window !== 'undefined' ? window : globalThis);
