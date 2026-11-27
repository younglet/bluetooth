"""PC 端逻辑测试：python -m pytest gravityball/tests -q 或直接 python tests/test_scene.py"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))

from gravityball_app import levels, scene  # noqa: E402


def test_ball_starts_at_start():
    g = scene.Game(levels.L1)
    assert (g.x, g.y) == levels.L1.start
    assert g.stars_left == len(levels.L1.stars)


def test_no_gravity_ball_stays_put():
    g = scene.Game(levels.L1)
    for _ in range(120):
        g.step(1.0 / 60.0, 0.0, 0.0)
    assert abs(g.x - levels.L1.start[0]) < 1.0
    assert abs(g.y - levels.L1.start[1]) < 1.0


def test_gravity_pulls_ball():
    g = scene.Game(levels.L1)
    for _ in range(60):
        g.step(1.0 / 60.0, 400.0, 0.0)
    assert g.x > levels.L1.start[0] + 10, g.x


def test_ball_stays_inside_screen():
    for lv in levels.LEVELS:
        g = scene.Game(lv)
        for i in range(600):
            g.step(1.0 / 60.0, 600.0 * ((i // 60) % 2 * 2 - 1), 600.0 * ((i // 40) % 2 * 2 - 1))
            assert 0 <= g.x <= scene.WIDTH, (lv.name, g.x)
            assert 0 <= g.y <= scene.HEIGHT, (lv.name, g.y)


def test_star_is_collected():
    lv = levels.L3
    g = scene.Game(lv)
    sx, sy = lv.stars[0]
    g.x, g.y = sx, sy
    g.step(1.0 / 60.0, 0.0, 0.0)
    assert g.stars_left == len(lv.stars) - 1
    assert ("star", 0) in g.events


def test_hole_kills():
    lv = levels.L3
    g = scene.Game(lv)
    hx, hy, hr = lv.holes[0]
    g.x, g.y = hx, hy
    g.step(1.0 / 60.0, 0.0, 0.0)
    assert g.state == "dead"
    assert ("hole", 0) in g.events


def test_goal_wins_after_stars():
    lv = levels.L3
    g = scene.Game(lv)
    g.collected = [True] * len(lv.stars)
    g.stars_left = 0
    gx, gy, gw, gh = lv.goal
    g.x, g.y = gx + gw / 2, gy + gh / 2
    g.step(1.0 / 60.0, 0.0, 0.0)
    assert g.state == "win"
    assert ("win", 0) in g.events


def test_spike_kills():
    lv = levels.L8
    g = scene.Game(lv)
    sx, sy, sr = lv.spikes[0]
    g.x, g.y = sx, sy
    g.step(1.0 / 60.0, 0.0, 0.0)
    assert g.state == "dead"
    assert ("spike", 0) in g.events


def test_mover_moves_between_endpoints():
    m = scene.Mover(30, 100, 200, 100, 20, 10, speed=2.0, phase=0.0)
    x0 = m.rect_at(0.0)[0]
    xm = m.rect_at(2.0)[0]      # 单程时间 = speed，到达另一端
    x1 = m.rect_at(4.0)[0]      # 一个来回，回到起点
    assert abs(x0 - x1) < 1e-6
    assert abs((xm + 10) - 200) < 1e-6


def test_mover_kills_on_contact():
    lv = levels.L7
    g = scene.Game(lv)
    m = lv.movers[0]
    rx, ry, rw, rh = m.rect_at(0.0)
    g.x, g.y = rx + rw / 2, ry + rh / 2
    g.step(1.0 / 60.0, 0.0, 0.0)
    assert g.state == "dead"
    assert ("hazard", 0) in g.events


def test_platform_is_rideable():
    """蓝平台不是危险物：站上去不会被判死，并且会被平台带走。"""
    lv = levels.L11
    g = scene.Game(lv)
    m = lv.movers[0]
    assert m.kind == "platform"
    rx, ry, rw, rh = m.rect_at(0.0)
    g.x, g.y = rx + rw / 2, ry - scene.R_BALL + 1
    g.vx = g.vy = 0.0
    before = g.x
    for _ in range(60):
        g.step(1.0 / 60.0, 0.0, 0.0)
        assert g.state == "play", "平台不该判定死亡"
    assert abs(g.x - before) > 5, "应被平台横向带走"


def test_ice_reduces_damping():
    """冰面上小球滑得更远。"""
    def travel(level):
        g = scene.Game(level)
        g.x, g.y = 120, 300
        g.vx = 150.0
        g.vy = 0.0
        for _ in range(20):
            g.step(1.0 / 60.0, 0.0, 0.0)
        return g.x
    normal = scene.Level("n", [], [(5, 5, 1)], [], (120, 300), (0, 0, 10, 10))
    icy = scene.Level("i", [], [(5, 5, 1)], [], (120, 300), (0, 0, 10, 10),
                      ice=[(0, 200, 240, 120)])
    assert travel(icy) > travel(normal) + 8


def test_boost_accelerates():
    """加速带会把球推得更快。"""
    def speed_after(level):
        g = scene.Game(level)
        g.x, g.y = 120, 60
        g.vx = g.vy = 0.0
        for _ in range(20):
            g.step(1.0 / 60.0, 300.0, 0.0)
        return abs(g.vx)
    normal = scene.Level("n", [], [(5, 5, 1)], [], (120, 60), (0, 0, 10, 10))
    boosted = scene.Level("b", [], [(5, 5, 1)], [], (120, 60), (0, 0, 10, 10),
                          boost=[(0, 30, 240, 60, 3.0)])
    assert speed_after(boosted) > speed_after(normal) + 50


def test_level_data_sane():
    for lv in levels.LEVELS:
        assert lv.holes, lv.name
        for (x, y, w, h) in lv.walls:
            assert 0 <= x and 0 <= y and x + w <= scene.WIDTH and y + h <= scene.HEIGHT, (lv.name, x, y, w, h)
        for (x, y, r) in lv.holes:
            assert scene.PLAY_TOP <= y <= scene.HEIGHT, (lv.name, y)
        for (x, y) in lv.stars:
            assert scene.PLAY_TOP <= y <= scene.HEIGHT, (lv.name, y)
        for (x, y, r) in lv.spikes:
            assert scene.PLAY_TOP <= y <= scene.HEIGHT, (lv.name, y)
        for m in lv.movers:
            assert m.kind in ("hazard", "platform"), (lv.name, m.kind)
            assert 0 <= m.x0 <= scene.WIDTH and 0 <= m.x1 <= scene.WIDTH, lv.name
            assert scene.PLAY_TOP <= m.y0 <= scene.HEIGHT, lv.name
            assert scene.PLAY_TOP <= m.y1 <= scene.HEIGHT, lv.name
        gx, gy, gw, gh = lv.goal
        assert 0 <= gx and gx + gw <= scene.WIDTH and gy + gh <= scene.HEIGHT, lv.name


def test_all_levels_have_start_and_goal():
    assert len(levels.LEVELS) >= 14
    for lv in levels.LEVELS:
        assert lv.start and lv.goal, lv.name


if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    failed = 0
    for fn in fns:
        try:
            fn()
            print("PASS", fn.__name__)
        except AssertionError as e:
            failed += 1
            print("FAIL", fn.__name__, e)
    print("%d/%d passed" % (len(fns) - failed, len(fns)))
    sys.exit(1 if failed else 0)
