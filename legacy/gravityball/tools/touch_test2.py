import time
import em_display as disp

disp.init_canvas()
disp.set_bg_color(0x071727)
ball = disp.draw_circle(120, 160, 10, 0x7BF9F6, 0xFFFFFF, 1, False)
print("touch test2: 每 200ms 打印一次触摸 + 画面持续刷新")
t0 = time.ticks_ms()
i = 0
while time.ticks_diff(time.ticks_ms(), t0) < 90000:
    x, y, p = disp.get_touch()
    # 同时持续刷屏（set_pos 挪球）
    disp.set_pos(ball, 40 + (i * 3) % 160, 100 + (i * 5) % 120)
    if i % 25 == 0:
        print("t=%5d x=%4d y=%4d p=%d" % (time.ticks_diff(time.ticks_ms(), t0), x, y, p))
    i += 1
    time.sleep_ms(8)
print("done")
