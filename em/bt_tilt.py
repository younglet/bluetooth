"""EM 蓝牙倾斜遥控器（单文件，可直接被网页下发运行）。

作用
----
1. 读 IMU，把「屏幕平面内的重力方向」换算成倾斜向量 (gx, gy)，范围 -1..+1
   （gx 正 = 球往网页画面右边滚，gy 正 = 球往网页画面下边滚）。
2. 通过 BLE(Com-B TRS) 每 50ms 发一帧自定义 **TILT v1** 协议给网页。
3. 本机屏幕 **只显示倾斜数据状态**（水平仪气泡 / 数值 / 蓝牙连接状态），
   关卡、星星这些全部在网页上显示。

TILT v1 帧（15 字节，大端，和 web/protocol.js 一一对应）
    +0  AA 55      帧头
    +2  ver=1
    +3  type=1 (TILT)
    +4  seq        递增序号
    +5  flags      bit0 已校准 / bit1 屏幕朝下
    +6  gx  i16    倾斜 x（比例 10000）
    +8  gy  i16    倾斜 y（比例 10000）
    +10 ax  i16    原始加速度 x（m/s^2，比例 100）
    +12 ay  i16    原始加速度 y（比例 100）
    +14 crc8       sum(前14字节) & 0xFF

运行方式
--------
A. USB：  mpremote connect COMxx run :bt_tilt.py
B. 网页： 连上蓝牙后点「下发遥控程序到设备」，本页会自动把本文件
          拆成 Com-B 帧（BEGIN/DATA/END/EXEC）发给设备执行。

注意：只能有这一个文件，不要 import 本地模块（网页下发时没有文件系统）。
"""

import time
import math

import em_display as disp
import em_ble as ble
import em_system as esys

# ----------------------------------------------------------------- 协议常量
MAGIC0 = 0xAA
MAGIC1 = 0x55
PROTO_VER = 1
TYPE_TILT = 1
TILT_LEN = 15

# ----------------------------------------------------------------- 时序
IMU_PERIOD = 45        # ms 采一次 IMU（单次读 ~22ms，20Hz 够用）
SEND_PERIOD = 50       # ms 发一帧给网页（~20Hz）
UI_PERIOD = 100        # ms 刷一次屏幕文字
FRAME_SLEEP = 8       # ms 让出 CPU 给 LVGL
EXIT_AFTER = 8000     # ms 没有 PC 连接多久后退出程序
BOOT_GRACE = 15000    # ms 开机后多久还没人连接就退出（让网页能下发新程序）

# ----------------------------------------------------------------- 倾斜换算
# 设备系 -> 屏幕系：+x 指向屏幕上方，+y 指向屏幕左方（实测）
DEV_X_AXIS = (0.0, -1.0)
DEV_Y_AXIS = (-1.0, 0.0)
G_NORM = 10.4
DEADZONE = 0.012       # ≈0.7° 死区
ALPHA = 0.6            # 低通滤波
CURVE = 0.65           # 响应曲线 <1：把小倾角放大，好控
TILT_MAX = 0.7         # 最大约 45°
FACE_DOWN_Z = -6.0     # 屏幕朝下判定

# ----------------------------------------------------------------- 配色
BG = 0x071727
PANEL = 0x0B2233
EDGE = 0x1D4A63
INK = 0x7BF9F6
MUTED = 0x4E93A3
OK = 0x4BE3A0
ERR = 0xFF7B7B
BUBBLE = 0x7BF9F6

IDLE_TOUCH = (239, 0)  # 本机触摸坏掉时 idle 坐标
TAP_GUARD = 250       # ms，两次点击最小间隔


def _curve(t, p):
    """带符号的幂曲线，|t|^p。"""
    if t >= 0:
        return t ** p
    return -((-t) ** p)


def _put_i16(buf, off, v):
    # 四舍五入（远离零），和网页端 JS 的写法保持一致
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
    """组一帧 TILT v1。"""
    b = bytearray(TILT_LEN)
    b[0] = MAGIC0
    b[1] = MAGIC1
    b[2] = PROTO_VER
    b[3] = TYPE_TILT
    b[4] = seq & 0xFF
    b[5] = flags & 0xFF
    _put_i16(b, 6, gx * 10000.0)
    _put_i16(b, 8, gy * 10000.0)
    _put_i16(b, 10, ax * 100.0)
    _put_i16(b, 12, ay * 100.0)
    s = 0
    for i in range(TILT_LEN - 1):
        s += b[i]
    b[TILT_LEN - 1] = s & 0xFF
    return bytes(b)


class Remote(object):
    def __init__(self):
        self.bias_x = 0.0
        self.bias_y = 0.0
        self.calibrated = False
        self.tilt_x = 0.0
        self.tilt_y = 0.0
        self.gx = 0.0
        self.gy = 0.0
        self.raw = (0.0, 0.0, 0.0)
        self.face_down = False
        self.seq = 0
        self.sent = 0
        self.last_tx = 0
        self.ble_on = False
        # 屏幕对象
        self.bubble_id = None
        self.bubble_xy = None
        self.labels = {}
        self.texts = {}
        self.last_touch = IDLE_TOUCH
        self.last_tap = 0
        self.rate = 0
        self.sent_mark = 0
        self.rate_mark = time.ticks_ms()
        self.bat = "--"
        self.bat_mark = 0
        self.ever_connected = False
        self.lost_at = 0            # 断连时刻（0 = 还连着）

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
        """把当前姿态当零点（控制器平放在桌上时调用）。"""
        sx = 0.0
        sy = 0.0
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
            self.tilt_x = 0.0
            self.tilt_y = 0.0
            self.gx = 0.0
            self.gy = 0.0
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
        ux = ax - self.bias_x
        uy = ay - self.bias_y
        # 比力(设备系) -> 重力(屏幕系: x 右, y 下)
        sx = -(ux * DEV_X_AXIS[0] + uy * DEV_Y_AXIS[0]) / mag
        sy = -(ux * DEV_X_AXIS[1] + uy * DEV_Y_AXIS[1]) / mag
        if sx > TILT_MAX:
            sx = TILT_MAX
        elif sx < -TILT_MAX:
            sx = -TILT_MAX
        if sy > TILT_MAX:
            sy = TILT_MAX
        elif sy < -TILT_MAX:
            sy = -TILT_MAX
        if abs(sx) < DEADZONE:
            sx = 0.0
        if abs(sy) < DEADZONE:
            sy = 0.0
        self.tilt_x += ALPHA * (sx - self.tilt_x)
        self.tilt_y += ALPHA * (sy - self.tilt_y)
        self.gx = _curve(self.tilt_x, CURVE)
        self.gy = _curve(self.tilt_y, CURVE)
        self.face_down = (az < FACE_DOWN_Z)

    # ---------------- 发送 ----------------
    def send(self):
        flags = 0
        if self.calibrated:
            flags |= 0x01
        if self.face_down:
            flags |= 0x02
        payload = build_tilt(self.seq, flags, self.gx, self.gy,
                             self.raw[0], self.raw[1])
        self.seq = (self.seq + 1) & 0xFF
        try:
            if hasattr(ble, "pc_trs"):
                ble.pc_trs(payload)
            else:
                ble.pc_send(payload, 0x80D2)
            self.sent += 1
            self.last_tx = time.ticks_ms()
        except Exception as e:
            if self.sent == 0:
                print("[bt] send failed:", e)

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

        # 顶部状态条
        disp.draw_rect(0, 0, 240, 26, PANEL, EDGE, 1, False)
        disp.label_cn(8, 4, "倾斜遥控", INK, False)
        self.labels["ble"] = disp.draw_label(150, 8, "BLE --", INK, 14, False)
        self.labels["conn"] = disp.draw_label(196, 8, "", OK, 14, False)

        # 水平仪
        cx, cy, r = 120, 140, 60
        disp.draw_circle(cx, cy, r, PANEL, EDGE, 1, False)
        disp.draw_circle(cx, cy, 24, BG, EDGE, 1, False)
        disp.draw_line(cx - r + 6, cy, cx + r - 6, cy, EDGE, 1, False)
        disp.draw_line(cx, cy - r + 6, cx, cy + r - 6, EDGE, 1, False)
        self.bubble_id = disp.draw_circle(cx, cy, 10, BUBBLE, 0xFFFFFF, 1, False)
        self.bubble_xy = (cx, cy)

        # 数值
        self.labels["gx"] = disp.draw_label(10, 212, "GX +0.00  GY +0.00", INK, 14, False)
        self.labels["ang"] = disp.draw_label(10, 232, "TILT  0 deg", MUTED, 14, False)
        self.labels["raw"] = disp.draw_label(10, 252, "RAW 0.00 0.00", MUTED, 12, False)
        self.labels["rate"] = disp.draw_label(10, 272, "PKT 0 Hz  BAT --", MUTED, 12, False)

        # 底部提示（中文同一时刻只留一个）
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
        # 气泡：跟着重力方向（球会滚的方向）走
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
        ang = math.degrees(math.atan2(self.gy, self.gx))
        self.set_text("ang", "TILT %.1f deg" % ang)
        self.set_text("raw", "RAW %.2f %.2f" % (self.raw[0], self.raw[1]))
        try:
            conn = ble.is_connected()
        except Exception:
            conn = False
        self.set_text("ble", "BLE OK" if conn else "BLE --")
        self.set_text("conn", "PC" if conn else "")
        now = time.ticks_ms()
        # 实际发包频率
        if time.ticks_diff(now, self.rate_mark) >= 1000:
            dt = time.ticks_diff(now, self.rate_mark) / 1000.0
            self.rate = int((self.sent - self.sent_mark) / dt)
            self.sent_mark = self.sent
            self.rate_mark = now
        # 电量 5 秒读一次（ADC 读得慢）
        if time.ticks_diff(now, self.bat_mark) >= 5000:
            self.bat_mark = now
            try:
                self.bat = "%d%%" % esys.get_bat_level()
            except Exception:
                self.bat = "--"
        self.set_text("rate", "PKT %d Hz  BAT %s" % (self.rate, self.bat))

    # ---------------- 触摸：重新校准 ----------------
    def check_touch(self, now):
        try:
            tx, ty, pressed = disp.get_touch()
        except Exception:
            return
        edge = False
        if pressed and not getattr(self, "_prev_pressed", 0):
            edge = True
        elif (tx, ty) != self.last_touch:
            edge = (tx, ty) != IDLE_TOUCH
        self._prev_pressed = pressed
        self.last_touch = (tx, ty)
        if edge and time.ticks_diff(now, self.last_tap) >= TAP_GUARD:
            self.last_tap = now
            self.calibrate()
            self.set_text("gx", "GX %.2f  GY %.2f" % (self.gx, self.gy))
            print("[bt] recalibrated at (%.2f, %.2f)" % (self.bias_x, self.bias_y))

    # ---------------- 主循环 ----------------
    def _pc_connected(self):
        try:
            return bool(ble.is_connected())
        except Exception:
            return False

    def should_exit(self, now):
        """PC 长时间没连 -> 退出程序，把设备让出来给网页下发新程序。

        实测：设备上只要有 MicroPython 脚本在跑，网页的 Com-B 脚本下发命令
        会被固件直接忽略（一个应答都没有）。所以网页要重新下发时，
        先断开蓝牙 -> 本程序检测到断连后自动退出 -> 网页再连回来下发。
        """
        conn = self._pc_connected()
        if conn:
            self.ever_connected = True
            self.lost_at = 0
            return False
        if self.lost_at == 0:
            self.lost_at = now
            return False
        lost = time.ticks_diff(now, self.lost_at)
        if self.ever_connected:
            if lost >= EXIT_AFTER:
                return True
        elif lost >= BOOT_GRACE:
            return True
        return False

    def run(self):
        self.build_ui()
        try:
            ble.enable(True)
            self.ble_on = True
        except Exception as e:
            print("[bt] ble.enable failed:", e)
        print("[bt] device name:", ble.device_name())
        self.set_text("ble", "BLE --")

        print("[bt] 正在校准，请把控制器平放在桌面上...")
        self.calibrate(20)
        print("[bt] bias = (%.3f, %.3f)" % (self.bias_x, self.bias_y))

        last_imu = 0
        last_send = 0
        last_ui = 0
        while True:
            now = time.ticks_ms()

            if time.ticks_diff(now, last_imu) >= IMU_PERIOD:
                last_imu = now
                self.update_tilt()

            if time.ticks_diff(now, last_send) >= SEND_PERIOD:
                last_send = now
                self.send()

            if time.ticks_diff(now, last_ui) >= UI_PERIOD:
                last_ui = now
                self.update_ui()
                self.check_touch(now)

            if self.should_exit(now):
                print("[bt] 没有 PC 连接，程序退出（网页可以下发新程序了）")
                try:
                    disp.label_cn(40, 150, "无PC连接，程序退出", MUTED, False)
                except Exception:
                    pass
                time.sleep_ms(1500)
                break

            time.sleep_ms(FRAME_SLEEP)


def main():
    try:
        Remote().run()
    except KeyboardInterrupt:
        pass
    except Exception as e:
        import sys
        print("bt_tilt error:", e)
        try:
            sys.print_exception(e)
        except Exception:
            pass
        time.sleep_ms(500)


# 固件的脚本下发机制用什么名字跑不确定，所以这里直接执行（不判断 __name__）；
# 只在真机（有 time.ticks_ms）上跑，PC 上 import 本文件做协议测试不会误启动。
if hasattr(time, "ticks_ms"):
    main()
