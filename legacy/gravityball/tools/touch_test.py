"""设备端触摸测试：连着打 15 秒的触摸状态，看驱动到底报什么。

    mpremote connect COM41 run tools/touch_test.py
"""

import time

import em_display as disp


def main():
    disp.init_canvas()
    disp.set_bg_color(0x071727)
    print("start: 请随便点几下屏幕（2 分钟）")
    t0 = time.ticks_ms()
    last = None
    changes = 0
    while time.ticks_diff(time.ticks_ms(), t0) < 150000:
        x, y, p = disp.get_touch()
        cur = (x, y, p)
        if cur != last:
            print("t=%5d  x=%4d y=%4d pressed=%d" % (
                time.ticks_diff(time.ticks_ms(), t0), x, y, p))
            last = cur
            changes += 1
        time.sleep_ms(8)
    print("变化次数:", changes)


main()
