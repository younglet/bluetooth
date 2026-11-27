"""IMU -> 屏幕平面内的重力加速度。

设备放在桌面上（屏幕朝上），用倾斜来"倒"小球。
IMU 读数经 UART 同步取回，单次约 22ms，所以采样频率控制在 ~20Hz，
中间帧沿用上一次的重力值（倾斜是慢变量，够用）。

坐标系约定
----------
设备系: x 向右, y 指向屏幕"上方"(远离使用者), z 垂直屏幕向外。
屏幕系: x 向右, y 向下。
加速度计静止时读到的是比力 f = -g（g 为重力矢量在设备系的分量）。

实测（2026 控制器平放，用户反馈反了 90°）本板 IMU 的轴向是:
    设备 +x -> 屏幕"上方"    设备 +y -> 屏幕"左方"
所以屏幕平面内的重力分量为:

    g_screen = -(u_x * DEV_X_AXIS + u_y * DEV_Y_AXIS)

其中 u = (ax-bias_x, ay-bias_y) 是比力在设备系的平面分量。
若以后发现方向又反了，只改下面两个向量即可。
"""

import math

try:
    import em_system
except ImportError:      # PC 上做纯逻辑测试时用不到
    em_system = None

from . import scene

# 设备轴在屏幕坐标系里的方向
DEV_X_AXIS = (0.0, -1.0)    # 设备 +x 指向屏幕上方
DEV_Y_AXIS = (-1.0, 0.0)    # 设备 +y 指向屏幕左方

G_NORM = 10.4           # 静止时 |a| 的典型值 (m/s^2)，只用于归一化


def _curve(t, p):
    """带符号的幂曲线：|t|^p，符号保留。p<1 时小倾角被放大。"""
    if t >= 0:
        return t ** p
    return -((-t) ** p)


class TiltSensor(object):
    """带零偏校准 + 低通滤波的倾斜传感器。"""

    def __init__(self, gain=None, deadzone=0.012, alpha=0.6, curve=0.65,
                 face_down_z=-6.0):
        self.gain = scene.GRAV_GAIN if gain is None else gain
        self.deadzone = deadzone     # 死区（归一化后），0.012 ≈ 0.7°
        self.alpha = alpha           # 低通
        self.curve = curve           # 响应曲线指数：<1 = 小倾角放大（更好控）
        self.face_down_z = face_down_z   # z 小于它就认为屏幕朝下
        self.face_down_time = 0.0
        self.recal_count = 0
        self.bias_x = 0.0
        self.bias_y = 0.0
        self.tilt_x = 0.0      # -1..1，屏幕系
        self.tilt_y = 0.0
        self.gx = 0.0
        self.gy = 0.0
        self.ok = False

    # ---------- 原始读取 ----------
    @staticmethod
    def _raw():
        if em_system is None:
            return None
        try:
            a = em_system.get_imu_acc()
        except Exception:
            return None
        if not a or len(a) < 3:
            return None
        try:
            return float(a[0]), float(a[1]), float(a[2])
        except (TypeError, ValueError):
            return None

    # ---------- 校准（设备平放时调用，把当前姿态当作零点） ----------
    def calibrate(self, n=20):
        sx = sy = 0.0
        cnt = 0
        for _ in range(n):
            a = self._raw()
            if a is not None:
                sx += a[0]
                sy += a[1]
                cnt += 1
            try:
                import time
                time.sleep_ms(4)
            except ImportError:
                pass
        if cnt:
            self.bias_x = sx / cnt
            self.bias_y = sy / cnt
            self.ok = True
        return self.ok

    # ---------- 每帧更新 ----------
    def update(self, dt=0.0):
        a = self._raw()
        if a is None:
            return self.gx, self.gy
        ax, ay, az = a
        mag = math.sqrt(ax * ax + ay * ay + az * az)
        if mag < 1.0:
            mag = G_NORM
        ux = ax - self.bias_x
        uy = ay - self.bias_y
        # 比力(设备系) -> 重力(屏幕系)
        sx = -(ux * DEV_X_AXIS[0] + uy * DEV_Y_AXIS[0]) / mag
        sy = -(ux * DEV_X_AXIS[1] + uy * DEV_Y_AXIS[1]) / mag
        # 限幅（最大约 45°）
        if sx > 0.7:
            sx = 0.7
        elif sx < -0.7:
            sx = -0.7
        if sy > 0.7:
            sy = 0.7
        elif sy < -0.7:
            sy = -0.7
        # 死区
        if abs(sx) < self.deadzone:
            sx = 0.0
        if abs(sy) < self.deadzone:
            sy = 0.0
        # 低通
        self.tilt_x += self.alpha * (sx - self.tilt_x)
        self.tilt_y += self.alpha * (sy - self.tilt_y)

        # 响应曲线：小倾角放大，手感更跟手（|t|^0.65）
        self.gx = _curve(self.tilt_x, self.curve) * self.gain
        self.gy = _curve(self.tilt_y, self.curve) * self.gain

        # 屏幕朝下（翻转设备）计时，供上层做“重新校准 / 跳过本关”手势
        self.z = az
        if az < self.face_down_z:
            self.face_down_time += dt
        else:
            self.face_down_time = 0.0
        return self.gx, self.gy

    def reset_face_down(self):
        self.face_down_time = 0.0

    def recenter(self):
        """把当前姿态重新设为零点（游戏中点 HUD 右上角）。"""
        a = self._raw()
        if a is not None:
            self.bias_x = a[0]
            self.bias_y = a[1]
        self.tilt_x = 0.0
        self.tilt_y = 0.0
        self.gx = 0.0
        self.gy = 0.0
        self.recal_count += 1
        self.face_down_time = 0.0
