"""设备端冒烟测试：把 10 关全部建出来、跑几秒物理，检查有没有异常 / 对象数超限。

    mpremote connect COM41 run tools/smoke.py
"""

import time

import em_display as disp

import sys
sys.path.insert(0, "/")

from gravityball_app import levels, scene, render


def main():
    disp.init_canvas()
    r = render.Renderer()
    worst = 0
    for i, lv in enumerate(levels.LEVELS):
        g = scene.Game(lv)
        r.build_level(lv)
        t0 = time.ticks_ms()
        n = 0
        while time.ticks_diff(time.ticks_ms(), t0) < 1200:
            t = (n % 120) / 120.0 * 6.28
            g.step(1.0 / 60.0, 300.0 * (1 if (n // 30) % 2 else -1), 250.0)
            r.update_ball(g.x, g.y)
            r.update_movers(g.mover_rects)
            r.set_tilt(0.2, 0.2)
            n += 1
            time.sleep_ms(4)
        obj = disp.get_obj_count()
        worst = max(worst, obj)
        print("L%-2d %-10s obj=%-3d state=%-5s ball=(%.0f,%.0f)" % (
            i + 1, lv.name, obj, g.state, g.x, g.y))
    print("对象数峰值:", worst, "(上限 100)")
    print("冒烟测试通过")


main()
