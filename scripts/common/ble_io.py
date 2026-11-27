"""公共模块：BLE 收发 + TILT v1 协议组帧 + 版本读取。

多个网页互动共用这一份（设备上放在 /sd/script/common/）。
放在 SD 而不是 flash 根目录的原因：SD 空间大、可放多个文件，
而 flash 根目录是「可被 EXEC 的入口区」，只放启动器。

用的时候：
    import sys
    sys.path.insert(0, '/sd/script/common')
    import ble_io
"""

import time

import em_ble as ble

# ----------------------------------------------------------------- TILT v1
MAGIC0, MAGIC1 = 0xAA, 0x55
PROTO_VER = 1
TYPE_TILT = 1
TILT_LEN = 15


def _put_i16(buf, off, v):
    """写 i16（大端），四舍五入远离零，和网页端 JS 写法一致。"""
    if v >= 0:
        v = int(v + 0.5)
    else:
        v = -int(-v + 0.5)
    if v > 32767:
        v = 32767
    elif v < -32768:
        v = -32768
    if v < 0:
        v += 0x10000
    buf[off] = (v >> 8) & 0xFF
    buf[off + 1] = v & 0xFF


def build_tilt(seq, flags, gx, gy, ax, ay):
    """组一帧 TILT v1（15 字节）。

    +0 AA 55 | +2 ver | +3 type | +4 seq | +5 flags
    +6 gx(i16,×10000) | +8 gy(i16,×10000)
    +10 ax(i16,×100) | +12 ay(i16,×100) | +14 crc8
    """
    b = bytearray(TILT_LEN)
    b[0], b[1], b[2], b[3] = MAGIC0, MAGIC1, PROTO_VER, TYPE_TILT
    b[4], b[5] = seq & 0xFF, flags & 0xFF
    _put_i16(b, 6, gx * 10000.0)
    _put_i16(b, 8, gy * 10000.0)
    _put_i16(b, 10, ax * 100.0)
    _put_i16(b, 12, ay * 100.0)
    s = 0
    for i in range(TILT_LEN - 1):
        s += b[i]
    b[TILT_LEN - 1] = s & 0xFF
    return bytes(b)


def send_tilt(seq, flags, gx, gy, ax, ay):
    """组帧 + 发出。返回 True/False。"""
    payload = build_tilt(seq, flags, gx, gy, ax, ay)
    try:
        if hasattr(ble, "pc_trs"):
            ble.pc_trs(payload)
        else:
            ble.pc_send(payload, 0x80D2)
        return True
    except Exception:
        return False


def send_raw(payload):
    """发任意字节（自定义协议用）。"""
    try:
        if hasattr(ble, "pc_trs"):
            ble.pc_trs(payload)
        else:
            ble.pc_send(payload, 0x80D2)
        return True
    except Exception:
        return False


# ----------------------------------------------------------------- 连接状态
def pc_connected():
    """PC 是否连着（决定要不要退出）。"""
    try:
        return bool(ble.is_connected())
    except Exception:
        return False


def device_name():
    try:
        return ble.device_name()
    except Exception:
        return "?"


def ble_enable(on=True):
    try:
        ble.enable(on)
        return True
    except Exception:
        return False


# ----------------------------------------------------------------- 版本
def read_version(path):
    """从 version.py 里读 VERSION 字段（读不到返回 None）。"""
    try:
        f = open(path)
        try:
            text = f.read()
        finally:
            f.close()
    except Exception:
        return None
    for line in text.split("\n"):
        line = line.strip()
        if line.startswith("VERSION"):
            eq = line.find("=")
            if eq > 0:
                return line[eq + 1:].strip().strip("\"'")
    return None


def version_of(script_id):
    """读 /sd/script/<id>/version.py 的 VERSION。"""
    return read_version("/sd/script/%s/version.py" % script_id)
