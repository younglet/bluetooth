"""PC 端预览：把关卡画成 PNG，并可用自动驾驶跑一遍物理。

    python tools/preview.py            # 画所有关卡到 tools/out/
    python tools/preview.py --auto     # 顺便跑自动驾驶，检查关卡是否可通
"""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "src"))

from PIL import Image, ImageDraw  # noqa: E402

from gravityball_app import levels, scene  # noqa: E402
from gravityball_app import theme  # noqa: E402

BG = (0x07, 0x17, 0x27)
HUD = (0x0B, 0x22, 0x33)
WALL = (0x14, 0x37, 0x4F)
WALL_E = (0x3E, 0x9F, 0xB5)
HOLE = (0x03, 0x08, 0x0F)
HOLE_E = (0x1D, 0x4A, 0x63)
STAR = (0xFF, 0xC8, 0x57)
STAR_E = (0xFF, 0xB4, 0x54)
GOAL = (0x10, 0x38, 0x2C)
GOAL_E = (0x4B, 0xE3, 0xA0)
BALL = (0x7B, 0xF9, 0xF6)
HUD_E = (0x1D, 0x4A, 0x63)
HAZARD = (0xD3, 0x2F, 0x2F)
HAZARD_E = (0xFF, 0x52, 0x52)
SPIKE = (0x8E, 0x11, 0x11)
SPIKE_E = (0xFF, 0x8A, 0x80)
SWEEP = (0x5A, 0x2A, 0x2A)
PLATFORM = (0x1E, 0x5A, 0x99)
PLATFORM_E = (0x4F, 0xC3, 0xF7)
BOOST = (0x5A, 0x44, 0x10)
BOOST_E = (0xFF, 0xC8, 0x57)
ICE = (0x1B, 0x3E, 0x52)
ICE_E = (0x7B, 0xF9, 0xF6)


def draw_level(level, path, ball=None):
    img = Image.new("RGB", (scene.WIDTH, scene.HEIGHT), BG)
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, scene.WIDTH, scene.TOP_BAR], fill=HUD, outline=HUD_E)
    for (x, y, w, h) in getattr(level, "ice", []):
        d.rectangle([x, y, x + w, y + h], fill=ICE, outline=ICE_E)
    for (x, y, w, h, f) in getattr(level, "boost", []):
        d.rectangle([x, y, x + w, y + h], fill=BOOST, outline=BOOST_E)
        cx, cy = x + w // 2, y + h // 2
        d.line([cx - 12, cy, cx + 12, cy], fill=BOOST_E)
        d.line([cx + 6, cy - 4, cx + 12, cy], fill=BOOST_E)
        d.line([cx + 6, cy + 4, cx + 12, cy], fill=BOOST_E)
    for (x, y, r) in level.holes:
        d.ellipse([x - r, y - r, x + r, y + r], fill=HOLE, outline=HOLE_E, width=2)
    for (x, y, w, h) in level.walls:
        d.rectangle([x, y, x + w, y + h], fill=WALL, outline=WALL_E)
    gx, gy, gw, gh = level.goal
    d.rectangle([gx, gy, gx + gw, gy + gh], fill=GOAL, outline=GOAL_E, width=2)
    for (x, y) in level.stars:
        d.ellipse([x - 5, y - 5, x + 5, y + 5], fill=STAR, outline=STAR_E)
    # 地刺
    for (sx, sy, sr) in getattr(level, "spikes", []):
        d.ellipse([sx - sr, sy - sr, sx + sr, sy + sr], fill=SPIKE, outline=SPIKE_E, width=2)
        d.line([sx - sr, sy - sr, sx + sr, sy + sr], fill=SPIKE_E)
        d.line([sx - sr, sy + sr, sx + sr, sy - sr], fill=SPIKE_E)
    # 红色移动机关（画出轨迹 + 当前位置）
    for m in getattr(level, "movers", []):
        fill, edge = (PLATFORM, PLATFORM_E) if m.kind == "platform" else (HAZARD, HAZARD_E)
        d.line([m.x0, m.y0, m.x1, m.y1], fill=SWEEP, width=2)
        rx, ry, rw, rh = m.rect_at(0)
        d.rectangle([rx, ry, rx + rw, ry + rh], fill=fill, outline=edge, width=2)
    bx, by = ball if ball else level.start
    d.ellipse([bx - scene.R_BALL, by - scene.R_BALL, bx + scene.R_BALL, by + scene.R_BALL],
              fill=BALL, outline=(255, 255, 255))
    img.save(path)
    return path


def autopilot(level, steps=12000, dt=1.0 / 60.0, verbose=False):
    """带 BFS 路径规划的自动驾驶，检验关卡是否真的能通。"""
    game = scene.Game(level)
    gx, gy, gw, gh = level.goal
    targets = list(level.stars) + [(gx + gw / 2.0, gy + gh / 2.0)]
    path = None
    path_i = 0
    stuck = 0
    last_pos = (game.x, game.y)
    for i in range(steps):
        if game.state != "play":
            break
        # 目标：最近的一个未收集的星星，否则终点
        tgt = None
        for j, (tx, ty) in enumerate(targets):
            if j < len(level.stars) and game.collected[j]:
                continue
            tgt = (tx, ty)
            break
        if tgt is None:
            break
        # 路径（每 0.5s 重算一次）
        if path is None or i % 30 == 0:
            path = bfs_path(level, (game.x, game.y), tgt)
            path_i = 0
        if not path:
            break
        # 沿着路径往前看 12 格
        idx = min(path_i + 4, len(path) - 1)
        wp = path[idx]
        path_i = min(path_i + 1, len(path) - 1)
        dx = wp[0] - game.x
        dy = wp[1] - game.y
        dist = max(1.0, (dx * dx + dy * dy) ** 0.5)
        ux, uy = dx / dist, dy / dist
        want = 130.0
        gxs = 5.0 * (ux * want - game.vx)
        gys = 5.0 * (uy * want - game.vy)
        m = (gxs * gxs + gys * gys) ** 0.5
        if m > scene.GRAV_GAIN * 0.55:
            k = scene.GRAV_GAIN * 0.55 / m
            gxs *= k
            gys *= k
        game.step(dt, gxs, gys)
        # 卡住检测
        if abs(game.x - last_pos[0]) + abs(game.y - last_pos[1]) < 0.35:
            stuck += 1
            if stuck > 25:
                # 侧向抖一下
                game.vx += 60 * (1 if (i // 30) % 2 else -1)
                stuck = 0
                path = None
        else:
            stuck = 0
        last_pos = (game.x, game.y)
    if verbose:
        print("   %-10s state=%-4s stars=%d/%d time=%.1fs ball=(%d,%d)" % (
            level.name, game.state, len(level.stars) - game.stars_left,
            len(level.stars), game.time, game.x, game.y))
    return game


def _blocked(level, x, y):
    """小球中心放在 (x,y) 会不会撞墙 / 出界 / 碰到地刺。"""
    r = scene.R_BALL
    if x < r or x > scene.WIDTH - r or y < scene.PLAY_TOP + r or y > scene.HEIGHT - r:
        return True
    for (rx, ry, rw, rh) in level.walls:
        cx = min(max(x, rx), rx + rw)
        cy = min(max(y, ry), ry + rh)
        if (x - cx) ** 2 + (y - cy) ** 2 < r * r:
            return True
    for (sx, sy, sr) in getattr(level, "spikes", []):
        if (x - sx) ** 2 + (y - sy) ** 2 < (sr + 4) ** 2:
            return True
    return False


STEP = 2


def _free(level, x, y):
    return not _blocked(level, x, y)


def _nearest_free(level, x, y):
    """把任意点吸附到最近的合法格点（全局对齐到 STEP 网格）。"""
    bx = int(round(x / float(STEP))) * STEP
    by = int(round(y / float(STEP))) * STEP
    best = None
    best_d = 1e9
    for i in range(-2, 3):
        for j in range(-2, 3):
            nx, ny = bx + i * STEP, by + j * STEP
            if not _free(level, nx, ny):
                continue
            dd = (nx - x) ** 2 + (ny - y) ** 2
            if dd < best_d:
                best_d = dd
                best = (nx, ny)
    return best


def bfs_path(level, src, dst):
    """网格 BFS，返回 [(x,y), ...] 路径（含终点）。"""
    s = _nearest_free(level, *src)
    d = _nearest_free(level, *dst)
    if s is None or d is None:
        return None
    prev = {s: None}
    q = [s]
    head = 0
    while head < len(q):
        cur = q[head]
        head += 1
        if cur == d:
            break
        for dx, dy in ((STEP, 0), (-STEP, 0), (0, STEP), (0, -STEP)):
            nxt = (cur[0] + dx, cur[1] + dy)
            if nxt in prev:
                continue
            if not _free(level, nxt[0], nxt[1]):
                continue
            prev[nxt] = cur
            q.append(nxt)
    if d not in prev:
        return None
    path = []
    cur = d
    while cur is not None:
        path.append(cur)
        cur = prev[cur]
    path.reverse()
    return path


def connectivity(level, step=STEP):
    """洪水填充：起点能不能走到所有星星和终点（忽略洞）。"""
    sx, sy = level.start
    seen = set()
    stack = [(sx, sy)]
    seen.add((sx, sy))
    while stack:
        x, y = stack.pop()
        for dx, dy in ((step, 0), (-step, 0), (0, step), (0, -step)):
            nx, ny = x + dx, y + dy
            if (nx, ny) in seen:
                continue
            if _blocked(level, nx, ny):
                continue
            seen.add((nx, ny))
            stack.append((nx, ny))

    def near(px, py):
        for (tx, ty) in seen:
            if abs(tx - px) <= step and abs(ty - py) <= step:
                return True
        return False

    missing = []
    for (sx2, sy2) in level.stars:
        if not near(sx2, sy2):
            missing.append("star(%d,%d)" % (sx2, sy2))
    gx, gy, gw, gh = level.goal
    if not near(gx + gw / 2.0, gy + gh / 2.0):
        missing.append("goal")
    return missing


def main():
    out = os.path.join(HERE, "out")
    if not os.path.isdir(out):
        os.makedirs(out)
    auto = "--auto" in sys.argv
    for lv in levels.LEVELS:
        p = os.path.join(out, "L%d.png" % (levels.LEVELS.index(lv) + 1))
        draw_level(lv, p)
        print("wrote", p)
        miss = connectivity(lv)
        print("   %-10s 联通: %s" % (lv.name, "OK" if not miss else ("缺 " + " ".join(miss))))
        if auto:
            g = autopilot(lv, verbose=True)
            if g.state == "win":
                draw_level(lv, os.path.join(out, "L%d_win.png" % (levels.LEVELS.index(lv) + 1)), ball=(g.x, g.y))


if __name__ == "__main__":
    main()
