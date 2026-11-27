"""重力小球 —— EM 控制器（平放在桌面）用 IMU 倾斜来玩。

玩法：控制器平放在桌面上，用手把一端稍微抬起/按下，
      IMU 读出屏幕平面内的重力分量，小球就往那边滚。
      收集星星，最后滚进绿色终点；掉进洞里就重来。

运行（设备端）：
    mpremote connect COM41 run :gravityball.py
"""

import time

import em_display as disp

from gravityball_app import levels, scene, render
from gravityball_app.tilt import TiltSensor
from gravityball_app.sound import Sound
from gravityball_app import record

IMU_PERIOD = 45        # ms 采样一次（IMU 单次读 ~22ms，20Hz 足够）
FRAME_SLEEP = 0.008    # 让出 CPU 给 LVGL
TAP_GUARD = 120        # ms，抬手后多久才允许下一次点击
BUMP_SPEED = 130.0     # 撞墙速度超过这个值才响
BUMP_COOLDOWN = 220    # ms，撞墙音效最小间隔
IDLE_TOUCH = (239, 0)   # 本机无触摸时的坐标（pressed 恒 0，只能靠坐标跳变判断）
DEAD_HOLD = 1200       # ms，失败提示停留后自动重开本关
CLEAR_HOLD = 1500      # ms，过关提示停留后自动进下一关（同 sudoku）
FINISH_HOLD = 4000     # ms，全部通关提示停留后自动从头开始
RECAL_HOLD = 1.2       # s，屏幕朝下保持多久 -> 重新校准零点
SKIP_HOLD = 3.5        # s，屏幕朝下保持多久 -> 跳过本关


class App(object):
    def __init__(self):
        self.r = render.Renderer()
        self.tilt = TiltSensor()
        self.sound = Sound()
        self.idx = 0
        self.total_score = 0
        self.best = record.load()
        self.state = "play"
        self.msg_at = 0
        self.score = 0
        self.game = scene.Game(levels.LEVELS[0])
        self.prev_collected = list(self.game.collected)
        self.tick = 0
        self.tick_at = time.ticks_ms()
        self.last_bump = 0
        self.touch = (-1, -1, 0)
        self.last_xy = IDLE_TOUCH
        self.last_tap = time.ticks_ms()
        self.recal_shown = False

    # ---------------- 关卡 ----------------
    def load_level(self, idx, rebuild=True):
        self.idx = idx
        self.game = scene.Game(levels.LEVELS[idx])
        self.prev_collected = list(self.game.collected)
        self.state = "play"
        self.r.hide_message()
        if rebuild:
            self.r.build_level(self.game.level)

    def restart_level(self):
        self.game.reset()
        self.prev_collected = list(self.game.collected)
        self.state = "play"
        self.r.hide_message()
        self.r.build_level(self.game.level)

    # ---------------- 交互 ----------------
    def on_tap(self, tx, ty):
        self.sound.play("click")
        if self.state == "play":
            # 点 HUD 右上角 -> 重新校准零点
            if ty < scene.TOP_BAR and tx > scene.WIDTH - 60:
                self.tilt.recenter()
            return
        if self.state == "dead":
            self.restart_level()
            return
        if self.state == "clear":
            if self.idx + 1 < len(levels.LEVELS):
                self.load_level(self.idx + 1)
            else:
                self.state = "finish"
                self.msg_at = time.ticks_ms()
                self.r.show_message("全部通关 共%d分" % self.total_score)
            return
        if self.state == "finish":
            self.total_score = 0
            self.load_level(0)

    # ---------------- 翻转手势（触摸坏了，用翻转代替点击） ----------------
    def check_gesture(self, now):
        """屏幕朝下：1.2s -> 重新校准；3.5s -> 跳过本关。"""
        hold = self.tilt.face_down_time
        if hold >= SKIP_HOLD:
            self.tilt.reset_face_down()
            self.sound.play("click")
            print("[gesture] skip level L%d" % (self.idx + 1))
            if self.idx + 1 < len(levels.LEVELS):
                self.load_level(self.idx + 1)
            else:
                self.total_score = 0
                self.load_level(0)
            return
        if hold >= RECAL_HOLD and not self.recal_shown:
            self.recal_shown = True
            self.tilt.recenter()
            print("[gesture] recalibrate")
            self.r.show_message("已重新校准 继续保持可跳关")
            self.msg_at = now
        elif hold == 0.0:
            self.recal_shown = False

    # ---------------- 主循环 ----------------
    def run(self):
        disp.init_canvas()
        try:
            disp.set_backlight(90)
        except Exception:
            pass

        self.r.build_level(self.game.level)
        self.r.show_message("请把控制器平放在桌面")
        time.sleep_ms(300)
        print("sound:", self.sound.enabled, self.sound.have)
        self.tilt.calibrate(20)
        self.r.hide_message()

        last = time.ticks_ms()
        last_imu = 0
        prev_pressed = 0

        while True:
            t = time.ticks_ms()
            dt = (t - last) / 1000.0
            last = t
            if dt > 0.06:
                dt = 0.06

            # --- IMU 采样（~20Hz） ---
            if time.ticks_diff(t, last_imu) >= IMU_PERIOD:
                last_imu = t
                self.tilt.update(dt)
                self.check_gesture(t)

            # --- 触摸（上升沿 + 抬起保护） ---
            tx, ty, pressed = disp.get_touch()
            self.touch = (tx, ty, pressed)
            # 本机触摸的 pressed 标志恒为 0（驱动只报坐标），
            # 所以用“坐标跳到新位置”当按下沿。
            edge = False
            if pressed and not prev_pressed:
                edge = True
            elif (tx, ty) != self.last_xy:
                edge = (tx, ty) != IDLE_TOUCH
            if edge and time.ticks_diff(t, self.last_tap) >= TAP_GUARD:
                self.last_tap = t
                self.on_tap(tx, ty)
            self.last_xy = (tx, ty)
            prev_pressed = pressed

            # --- 状态机 ---
            if self.state == "play":
                self.game.step(dt, self.tilt.gx, self.tilt.gy)

                # 事件 -> 音效
                for (kind, val) in self.game.events:
                    if kind == "star":
                        self.sound.play("star")
                    elif kind == "hole":
                        self.sound.play("hole")
                    elif kind in ("spike", "hazard"):
                        self.sound.play("spike")
                    elif kind == "win":
                        self.sound.play("win")
                    elif kind == "unstick":
                        print("[unstick] L%d ball(%.0f,%.0f)" % (
                            self.idx + 1, self.game.x, self.game.y))
                if (self.game.impact > BUMP_SPEED
                        and time.ticks_diff(t, self.last_bump) > BUMP_COOLDOWN):
                    self.last_bump = t
                    self.sound.play("bump")

                for i, got in enumerate(self.game.collected):
                    if got and not self.prev_collected[i]:
                        self.r.take_star(i)
                self.prev_collected = list(self.game.collected)

                self.r.update_ball(self.game.x, self.game.y)
                self.r.update_movers(self.game.mover_rects)
                self.r.set_tilt(self.tilt.tilt_x, self.tilt.tilt_y)
                total_stars = len(self.game.level.stars)
                got_stars = total_stars - self.game.stars_left
                # 站在终点区但星星没收集齐 -> 明确告诉玩家原因
                gx0, gy0, gw0, gh0 = self.game.level.goal
                in_goal = (gx0 - 10 <= self.game.x <= gx0 + gw0 + 10 and
                           gy0 - 10 <= self.game.y <= gy0 + gh0 + 10)
                if in_goal and self.game.stars_left > 0:
                    if self.r.msg_id is None:
                        self.r.show_message("还差%d颗星" % self.game.stars_left)
                        self.msg_at = t
                elif self.r.msg_id is not None and time.ticks_diff(t, self.msg_at) >= 900:
                    self.r.hide_message()

                self.r.set_hud("L%d/%d *%d/%d %d  HI%d" % (
                    self.idx + 1, len(levels.LEVELS), got_stars, total_stars,
                    self.total_score + self.game.level_score(), self.best))

                if self.game.state == "dead":
                    self.state = "dead"
                    self.msg_at = t
                    print("L%d dead at (%.0f,%.0f)" % (self.idx + 1, self.game.x, self.game.y))
                elif self.game.state == "win":
                    self.state = "clear"
                    self.score = self.game.level_score()
                    self.total_score += self.score
                    self.msg_at = t
                    print("L%d clear score=%d total=%d" % (
                        self.idx + 1, self.score, self.total_score))

            elif self.state == "dead":
                if self.r.msg_id is None and time.ticks_diff(t, self.msg_at) >= 300:
                    self.r.show_message("掉下去了 马上重来")
                # 不用点屏幕：停一会儿自动重开本关（同 sudoku 的节奏）
                if time.ticks_diff(t, self.msg_at) >= DEAD_HOLD:
                    self.restart_level()

            elif self.state == "clear":
                if self.r.msg_id is None and time.ticks_diff(t, self.msg_at) >= 300:
                    if self.idx + 1 < len(levels.LEVELS):
                        self.r.show_message("过关 %d分 下一关" % self.score)
                    else:
                        self.state = "finish"
                        self.msg_at = t
                        if record.save(self.total_score):
                            self.best = self.total_score
                        self.r.show_message("全部通关 %d分" % self.total_score)
                elif time.ticks_diff(t, self.msg_at) >= CLEAR_HOLD:
                    if self.idx + 1 < len(levels.LEVELS):
                        self.load_level(self.idx + 1)
                    else:
                        self.state = "finish"
                        self.msg_at = t
                        if record.save(self.total_score):
                            self.best = self.total_score
                        self.r.show_message("全部通关 %d分" % self.total_score)

            elif self.state == "finish":
                if time.ticks_diff(t, self.msg_at) >= FINISH_HOLD:
                    self.total_score = 0
                    self.load_level(0)

            # --- 心跳日志（排障用） ---
            self.tick += 1
            if self.tick >= 100:
                dt_ms = time.ticks_diff(t, self.tick_at)
                self.tick_at = t
                self.tick = 0
                raw = self.tilt._raw()
                print("L%d %s fps=%d raw(%s) tilt(%.2f,%.2f) g(%.0f,%.0f) ball(%.0f,%.0f) touch(%d,%d,%d) obj=%d" % (
                    self.idx + 1, self.state,
                    int(100000.0 / dt_ms) if dt_ms > 0 else 0,
                    ("%.2f,%.2f,%.2f" % raw) if raw else "-",
                    self.tilt.tilt_x, self.tilt.tilt_y,
                    self.tilt.gx, self.tilt.gy, self.game.x, self.game.y,
                    self.touch[0], self.touch[1], self.touch[2],
                    disp.get_obj_count()))

            time.sleep(FRAME_SLEEP)


def main():
    try:
        App().run()
    except KeyboardInterrupt:
        pass
    except Exception as e:
        import sys
        print("gravityball error:", e)
        sys.print_exception(e)
        time.sleep_ms(500)


if __name__ == "__main__":
    main()
