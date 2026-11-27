"""em_protocol_test.py —— 校验设备端组帧和网页端解析一致。

设备端 em/bt_tilt.py 依赖固件模块，这里用假模块顶替后导入它，
再和 Node 侧 tests/tilt_protocol_test.js 的组帧结果逐字节比对。

    python tests/em_protocol_test.py
"""
import os
import subprocess
import sys
import types

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)


def _stub(name, **attrs):
    m = types.ModuleType(name)
    for k, v in attrs.items():
        setattr(m, k, v)
    sys.modules[name] = m
    return m


_stub("em_display")
_stub("em_ble")
_stub("em_system")

sys.path.insert(0, os.path.join(ROOT, "em"))
import bt_tilt  # noqa: E402

CASES = [
    # seq, flags, gx, gy, ax, ay
    (0, 0x00, 0.0, 0.0, 0.0, 0.0),
    (1, 0x01, 0.25, -0.5, 1.23, -9.87),
    (255, 0x03, -1.0, 1.0, -12.34, 9.87),
    (42, 0x01, 0.1234, -0.7654, 0.5, -0.5),
]

JS = r"""
require(%s);
function putI16(buf, off, v) {
  v = v >= 0 ? Math.round(v) : -Math.round(-v);
  if (v < 0) v += 0x10000;
  buf[off] = (v >> 8) & 0xFF; buf[off + 1] = v & 0xFF;
}
function buildTilt(seq, flags, gx, gy, ax, ay) {
  const b = new Uint8Array(15);
  b[0]=0xAA; b[1]=0x55; b[2]=1; b[3]=1; b[4]=seq&0xFF; b[5]=flags&0xFF;
  putI16(b,6,gx*10000); putI16(b,8,gy*10000); putI16(b,10,ax*100); putI16(b,12,ay*100);
  let s=0; for (let i=0;i<14;i++) s+=b[i]; b[14]=s&0xFF; return b;
}
const cases = JSON.parse(process.argv[1]);
const out = cases.map(c => Array.from(buildTilt(...c)).map(b=>b.toString(16).padStart(2,'0').toUpperCase()).join(' '));
process.stdout.write(JSON.stringify(out));
"""

def main():
    py_hex = []
    for (seq, flags, gx, gy, ax, ay) in CASES:
        frame = bt_tilt.build_tilt(seq, flags, gx, gy, ax, ay)
        assert len(frame) == bt_tilt.TILT_LEN, "帧长不对: %d" % len(frame)
        py_hex.append(" ".join("%02X" % b for b in frame))

    import json
    proto_path = os.path.join(ROOT, "web", "protocol.js").replace("\\", "/")
    js_hex = json.loads(subprocess.check_output(
        ["node", "-e", JS % json.dumps(proto_path), json.dumps(CASES)]).decode("utf-8"))

    ok = True
    for i, (a, b) in enumerate(zip(py_hex, js_hex)):
        same = (a == b)
        ok = ok and same
        print(("OK   " if same else "FAIL ") + "case %d" % i)
        if not same:
            print("  py:", a)
            print("  js:", b)
    print("\n%s" % ("PASS: device/web protocol identical"
                   if ok else "FAIL: protocol mismatch"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
