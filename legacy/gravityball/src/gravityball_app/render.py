"""设备端渲染（纯矢量 LVGL，不读 SD，不加载图片）。

约束（见 em-device-dev skill）：
* 矢量对象 draggable 默认 True -> 一律传 False
* `set_pos` 对矢量对象（circle/rect/label）**有效**（实测），
  所以会动的小球/指示点用 set_pos 改坐标，不重建对象 -> 又快又稳；
  只有 `show_image` 出来的图片层才必须 remove + 重建。
* `get_pos` 返回的是对象包围盒左上角（圆 = 圆心 - 半径）。
* 中文标签同一时刻只留一个
"""

import em_display as disp

from . import scene
from .theme import (BG, HUD_BG, HUD_EDGE, WALL, WALL_EDGE, HOLE, HOLE_EDGE,
                    STAR, STAR_EDGE, GOAL, GOAL_EDGE, BALL, BALL_EDGE, INK,
                    MUTED, BUBBLE, HAZARD, HAZARD_EDGE, SPIKE, SPIKE_EDGE,
                    PLATFORM, PLATFORM_EDGE, BOOST, BOOST_EDGE, ICE, ICE_EDGE)


class Renderer(object):
    def __init__(self):
        self.star_ids = []
        self.ball_id = None
        self.ball_xy = None
        self.dot_id = None
        self.dot_xy = None
        self.hud_id = None
        self.hud_text = None
        self.msg_id = None
        self.mover_ids = []
        self.level = None

    # ---------- 生命周期 ----------
    def clear(self):
        disp.clear_canvas()
        self.star_ids = []
        self.ball_id = None
        self.ball_xy = None
        self.dot_id = None
        self.dot_xy = None
        self.hud_id = None
        self.hud_text = None
        self.msg_id = None
        self.mover_ids = []

    def build_level(self, level):
        self.clear()
        self.level = level
        disp.set_bg_color(BG)

        # 顶部 HUD 条
        disp.draw_rect(0, 0, scene.WIDTH, scene.TOP_BAR, HUD_BG, HUD_EDGE, 1, False)

        # 加速带 / 冰面（地面色块，最先画，洞会盖在它上面）
        for (x, y, w, h) in level.ice:
            disp.draw_rect(x, y, w, h, ICE, ICE_EDGE, 1, False)
        for (x, y, w, h, f) in level.boost:
            disp.draw_rect(x, y, w, h, BOOST, BOOST_EDGE, 1, False)
            # 画两个小箭头表示方向
            ax = x + w // 2
            ay = y + h // 2
            disp.draw_line(ax - 12, ay, ax + 12, ay, BOOST_EDGE, 1, False)
            disp.draw_line(ax + 6, ay - 4, ax + 12, ay, BOOST_EDGE, 1, False)
            disp.draw_line(ax + 6, ay + 4, ax + 12, ay, BOOST_EDGE, 1, False)

        # 洞（先画，视觉在最底层）
        for (x, y, r) in level.holes:
            disp.draw_circle(x, y, r, HOLE, HOLE_EDGE, 2, False)

        # 墙
        for (x, y, w, h) in level.walls:
            disp.draw_rect(x, y, w, h, WALL, WALL_EDGE, 1, False)

        # 终点
        gx, gy, gw, gh = level.goal
        disp.draw_rect(gx, gy, gw, gh, GOAL, GOAL_EDGE, 2, False)

        # 地刺（圆 + 交叉线，看起来像刺）
        for (sx, sy, sr) in level.spikes:
            disp.draw_circle(sx, sy, sr, SPIKE, SPIKE_EDGE, 2, False)
            disp.draw_line(sx - sr, sy - sr, sx + sr, sy + sr, SPIKE_EDGE, 1, False)
            disp.draw_line(sx - sr, sy + sr, sx + sr, sy - sr, SPIKE_EDGE, 1, False)

        # 红色移动机关（每帧只改坐标）
        self.mover_ids = []
        for m in level.movers:
            rx, ry, rw, rh = m.rect_at(0)
            if m.kind == "platform":
                fill, edge = PLATFORM, PLATFORM_EDGE
            else:
                fill, edge = HAZARD, HAZARD_EDGE
            self.mover_ids.append(
                disp.draw_rect(int(rx), int(ry), int(rw), int(rh),
                               fill, edge, 2, False))

        # 星星
        self.star_ids = []
        for (x, y) in level.stars:
            self.star_ids.append(disp.draw_circle(x, y, 5, STAR, STAR_EDGE, 1, False))

        # HUD 文字 + 倾斜指示器
        self.hud_id = disp.draw_label(4, 5, "", INK, 14, False)
        bx, by, br = scene.WIDTH - 20, 14, 10
        disp.draw_circle(bx, by, br, HUD_BG, HUD_EDGE, 1, False)
        self.dot_id = disp.draw_circle(bx, by, 3, BUBBLE, BUBBLE, 0, False)

        # 小球（一次创建，之后只改坐标）
        self.ball_id = disp.draw_circle(int(level.start[0]), int(level.start[1]),
                                        scene.R_BALL, BALL, BALL_EDGE, 1, False)

    # ---------- 动态更新 ----------
    def update_ball(self, x, y):
        """移动小球：优先 set_pos，失败才重建；位置没变就不动（避免无谓刷屏）。"""
        r = scene.R_BALL
        ix, iy = int(x), int(y)
        if self.ball_id is None:
            self.ball_id = disp.draw_circle(ix, iy, r, BALL, BALL_EDGE, 1, False)
            self.ball_xy = (ix, iy)
            return
        if self.ball_xy == (ix, iy):
            return
        try:
            disp.set_pos(self.ball_id, ix - r, iy - r)
            self.ball_xy = (ix, iy)
        except Exception:
            disp.remove(self.ball_id)
            self.ball_id = disp.draw_circle(ix, iy, r, BALL, BALL_EDGE, 1, False)
            self.ball_xy = (ix, iy)

    def remove_ball(self):
        if self.ball_id is not None:
            disp.remove(self.ball_id)
            self.ball_id = None

    def take_star(self, index):
        if 0 <= index < len(self.star_ids):
            oid = self.star_ids[index]
            if oid is not None:
                disp.remove(oid)
            self.star_ids[index] = None

    def set_tilt(self, tx, ty):
        """HUD 右上角的小气泡，显示当前倾斜方向。"""
        bx, by, br = scene.WIDTH - 20, 14, 10
        dx = int(max(-1.0, min(1.0, tx)) * (br - 4))
        dy = int(max(-1.0, min(1.0, ty)) * (br - 4))
        if self.dot_id is None:
            self.dot_id = disp.draw_circle(bx + dx, by + dy, 3, BUBBLE, BUBBLE, 0, False)
            self.dot_xy = (bx + dx, by + dy)
            return
        if self.dot_xy == (bx + dx, by + dy):
            return
        try:
            disp.set_pos(self.dot_id, bx + dx - 3, by + dy - 3)
            self.dot_xy = (bx + dx, by + dy)
        except Exception:
            disp.remove(self.dot_id)
            self.dot_id = disp.draw_circle(bx + dx, by + dy, 3, BUBBLE, BUBBLE, 0, False)
            self.dot_xy = (bx + dx, by + dy)

    def set_hud(self, text):
        """HUD 文字：内容没变就不动（label 重绘不便宜）。"""
        if self.hud_id is None or text == self.hud_text:
            return
        disp.set_label_text(self.hud_id, text)
        self.hud_text = text

    def update_movers(self, rects):
        """移动机关的位置（set_pos 改坐标，不重建对象）。"""
        for i, (rx, ry, rw, rh) in enumerate(rects):
            if i >= len(self.mover_ids):
                break
            oid = self.mover_ids[i]
            if oid is None:
                continue
            try:
                disp.set_pos(oid, int(rx), int(ry))
            except Exception:
                pass

    def show_message(self, text):
        """中文提示（同一时刻只保留一个）。"""
        if self.msg_id is not None:
            disp.remove(self.msg_id)
            self.msg_id = None
        if text is None:
            return
        # 居中一点，按字数估算宽度
        w = len(text) * 14
        x = max(2, (scene.WIDTH - w) // 2)
        self.msg_id = disp.label_cn(x, 150, text, INK, False)

    def hide_message(self):
        if self.msg_id is not None:
            disp.remove(self.msg_id)
            self.msg_id = None
