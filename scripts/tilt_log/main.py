"""倾斜数据监视器 —— 另一个网页互动的设备端主程序（示例）。

网页互动契约
  id       : tilt_log
  协议     : tilt_v1（多发一种 type=2 状态帧，协议表里已定义）
  画面     : 自己写一个 web/views/<name>.js（挂 window.view）
  设备屏幕 : 显示当前角度 / 峰值

设备上的目录布局
  /sd/script/tilt_log/main.py       <- 本文件
  /sd/script/tilt_log/version.py    <- 版本号
  /sd/script/common/ble_io.py       <- 公共模块

这个脚本演示「同一个遥控器可以承载完全不同的网页互动」：
设备只负责采集 + 发数据 + 控制外设，页面负责呈现。
"""

import sys

sys.path.insert(0, '/sd/script/common')

import time
import math

import em_ble as ble
import em_display as disp
import em_system as esys

import ble_io

# 版本号来自同目录的 version.py（唯一真相源）
from version import VERSION, SCRIPT_ID, BUILD

TITLE = "倾斜监视"

# ----------------------------------------------------------------- 协议
TYPE_STATUS = 2          # 本脚本额外发一种帧：状态（角度/峰值）

# ----------------------------------------------------------------- 时序
IMU_PERIOD = 45
SEND_PERIOD = 50
UI_PERIOD = 100
FRAME_SLEEP = 8
EXIT_AFTER = 8000
BOOT_GRACE = 15000

# ----------------------------------------------------------------- 倾斜换算
DEV_X_AXIS = (0.0, -1.0)
DEV_Y_AXIS = (-1.0, 0.0)
G_NORM = 10.4
DEADZONE, ALPHA, CURVE, TILT_MAX = 0.012, 0.6, 0.65, 0.7

# ----------------------------------------------------------------- 配色
BG, PANEL, EDGE = 0x071727, 0x0B2233, 0x1D4A63
INK, MUTED, OK, ERR, WARN = 0x7BF9F6, 0x4E93A3, 0x4BE3A0, 0xFF7B7B, 0xFFC857


def _curve(t, p):
    return t ** p if t >= 0 else -((-t) ** p)




def build_tilt(seq, flags, gx, gy, ax, ay):
    return ble_io.build_tilt(seq, flags, gx, gy, ax, ay)




def build_status(seq, angle, peak):
    """状态帧：AA55 | ver | 02 | seq | angle(i16, 0.1度) | peak(i16, 0.01) | crc8"""
    b = bytearray(10)
    b[0], b[1], b[2], b[3] = ble_io.MAGIC0, ble_io.MAGIC1, ble_io.PROTO_VER, TYPE_STATUS
    b[4] = seq & 0xFF
    ble_io._put_i16(b, 5, angle * 10.0)
    ble_io._put_i16(b, 7, peak * 100.0)
    s = 0
    for i in range(len(b) - 1):
        s += b[i]
    b[len(b) - 1] = s & 0xFF
    return bytes(b)


class Script(object):
    def __init__(self):
        self.bias_x = self.bias_y = 0.0
        self.calibrated = False
        self.tilt_x = self.tilt_y = 0.0
        self.gx = self.gy = 0.0
        self.raw = (0.0, 0.0, 0.0)
        self.seq = 0
        self.ever_connected = False
        self.lost_at = 0
        self.peak = 0.0
        self.angle = 0.0
        self.labels = {}
        self.texts = {}

    def _read_acc(self):
        try:
            a = esys.get_imu_acc()
        except Exception:
            return None
        if not a or len(a) < 3:
            return None
        try:
            return float(a[0]), float(a[1]), float(a[2])
        except (TypeError, ValueError):
            return None

    def calibrate(self, n=16):
        sx = sy = 0.0
        cnt = 0
        for _ in range(n):
            a = self._read_acc()
            if a is not None:
                sx += a[0]
                sy += a[1]
                cnt += 1
            time.sleep_ms(4)
        if cnt:
            self.bias_x = sx / cnt
            self.bias_y = sy / cnt
            self.calibrated = True
            self.tilt_x = self.tilt_y = 0.0
            self.gx = self.gy = 0.0

    def update_tilt(self):
        a = self._read_acc()
        if a is None:
            return
        ax, ay, az = a
        self.raw = a
        mag = math.sqrt(ax * ax + ay * ay + az * az)
        if mag < 1.0:
            mag = G_NORM
        ux, uy = ax - self.bias_x, ay - self.bias_y
        sx = -(ux * DEV_X_AXIS[0] + uy * DEV_Y_AXIS[0]) / mag
        sy = -(ux * DEV_X_AXIS[1] + uy * DEV_Y_AXIS[1]) / mag
        sx = max(-TILT_MAX, min(TILT_MAX, sx))
        sy = max(-TILT_MAX, min(TILT_MAX, sy))
        if abs(sx) < DEADZONE:
            sx = 0.0
        if abs(sy) < DEADZONE:
            sy = 0.0
        self.tilt_x += ALPHA * (sx - self.tilt_x)
        self.tilt_y += ALPHA * (sy - self.tilt_y)
        self.gx = _curve(self.tilt_x, CURVE)
        self.gy = _curve(self.tilt_y, CURVE)
        self.angle = math.degrees(math.atan2(self.gy, self.gx))
        mag2 = math.sqrt(self.gx * self.gx + self.gy * self.gy)
        if mag2 > self.peak:
            self.peak = mag2

    def send(self):
        flags = 0x01 if self.calibrated else 0
        try:
            if hasattr(ble, "pc_trs"):
                ble.pc_trs(build_tilt(self.seq, flags, self.gx, self.gy,
                                     self.raw[0], self.raw[1]))
                ble.pc_trs(build_status(self.seq, self.angle, self.peak))
            else:
                ble.pc_send(build_tilt(self.seq, flags, self.gx, self.gy,
                                       self.raw[0], self.raw[1]), 0x80D2)
            self.seq = (self.seq + 1) & 0xFF
        except Exception:
            pass

    def set_rgb(self):
        """板载 RGB：按倾斜方向点亮（网页上能看到颜色跟着手走）。"""
        try:
            r = int(min(1.0, max(0.0, self.gx + 0.3)) * 255)
            g = int(min(1.0, max(0.0, 0.3 - abs(self.gx))) * 255)
            b = int(min(1.0, max(0.0, self.gy + 0.3)) * 255)
            esys.set_rgb((r << 16) | (g << 8) | b)
        except Exception:
            pass

    def build_ui(self):
        disp.init_canvas()
        try:
            disp.set_bg_color(BG)
        except Exception:
            pass
        disp.draw_rect(0, 0, 240, 26, PANEL, EDGE, 1, False)
        disp.label_cn(8, 4, TITLE[:7], INK, False)
        self.labels["ble"] = disp.draw_label(150, 8, "BLE --", INK, 14, False)
        self.labels["a"] = disp.draw_label(10, 60, "ANGLE 0.0 deg", INK, 14, False)
        self.labels["p"] = disp.draw_label(10, 84, "PEAK 0.00", WARN, 14, False)
        self.labels["g"] = disp.draw_label(10, 108, "GX 0.00 GY 0.00", MUTED, 14, False)
        self.labels["id"] = disp.draw_label(10, 140, SCRIPT_ID, MUTED, 12, False)
        disp.label_cn(34, 200, "轻点屏幕 = 重新校准", MUTED, False)

    def set_text(self, key, text):
        if self.texts.get(key) == text:
            return
        self.texts[key] = text
        oid = self.labels.get(key)
        if oid is None:
            return
        try:
            disp.set_label_text(oid, text)
        except Exception:
            pass

    def update_ui(self):
        self.set_text("a", "ANGLE %.1f deg" % self.angle)
        self.set_text("p", "PEAK %.2f" % self.peak)
        self.set_text("g", "GX %.2f GY %.2f" % (self.gx, self.gy))
        try:
            self.set_text("ble", "BLE OK" if ble.is_connected() else "BLE --")
        except Exception:
            pass

    def should_exit(self, now):
        try:
            conn = bool(ble.is_connected())
        except Exception:
            conn = False
        if conn:
            self.ever_connected = True
            self.lost_at = 0
            return False
        if self.lost_at == 0:
            self.lost_at = now
            return False
        lost = time.ticks_diff(now, self.lost_at)
        if self.ever_connected:
            return lost >= EXIT_AFTER
        return lost >= BOOT_GRACE

    def run(self):
        self.build_ui()
        try:
            ble.enable(True)
        except Exception:
            pass
        print("[%s] v%s 启动" % (SCRIPT_ID, VERSION))
        self.calibrate(20)
        last_imu = last_send = last_ui = 0
        while True:
            now = time.ticks_ms()
            if time.ticks_diff(now, last_imu) >= IMU_PERIOD:
                last_imu = now
                self.update_tilt()
                self.set_rgb()
            if time.ticks_diff(now, last_send) >= SEND_PERIOD:
                last_send = now
                self.send()
            if time.ticks_diff(now, last_ui) >= UI_PERIOD:
                last_ui = now
                self.update_ui()
            if self.should_exit(now):
                print("[%s] 无 PC 连接，退出" % SCRIPT_ID)
                return
            time.sleep_ms(FRAME_SLEEP)


try:
    Script().run()
except KeyboardInterrupt:
    pass
except Exception as e:
    import sys
    print("[%s] error:" % SCRIPT_ID, e)
    try:
        sys.print_exception(e)
    except Exception:
        pass
    time.sleep_ms(500)
