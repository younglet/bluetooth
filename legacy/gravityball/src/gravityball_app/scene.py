"""重力小球：纯逻辑（物理 + 碰撞 + 关卡状态）。

不 import 任何固件模块，PC 上可跑单测 / 预览。
坐标：屏幕像素，左上原点，x 向右，y 向下。
"""

import math

# ---- 屏幕/场地 ----
WIDTH = 240
HEIGHT = 320
TOP_BAR = 28            # 顶部 HUD 条高度
PLAY_TOP = TOP_BAR      # 可玩区域上边界
R_BALL = 8              # 小球半径

# ---- 手感参数 ----
GRAV_GAIN = 1100.0      # 90° 倾角时的加速度 px/s^2
DAMPING = 1.6           # 线性阻尼 (1/s)，模拟滚动摩擦
RESTITUTION = 0.30      # 撞墙弹性
WALL_FRICTION = 0.92    # 撞墙后切向速度保留
MAX_SPEED = 520.0       # 限速 px/s
SUBSTEP = 1.0 / 120.0   # 物理子步，防止高速穿墙
ICE_DAMP = 0.06         # 冰面上的阻尼系数（几乎不减速）


class Mover(object):
    """红色移动机关：在两点之间来回扫动的矩形，碰到即死。

    (x0, y0) -> (x1, y1) 是矩形**中心**的两端，w/h 是矩形尺寸。
    速度 speed：**单程**（从一端到另一端）所需的秒数，越小越快。
    phase：初始相位（0~1，同一单位），用来让多个机关错开。
    """

    def __init__(self, x0, y0, x1, y1, w=26, h=14, speed=3.0, phase=0.0,
                 kind="hazard"):
        self.kind = kind        # "hazard" 红机关（即死） / "platform" 蓝平台（可站）
        self.x0 = x0
        self.y0 = y0
        self.x1 = x1
        self.y1 = y1
        self.w = w
        self.h = h
        self.speed = speed
        self.phase = phase

    def _u(self, t):
        p = (t / self.speed + self.phase) % 2.0
        return p if p <= 1.0 else 2.0 - p

    def rect_at(self, t):
        """t 秒时矩形 (x, y, w, h)（左上角坐标）。"""
        u = self._u(t)
        cx = self.x0 + (self.x1 - self.x0) * u
        cy = self.y0 + (self.y1 - self.y0) * u
        return (cx - self.w / 2.0, cy - self.h / 2.0, self.w, self.h)

    def vel_at(self, t):
        """t 秒时的速度 (vx, vy) px/s（三角波，到头会折返）。"""
        p = (t / self.speed + self.phase) % 2.0
        sign = 1.0 if p <= 1.0 else -1.0
        k = sign / self.speed
        return ((self.x1 - self.x0) * k, (self.y1 - self.y0) * k)


class Level(object):
    """一关的静态数据。"""

    def __init__(self, name, walls, holes, stars, start, goal, par=30.0,
                 movers=(), spikes=(), boost=(), ice=()):
        self.name = name
        self.walls = list(walls)     # (x, y, w, h) 矩形墙
        self.holes = list(holes)     # (x, y, r) 洞
        self.stars = list(stars)     # (x, y) 星星
        self.start = start           # (x, y) 出发点
        self.goal = goal             # (x, y, w, h) 终点区
        self.par = par               # 目标用时（秒）
        self.movers = list(movers)   # [Mover, ...] 红机关 / 蓝平台
        self.spikes = list(spikes)   # (x, y, r) 地刺
        self.boost = list(boost)     # (x, y, w, h, factor) 加速带 factor>1 加速
        self.ice = list(ice)         # (x, y, w, h) 冰面（几乎不减速）


class Game(object):
    """一关的运行时状态。"""

    def __init__(self, level):
        self.level = level
        self.reset()

    def reset(self):
        self.x, self.y = self.level.start
        self.vx = 0.0
        self.vy = 0.0
        self.collected = [False] * len(self.level.stars)
        self.stars_left = len(self.level.stars)
        self.state = "play"       # play / dead / win
        self.time = 0.0
        self.dead_timer = 0.0
        self.win_timer = 0.0
        self.events = []          # 本帧发生的事: ("star", i) / ("hole", 0) / ("win", 0) / ("spike", 0)
        self.impact = 0.0         # 本帧最大撞墙速度 (px/s)
        self.mover_rects = []     # 本帧各机关的位置 [(x, y, w, h), ...]
        self.mover_vels = []      # 本帧各机关的速度 [(vx, vy), ...]
        self.riding = -1          # 正在踩的平台索引（-1 = 没踩）
        self.stuck_time = 0.0     # 有倾斜但几乎不动的时间 (s)
        self._last_px = self.x
        self._last_py = self.y
        self.zone = "normal"      # 本帧地面类型: normal / ice / boost

    # ---------- 主推进 ----------
    def step(self, dt, gx, gy):
        """推进一步。gx/gy = 屏幕平面内重力加速度 (px/s^2)。"""
        if self.state != "play":
            if self.state == "dead":
                self.dead_timer += dt
            elif self.state == "win":
                self.win_timer += dt
            return

        self.time += dt
        self.events = []
        self.impact = 0.0
        self.mover_rects = [m.rect_at(self.time) for m in self.level.movers]
        self.mover_vels = [m.vel_at(self.time) for m in self.level.movers]
        remaining = dt
        while remaining > 1e-6:
            h = SUBSTEP if remaining > SUBSTEP else remaining
            remaining -= h
            self._integrate(h, gx, gy)
            if self.state != "play":
                break

        self._watchdog(dt, gx, gy)

    def _watchdog(self, dt, gx, gy):
        """卡住检测：有明显倾斜却几乎不动，就轻轻抖一下，防止卡死在墙缝里。

        玩家正常滚动时位移远大于这个门限，不会误触发。
        """
        moved = abs(self.x - self._last_px) + abs(self.y - self._last_py)
        self._last_px = self.x
        self._last_py = self.y
        tilt = math.sqrt(gx * gx + gy * gy)
        if tilt > 180.0 and moved < 0.6:
            self.stuck_time += dt
            if self.stuck_time > 2.5:
                self.stuck_time = 0.0
                # 沿倾斜方向轻微顶一下 + 垂直方向抖一下
                k = 70.0 / max(1.0, tilt)
                self.vx += gx * k + 30.0
                self.vy += gy * k - 30.0
                self.events.append(("unstick", 0))
        else:
            self.stuck_time = 0.0

    def _zone_at(self, x, y):
        """当前所在区域：boost 优先，其次 ice，否则 normal。返回 (kind, factor)。"""
        if self.riding >= 0:      # 站在平台上，地面区域不生效
            return "normal", 1.0
        for (bx, by, bw, bh, f) in self.level.boost:
            if bx <= x <= bx + bw and by <= y <= by + bh:
                return "boost", f
        for (ix, iy, iw, ih) in self.level.ice:
            if ix <= x <= ix + iw and iy <= y <= iy + ih:
                return "ice", 1.0
        return "normal", 1.0

    def _integrate(self, h, gx, gy):
        kind, factor = self._zone_at(self.x, self.y)
        self.zone = kind
        damp = DAMPING * (ICE_DAMP if kind == "ice" else 1.0)

        ax = gx - damp * self.vx
        ay = gy - damp * self.vy
        if kind == "boost":
            # 加速带：沿重力方向额外猛推一把
            ax += gx * (factor - 1.0)
            ay += gy * (factor - 1.0)
        self.vx += ax * h
        self.vy += ay * h

        sp = math.sqrt(self.vx * self.vx + self.vy * self.vy)
        if sp > MAX_SPEED:
            k = MAX_SPEED / sp
            self.vx *= k
            self.vy *= k

        self.x += self.vx * h
        self.y += self.vy * h

        self._collide_walls()
        self._collide_platforms()
        self._check_stars()
        self._check_holes()
        self._check_spikes()
        self._check_movers()
        self._check_goal()

    # ---------- 碰撞 ----------
    def _collide_rect(self, rx, ry, rw, rh):
        r = R_BALL
        cx = min(max(self.x, rx), rx + rw)
        cy = min(max(self.y, ry), ry + rh)
        dx = self.x - cx
        dy = self.y - cy
        d2 = dx * dx + dy * dy
        if d2 > r * r:
            return False

        if d2 > 1e-9:
            d = math.sqrt(d2)
            nx, ny = dx / d, dy / d
            pen = r - d
        else:
            # 圆心落在矩形内部：推到最近的一条边
            dl = self.x - rx
            dr = rx + rw - self.x
            dt = self.y - ry
            db = ry + rh - self.y
            m = min(dl, dr, dt, db)
            if m == dl:
                nx, ny, pen = -1.0, 0.0, r + dl
            elif m == dr:
                nx, ny, pen = 1.0, 0.0, r + dr
            elif m == dt:
                nx, ny, pen = 0.0, -1.0, r + dt
            else:
                nx, ny, pen = 0.0, 1.0, r + db

        self.x += nx * pen
        self.y += ny * pen

        # 分解速度：法向反弹，切向摩擦
        vn = self.vx * nx + self.vy * ny
        tx, ty = -ny, nx
        vt = self.vx * tx + self.vy * ty
        if vn < 0:
            if -vn > self.impact:
                self.impact = -vn
            vn = -vn * RESTITUTION
        vt *= WALL_FRICTION
        self.vx = nx * vn + tx * vt
        self.vy = ny * vn + ty * vt
        return True

    def _collide_walls(self):
        for (rx, ry, rw, rh) in self.level.walls:
            self._collide_rect(rx, ry, rw, rh)

        # 屏幕边界（顶部在 HUD 之下）
        r = R_BALL
        if self.x < r:
            self.x = r
            self.vx = -self.vx * RESTITUTION
        elif self.x > WIDTH - r:
            self.x = WIDTH - r
            self.vx = -self.vx * RESTITUTION
        if self.y < PLAY_TOP + r:
            self.y = PLAY_TOP + r
            self.vy = -self.vy * RESTITUTION
        elif self.y > HEIGHT - r:
            self.y = HEIGHT - r
            self.vy = -self.vy * RESTITUTION

    # ---------- 事件 ----------
    def _check_stars(self):
        for i, (sx, sy) in enumerate(self.level.stars):
            if self.collected[i]:
                continue
            dx = self.x - sx
            dy = self.y - sy
            if dx * dx + dy * dy < 12 * 12:
                self.collected[i] = True
                self.stars_left -= 1
                self.events.append(("star", i))

    def _check_holes(self):
        if self.riding >= 0:      # 站在平台上，跨过了脚下的洞
            return
        for (hx, hy, hr) in self.level.holes:
            dx = self.x - hx
            dy = self.y - hy
            if dx * dx + dy * dy < (hr - 2) * (hr - 2):
                self.state = "dead"
                self.dead_timer = 0.0
                self.events.append(("hole", 0))
                return

    def _collide_platforms(self):
        """蓝色移动平台：当作会动的实体矩形，碰上了就“站上去”并被它带走。"""
        self.riding = -1
        for i, m in enumerate(self.level.movers):
            if m.kind != "platform":
                continue
            if i >= len(self.mover_rects):
                continue
            rx, ry, rw, rh = self.mover_rects[i]
            # 记录碰撞前的位置，用来判断球是否从上方落下
            before_y = self.y
            if self._collide_rect(rx, ry, rw, rh):
                if self.y < ry + rh / 2.0:
                    self.riding = i
                    vx, vy = self.mover_vels[i]
                    # 站在平台上：跟随平台移动（切向速度=平台速度，法向加压）
                    self.x += vx * SUBSTEP
                    if vy < 0:
                        self.vy += vy * 0.5

    def _overlaps_rect(self, rx, ry, rw, rh):
        """小圆 (球) 是否和矩形相交（只判相交，不做碰撞响应）。"""
        r = R_BALL
        cx = min(max(self.x, rx), rx + rw)
        cy = min(max(self.y, ry), ry + rh)
        dx = self.x - cx
        dy = self.y - cy
        return dx * dx + dy * dy <= r * r

    def _check_spikes(self):
        if self.riding >= 0:      # 站在平台上，脚下的刺碰不到
            return
        for (sx, sy, sr) in self.level.spikes:
            dx = self.x - sx
            dy = self.y - sy
            rr = sr + 4
            if dx * dx + dy * dy < rr * rr:
                self.state = "dead"
                self.dead_timer = 0.0
                self.events.append(("spike", 0))
                return

    def _check_movers(self):
        for i, (rx, ry, rw, rh) in enumerate(self.mover_rects):
            if i < len(self.level.movers) and self.level.movers[i].kind != "hazard":
                continue
            if self._overlaps_rect(rx, ry, rw, rh):
                self.state = "dead"
                self.dead_timer = 0.0
                self.events.append(("hazard", 0))
                return

    def _check_goal(self):
        if self.stars_left > 0:
            return
        gx, gy, gw, gh = self.level.goal
        if gx <= self.x <= gx + gw and gy <= self.y <= gy + gh:
            self.state = "win"
            self.win_timer = 0.0
            self.events.append(("win", 0))

    # ---------- 分数 ----------
    def level_score(self):
        time_bonus = max(0, int((self.level.par - self.time) * 10))
        return self.stars_left * 0 + len(self.level.stars) * 100 + time_bonus
