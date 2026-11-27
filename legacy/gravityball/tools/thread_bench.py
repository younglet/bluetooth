import time
try:
    import _thread
except ImportError:
    print("no _thread")
    raise SystemExit

import em_system

state = {'x': 0.0, 'y': 0.0, 'n': 0}

def sampler():
    while True:
        try:
            a = em_system.get_imu_acc()
            if a:
                state['x'] = a[0]; state['y'] = a[1]; state['n'] += 1
        except Exception as e:
            print("sampler err", e)
        time.sleep_ms(20)

_thread.stack_size(8192)
_thread.start_new_thread(sampler, ())
time.sleep_ms(500)
t0 = time.ticks_ms()
n = 0
while time.ticks_diff(time.ticks_ms(), t0) < 3000:
    n += 1
    time.sleep_ms(8)
print("main frames:", n, "in 3s; imu reads:", state['n'], "last:", state['x'], state['y'])
