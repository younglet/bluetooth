"""srun.py —— 框架启动器（设备 flash 根目录里**唯一**的常驻文件）。

**为什么需要它**

实测固件的两条硬约束：
  * EXEC 按名字跑脚本，**只认 flash 根目录的平铺 .py 文件**
    （`/sd/script/x/main.py`、`tilt_ball/main.py`、`sd/...` 全是 result=2）
  * BLE 上传**只接受平铺的 .py 文件名**（带路径 result=2）

所以「网页直接 EXEC 到 /sd/script/<id>/ 里的代码」做不到。
折中：根目录只放**这一个固定的启动器**，所有互动代码都藏在 /sd/script/ 里，
靠「命令文件」指挥启动器去跑 / 装。

    BLE: 写 _cmd.py（一行命令） -> EXEC srun.py -> srun 读命令 -> 干活

**命令格式**（写进根目录 `/_cmd.py`，一行为一条）

    run <id>              跑 /sd/script/<id>/main.py
    install <id>          把根目录的中转文件装进 /sd/script/<id>/（只装不跑）
    install_common        只装公共模块 /sd/script/common/（BLE 自动安装用）
    check                 扫 /sd/script/*/version.py，用 CHECK 帧回报版本
    clean                 清掉根目录里所有中转残留（正常情况下本来就是空的）
    ls                    打印 /sd/script 目录树（调试用）
    root                  打印 flash 根目录内容（调试用）
    version               打印启动器自己的版本

**根目录长什么样**

    flash 根  /srun.py                    ← 唯一常驻文件（就是这个启动器）
              /_cmd.py                    ← 瞬时命令文件（读完立刻删）
              /_x_*.py                    ← 瞬时中转（用完立刻删，clean 兜底）

    /sd/script/
       ├─ common/ble_io.py               ← 公共模块（BLE 可自动安装）
       ├─ common/version.py
       └─ <id>/main.py, version.py

**根目录永远保持干净**：所有中转文件都带 `_x_` 前缀，启动器每次跑完都会
扫一遍根目录把 `_x_*` 删掉（用户自己放在根目录的脚本不受影响）。
"""

import os
import sys
import gc

SRUN_VERSION = "1.2.0"

ROOT = '/'              # flash 根目录（所有中转文件落在这里）
SD = '/sd/script'       # 代码目录（互动代码都在这儿）
CMD_FILE = ROOT + '/_cmd.py'
ERR_FILE = SD + '/srun_err.txt'
XFER = '_x_'            # 中转文件前缀（根目录里带这个前缀的都是我们的临时文件）

# CHECK 帧（框架保留 type=3）
MAGIC0, MAGIC1 = 0xAA, 0x55
PROTO_VER = 1
TYPE_CHECK = 3


# ----------------------------------------------------------------- 小工具
def read_cmd():
    try:
        f = open(CMD_FILE)
        try:
            return f.read().strip()
        finally:
            f.close()
    except Exception:
        return ''


def drop(path):
    try:
        os.remove(path)
    except Exception:
        pass


def exists(p):
    try:
        os.stat(p)
        return True
    except Exception:
        return False


def is_dir(p):
    try:
        return (os.stat(p)[0] & 0x4000) != 0
    except Exception:
        return False


def ensure_dir(p):
    try:
        if not exists(p):
            os.mkdir(p)
    except Exception:
        pass


def listdir(p):
    try:
        return sorted(os.listdir(p))
    except Exception:
        return []


def report_error(e):
    msg = '[srun] error: %r\n' % (e,)
    try:
        msg += ''.join(sys.print_exception(e))
    except Exception:
        pass
    print(msg)
    # 错误日志放 SD（不污染 flash 根目录）；SD 写不了就算了
    try:
        ensure_dir(SD)
        f = open(ERR_FILE, 'w')
        try:
            f.write(msg)
        finally:
            f.close()
    except Exception:
        pass


def clear_error():
    """上一次跑成功了就把旧错误日志删掉（免得误导）。"""
    try:
        if exists(ERR_FILE):
            os.remove(ERR_FILE)
    except Exception:
        pass


# ----------------------------------------------------------------- 根目录清扫
def sweep():
    """把根目录里所有中转残留（_x_*）删掉。

    启动器**每次跑完都会执行**，所以即使传输中断/安装失败，
    根目录也不会攒下垃圾 —— 根目录里除了 srun.py 和用户自己的脚本，什么都不该有。
    """
    n = 0
    for name in listdir(ROOT):
        if name.startswith(XFER):
            drop(ROOT + '/' + name)
            n += 1
    if n:
        print('[srun] 清理了 %d 个中转残留' % n)
    return n


# ----------------------------------------------------------------- 版本
def read_version(path):
    """从 version.py 里读 VERSION 字段（读不到返回 None）。"""
    try:
        f = open(path)
        try:
            text = f.read()
        finally:
            f.close()
    except Exception:
        return None
    for line in text.split("\n")[:40]:
        s = line.strip()
        if not s.startswith("VERSION"):
            continue
        eq = s.find("=")
        if eq < 0:
            continue
        rest = s[eq + 1:].strip()
        if rest[:1] in ('"', "'"):
            q = rest[0]
            end = rest.find(q, 1)
            if end > 0:
                return rest[1:end]
        return rest
    return None


def scan_versions():
    """扫 /sd/script 下每个目录的 version.py -> ['tilt_ball=1.3.1', ...]"""
    out = []
    for n in listdir(SD):
        p = SD + '/' + n
        if not is_dir(p):
            continue
        v = read_version(p + '/version.py')
        out.append(n + '=' + (v if v else '-'))
    return out


def send_check(text):
    """把版本清单用 CHECK 帧发回网页（AA 55 | ver | 03 | len | ascii | crc8）。"""
    payload = text.encode()
    body = bytearray(5 + len(payload) + 1)
    body[0], body[1] = MAGIC0, MAGIC1
    body[2], body[3] = PROTO_VER, TYPE_CHECK
    body[4] = len(payload)
    body[5:5 + len(payload)] = payload
    s = 0
    for i in range(5 + len(payload)):
        s += body[i]
    body[5 + len(payload)] = s & 0xFF
    try:
        import em_ble as ble
        ble.pc_trs(bytes(body))
        return True
    except Exception as e:
        print('[srun] send_check failed:', e)
        return False


def do_check():
    items = scan_versions()
    items.append('srun=' + SRUN_VERSION)
    text = ';'.join(items) if items else 'EMPTY'
    print('[srun] CHECK:', text)
    send_check(text)


# ----------------------------------------------------------------- 跑 / 装
def run_file(path):
    """读文件并 exec（先把脚本所在目录和公共模块目录加进 sys.path）。"""
    d = path.rsplit('/', 1)[0] if '/' in path else ''
    for p in (d, SD + '/common'):
        if p and p not in sys.path:
            sys.path.insert(0, p)
    f = open(path)
    try:
        code = f.read()
    finally:
        f.close()
    gc.collect()
    exec(code, {'__name__': '__main__'})


def install_one(src, dst, required=False):
    """把一个中转文件搬过去（写完就关，最后删掉源文件）。"""
    if not exists(src):
        if required:
            print('[srun] install: 找不到中转文件 %s' % src)
        return False
    try:
        f = open(src, 'rb')
        try:
            data = f.read()
        finally:
            f.close()
        ensure_dir(dst.rsplit('/', 1)[0])
        g = open(dst, 'wb')
        try:
            g.write(data)
        finally:
            g.close()
        print('[srun] %s (%d bytes) -> %s' % (src, len(data), dst))
        drop(src)          # 中转文件用完就删，根目录保持干净
        return True
    except Exception as e:
        report_error(e)
        return False


def do_install(sid):
    """把根目录的中转文件装进 /sd/script/<sid>/。

    中转文件（BLE 只能传平铺名，所以先落到根目录）：
        /_x_<id>.py            -> /sd/script/<id>/main.py
        /_x_<id>_version.py    -> /sd/script/<id>/version.py
        /_x_common_ble_io.py  -> /sd/script/common/ble_io.py
        /_x_common_version.py -> /sd/script/common/version.py

    老版本网页用的是 /<id>.py、/<id>_version.py，这里也认（兼容）。
    """
    ensure_dir(SD)
    ensure_dir(SD + '/' + sid)

    main_src = ROOT + '/' + XFER + sid + '.py'
    if not exists(main_src):
        main_src = ROOT + '/' + sid + '.py'          # 老格式兼容
    ok = install_one(main_src, SD + '/' + sid + '/main.py', required=True)

    ver_src = ROOT + '/' + XFER + sid + '_version.py'
    if not exists(ver_src):
        ver_src = ROOT + '/' + sid + '_version.py'    # 老格式兼容
    if exists(ver_src):
        ok = install_one(ver_src, SD + '/' + sid + '/version.py') and ok
    else:
        print('[srun] 提示：没有 %s，version.py 未更新' % ver_src)

    # 公共模块（框架代码，BLE 也能装 -> 不用 USB 同步）
    install_one(ROOT + '/' + XFER + 'common_ble_io.py', SD + '/common/ble_io.py')
    install_one(ROOT + '/' + XFER + 'common_version.py', SD + '/common/version.py')
    return ok


def do_install_common():
    """只装公共模块（common/ble_io.py + common/version.py）。

    公共模块是框架代码，但也能通过 BLE 装 —— 所以新设备不需要 USB 同步。
    """
    ensure_dir(SD)
    ensure_dir(SD + '/common')
    ok = install_one(ROOT + '/' + XFER + 'common_ble_io.py', SD + '/common/ble_io.py')
    install_one(ROOT + '/' + XFER + 'common_version.py', SD + '/common/version.py')
    return ok


def do_ls():
    print('[srun] %s: %s' % (SD, listdir(SD)))
    for n in listdir(SD):
        p = SD + '/' + n
        if is_dir(p):
            print('   %s/ %s' % (n, listdir(p)))


def do_root():
    names = listdir(ROOT)
    print('[srun] flash 根目录: %s' % names)
    stray = [n for n in names if n.startswith(XFER)]
    if stray:
        print('[srun] 有中转残留: %s' % stray)


# ----------------------------------------------------------------- 主流程
def main():
    cmd = read_cmd()
    drop(CMD_FILE)                      # 先删，保证不会重复执行
    parts = cmd.split()
    try:
        if not parts:
            print('[srun] 没有命令')
            return

        action = parts[0]
        arg = parts[1] if len(parts) > 1 else ''

        if action == 'ls':
            do_ls()
        elif action == 'root':
            do_root()
        elif action == 'clean':
            sweep()
        elif action == 'version':
            print('[srun] srun.py v%s' % SRUN_VERSION)
        elif action == 'check':
            do_check()
        elif action == 'install':
            if not arg:
                print('[srun] install 需要 id')
                return
            do_install(arg)          # 只装，不跑（要跑用 run）
        elif action == 'install_common':
            do_install_common()      # 只装公共模块
        elif action == 'run':
            if not arg:
                print('[srun] run 需要 id')
                return
            target = SD + '/' + arg + '/main.py'
            if not exists(target):
                print('[srun] 找不到 %s' % target)
                return
            print('[srun] running %s' % target)
            run_file(target)
        else:
            print('[srun] 不认识的命令: %s' % cmd)
    except Exception as e:
        report_error(e)
    else:
        clear_error()                # 跑成功了，旧的错误日志作废
    finally:
        sweep()                      # 每次跑完都把根目录扫干净


main()
