"""【模板】新的网页互动 —— 复制这个目录就是一个新互动。

范式（每个网页互动 = 一个网页 + 一个设备脚本 + 一套协议 + 一个画面）
--------------------------------------------------------------
1) 设备端（本文件，单文件自包含）
   * 只用固件模块（em_ble / em_display / em_system）+ 公共模块 ble_io
   * 每 SEND_PERIOD 毫秒把自己的数据打成帧，发给网页
   * 屏幕只显示本脚本自己的状态，不显示网页的内容
   * PC 断开 EXIT_AFTER 毫秒 -> 自动退出（否则设备会一直占着，
     网页就没法下发新脚本了）

2) 网页端
   * 协议：在 web/protocols/<name>.js 里 Proto.createProtocol('<name>', {...})
   * 画面：在 web/views/<name>.js 里挂 window.view = { onFrame, update, draw }
   * 页面：在 web/index.html 里改 window.CONFIG = { id, protocol }

3) 设备上怎么跑
   * 网页点「check_and_run」-> 检查版本 -> 不一致就 BLE 装到
     /sd/script/<id>/ -> 再 EXEC 启动器跑起来
   * USB（更快）：
       python tools/sync.py --port COMxx --install <id>

改完记得：
  * 网页端：web/protocols/<name>.js 注册协议 + web/views/<name>.js 写画面
  * 网页端：web/index.html 改 CONFIG（id / protocol）
  * 设备端：scripts/<id>/version.py 改 VERSION（唯一真相源，网页靠它判断要不要更新）
"""

import time
import math
import sys

# 公共模块在 SD 上（BLE 下发只能写平铺文件名，共享代码用 BLE 装过来）
sys.path.insert(0, '/sd/script/common')

import em_ble as ble
import em_display as disp
import em_system as esys

import ble_io

# ----------------------------------------------------------------- 元信息
SCRIPT_ID = "template"            # 和网页 CONFIG.id 一致（/sd/script/<id>/）
TITLE = "模板脚本"

# ----------------------------------------------------------------- 协议常量
# 这里的帧格式必须和 web/protocols/<name>.js 里注册的那套协议对得上。
# 下面这套是 TILT v1（15 字节）：
#   +0 AA 55 | +2 ver | +3 type | +4 seq | +5 flags
#   +6 gx(i16,×10000) | +8 gy(i16,×10000)
#   +10 ax(i16,×100) | +12 ay(i16,×100) | +14 crc8
MAGIC0, MAGIC1 = 0xAA, 0x55
PROTO_VER, TYPE_TILT = 1, 1
TILT_LEN = 15

# ----------------------------------------------------------------- 时序
IMU_PERIOD = 45        # ms 采一次 IMU
SEND_PERIOD = 50       # ms 发一帧给网页
UI_PERIOD = 100        # ms 刷屏幕
FRAME_SLEEP = 8
EXIT_AFTER = 8000      # ms 无 PC 连接就退出
BOOT_GRACE = 15000     # ms 开机没人连接也退出（方便网页下发新程序）

# ----------------------------------------------------------------- 倾斜换算
# 设备 +x 指向屏幕上方、+y 指向屏幕左方（实测）
DEV_X_AXIS = (0.0, -1.0)
DEV_Y_AXIS = (-1.0, 0.0)
G_NORM = 10.4
DEADZONE, ALPHA, CURVE, TILT_MAX = 0.012, 0.6, 0.65, 0.7

# ----------------------------------------------------------------- 配色
BG, PANEL, EDGE = 0x071727, 0x0B2233, 0x1D4A63
INK, MUTED, OK, ERR = 0x7BF9F6, 0x4E93A3, 0x4BE3A0, 0xFF7B7B
BUBBLE = 0x7BF9F6


def _curve(t, p):
    return t ** p if t >= 0 else -((-t) ** p)


def build_tilt(seq, flags, gx, gy, ax, ay):
    """组一帧 TILT v1（组帧算法和网页端逐字节一致，见 tests/em_protocol_test.py）。"""
    return ble_io.build_tilt(seq, flags, gx, gy, ax, ay)


class Script(object):
    def __init__(self):
        self.bias_x = self.bias_y = 0.0
        self.calibrated = False
        self.tilt_x = self.tilt_y = 0.0
        self.gx = self.gy = 0.0
        self.raw = (0.0, 0.0, 0.0)
        self.seq = 0
        self.sent = 0
        self.ever_connected = False
        self.lost_at = 0
        self.bubble_id = None
        self.bubble_xy = None
        self.labels = {}
        self.texts = {}

    # ---------------- IMU ----------------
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
        return self.calibrated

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

    # ---------------- 发送 ----------------
    def send(self):
        flags = 0x01 if self.calibrated else 0
        payload = build_tilt(self.seq, flags, self.gx, self.gy,
                             self.raw[0], self.raw[1])
        self.seq = (self.seq + 1) & 0xFF
        if not ble_io.send_raw(payload):
            if self.sent == 0:
                print("[%s] send failed" % SCRIPT_ID)
            return
        self.sent += 1

    # ---------------- 屏幕 ----------------
    def build_ui(self):
        disp.init_canvas()
        try:
            disp.set_backlight(90)
        except Exception:
            pass
        try:
            disp.set_bg_color(BG)
        except Exception:
            pass
        disp.draw_rect(0, 0, 240, 26, PANEL, EDGE, 1, False)
        disp.label_cn(8, 4, TITLE[:7], INK, False)
        self.labels["ble"] = disp.draw_label(150, 8, "BLE --", INK, 14, False)
        cx, cy, r = 120, 140, 60
        disp.draw_circle(cx, cy, r, PANEL, EDGE, 1, False)
        disp.draw_circle(cx, cy, 24, BG, EDGE, 1, False)
        disp.draw_line(cx - r + 6, cy, cx + r - 6, cy, EDGE, 1, False)
        disp.draw_line(cx, cy - r + 6, cx, cy + r - 6, EDGE, 1, False)
        self.bubble_id = disp.draw_circle(cx, cy, 10, BUBBLE, 0xFFFFFF, 1, False)
        self.bubble_xy = (cx, cy)
        self.labels["gx"] = disp.draw_label(10, 212, "GX 0.00  GY 0.00", INK, 14, False)
        self.labels["ang"] = disp.draw_label(10, 232, "TILT 0.0 deg", MUTED, 14, False)
        self.labels["id"] = disp.draw_label(10, 272, SCRIPT_ID, MUTED, 12, False)
        disp.label_cn(34, 294, "轻点屏幕 = 重新校准", MUTED, False)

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
        r = 44
        dx = int(max(-1.0, min(1.0, self.gx / TILT_MAX)) * r)
        dy = int(max(-1.0, min(1.0, self.gy / TILT_MAX)) * r)
        bx, by = 120 + dx, 140 + dy
        if self.bubble_xy != (bx, by):
            try:
                disp.set_pos(self.bubble_id, bx - 10, by - 10)
                self.bubble_xy = (bx, by)
            except Exception:
                pass
        self.set_text("gx", "GX %.2f  GY %.2f" % (self.gx, self.gy))
        self.set_text("ang", "TILT %.1f deg"
                      % math.degrees(math.atan2(self.gy, self.gx)))
        try:
            self.set_text("ble", "BLE OK" if ble.is_connected() else "BLE --")
        except Exception:
            pass

    # ---------------- 你的互动逻辑写在这里 ----------------
    def handle_tilt(self, gx, gy):
        """每帧调用：gx/gy 是 -1..1 的归一化倾斜。"""
        pass

    # ---------------- 生命周期 ----------------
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
        print("[%s] 开始运行，广播名 %s" % (SCRIPT_ID, ble.device_name()))
        self.calibrate(20)
        last_imu = last_send = last_ui = 0
        while True:
            now = time.ticks_ms()
            if time.ticks_diff(now, last_imu) >= IMU_PERIOD:
                last_imu = now
                self.update_tilt()
                self.handle_tilt(self.gx, self.gy)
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
