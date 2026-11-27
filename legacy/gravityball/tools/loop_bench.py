import time
import em_display as disp

disp.init_canvas()
disp.set_bg_color(0x101820)
lab = disp.draw_label(4, 5, "L1 *0/3 12.3s 999", 0xFFFFFF, 14, False)
ball = disp.draw_circle(120, 52, 8, 0xFF7043, 0xFFFFFF, 1, False)

def bench(name, fn, n=50):
    t0 = time.ticks_us()
    for i in range(n):
        fn(i)
    t1 = time.ticks_us()
    print("%-16s %8.1f us/次" % (name, (t1 - t0) / float(n)))

bench("get_touch", lambda i: disp.get_touch())
bench("set_pos", lambda i: disp.set_pos(ball, 100 + (i % 10), 50 + (i % 7)))
bench("set_label_text", lambda i: disp.set_label_text(lab, "L1 *%d/3 12.3s %d" % (i % 4, i)))
bench("get_obj_count", lambda i: disp.get_obj_count())
bench("sleep_ms(1)", lambda i: time.sleep_ms(1))
