#!/usr/bin/env python3
"""sync.py —— 把框架文件推到设备上（USB，最快的一种同步方式）。

    python tools/sync.py                       # 自动找端口
    python tools/sync.py --port COM49
    python tools/sync.py --port COM49 --install tilt_ball

推什么：
    scripts/srun.py                -> /srun.py              （根目录唯一常驻文件）
    scripts/common/ble_io.py       -> /sd/script/common/ble_io.py
    scripts/common/version.py      -> /sd/script/common/version.py
    scripts/<id>/main.py           -> /sd/script/<id>/main.py      （--install）
    scripts/<id>/version.py        -> /sd/script/<id>/version.py   （--install）

**其实不装 USB 也能用**：网页的 check_and_run 会发现设备上没有 srun.py
（EXEC 返回 result=2），然后自己通过 BLE 把启动器装上去（自举）。
这个工具只是「第一次装机时更快」。

推完会逐个核对文件大小（mpremote 在 Windows 上会假报错，不能只看返回码）。
"""

import argparse
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

try:
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
except Exception:
    pass


def mpremote(*args, port=None, timeout=60):
    cmd = ['mpremote', 'connect']
    cmd.append(port if port else 'list')
    cmd += list(args)
    try:
        p = subprocess.run(cmd, capture_output=True, timeout=timeout)
        return p.returncode, p.stdout.decode('utf-8', 'replace'), p.stderr.decode('utf-8', 'replace')
    except FileNotFoundError:
        print('找不到 mpremote：pip install mpremote')
        sys.exit(1)
    except subprocess.TimeoutExpired:
        return 1, '', '超时'


def pick_port(explicit):
    if explicit:
        return explicit
    rc, out, err = mpremote(timeout=30)
    text = out + err
    ports = re.findall(r'(COM\d+)', text)
    for p in ports:
        print('发现端口:', p)
    if not ports:
        print('没找到串口（mpremote connect list）')
        sys.exit(1)
    return ports[0]


def device_exec(code, port):
    rc, out, err = mpremote('exec', code, port=port)
    return out + err


def ensure_dir(path, port):
    device_exec(
        "import os\ntry:\n os.mkdir(%r)\n print('mkdir', %r)\nexcept Exception as e:\n print(%r, e)\n"
        % (path, path, path), port)


def push(local, remote, port):
    if not os.path.exists(local):
        print('  跳过（本地没有 %s）' % local)
        return False
    rc, out, err = mpremote('fs', 'cp', local, ':' + remote, port=port)
    # mpremote 在 Windows 上会打印 "No such file or directory" 却其实成功了 -> 只看大小
    size = os.path.getsize(local)
    got = device_exec("import os\ntry:\n print(os.stat(%r)[6])\nexcept Exception as e:\n print(-1)\n"
                      % remote, port).strip().splitlines()
    got = got[-1].strip() if got else '-1'
    ok = (got == str(size))
    print('  %-46s %s (%s 字节)' % (remote, 'OK' if ok else '失败', got))
    if not ok:
        print('    本地大小 %d，mpremote 输出: %s %s' % (size, out.strip()[:80], err.strip()[:80]))
    return ok


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--port', default=None, help='串口，如 COM49；不给就自动找')
    ap.add_argument('--install', default=None, help='顺便把这个互动装到 /sd/script/<id>/')
    args = ap.parse_args()

    port = pick_port(args.port)
    print('端口:', port)

    print('① 目录')
    ensure_dir('/sd/script', port)
    ensure_dir('/sd/script/common', port)

    print('② 框架文件')
    ok = True
    ok &= push(os.path.join(ROOT, 'scripts', 'srun.py'), '/srun.py', port)
    ok &= push(os.path.join(ROOT, 'scripts', 'common', 'ble_io.py'),
               '/sd/script/common/ble_io.py', port)
    ok &= push(os.path.join(ROOT, 'scripts', 'common', 'version.py'),
               '/sd/script/common/version.py', port)

    if args.install:
        sid = args.install
        print('③ 互动', sid)
        ensure_dir('/sd/script/' + sid, port)
        ok &= push(os.path.join(ROOT, 'scripts', sid, 'main.py'),
                   '/sd/script/%s/main.py' % sid, port)
        ok &= push(os.path.join(ROOT, 'scripts', sid, 'version.py'),
                   '/sd/script/%s/version.py' % sid, port)

    print('④ 根目录（应该只有 srun.py + 你自己的脚本）')
    print('  ' + device_exec("import os\nprint(sorted(os.listdir('/')))\n", port).strip())

    if not ok:
        print('\n有文件没推成功')
        return 1
    print('\n✓ 同步完成')
    return 0


if __name__ == '__main__':
    sys.exit(main())
