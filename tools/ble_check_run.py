"""ble_check_run.py —— PC 端复刻网页「check_and_run」（走启动器 srun.py）。

    python tools/ble_check_run.py
    python tools/ble_check_run.py --id tilt_ball --no-run
    python tools/ble_check_run.py --name whalesbot_XXXX

流程和网页完全一样：
  1) 写 _cmd.py = "check"  -> EXEC /srun.py -> 设备发 CHECK 帧（读 /sd/script/*/version.py）
     （设备根目录没有 srun.py 时会自动补装 —— 自举，不用 USB）
  2) 和仓库 scripts/<id>/version.py 比（公共模块 common/version.py 也比）
  3) 不一致：BLE 上传 main.py 到根目录 /_x_<id>.py
             -> 写 _cmd.py = "install <id>" -> EXEC /srun.py（装进 /sd/script/<id>/main.py）
  4) 写 _cmd.py = "run <id>" -> EXEC /srun.py

中转文件全部用 _x_ 前缀，启动器用完就删 —— 设备根目录始终只有 srun.py。
"""
import argparse
import asyncio
import json
import os
import re
import subprocess
import sys

try:
    from bleak import BleakClient, BleakScanner
except ImportError:
    print("需要 bleak：pip install bleak")
    sys.exit(1)

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
NUS_WRITE = "6e400002-b5a3-f393-e0a9-e50e24dcca9e"
NUS_NOTIFY = "6e400003-b5a3-f393-e0a9-e50e24dcca9e"
TARGET = "whalesbot"          # 默认按前缀匹配，选信号最强的那台（同型号多台时）
LAUNCHER = "srun.py"
CMD_FILE = "_cmd.py"
XFER = "_x_"

JS_FRAMES = r"""
require(%s);
const T = globalThis.Transport;
const content = new TextEncoder().encode(process.argv[1]);
const frames = T.scriptFrames(process.argv[2], content, 60, 1, false);
const hex = a => Array.from(a).map(b=>b.toString(16).padStart(2,'0')).join('');
process.stdout.write(JSON.stringify(frames.map(hex)));
"""

JS_EXEC = r"""
require(%s);
const T = globalThis.Transport;
const nm = new TextEncoder().encode(process.argv[1]);
const hex = a => Array.from(a).map(b=>b.toString(16).padStart(2,'0')).join('');
process.stdout.write(hex(T.buildComBFrame([0x05, nm.length, ...nm], 0x80D3)));
"""


def _js(tpl, *args):
    p = os.path.join(ROOT, "web", "transport.js").replace("\\", "/")
    return subprocess.check_output(["node", "-e", tpl % json.dumps(p)] + list(args))


def build_frames(text, name):
    out = _js(JS_FRAMES, text, name)
    return [bytes.fromhex(h) for h in json.loads(out.decode("utf-8"))]


def exec_frame(name):
    return bytes.fromhex(_js(JS_EXEC, name).decode())


def local_version(sid):
    p = os.path.join(ROOT, "scripts", sid, "version.py")
    if not os.path.exists(p):
        return None
    m = re.search(r'VERSION\s*=\s*["\']([^"\']+)["\']',
                  open(p, encoding="utf-8").read())
    return m.group(1) if m else None


def read_text(rel):
    p = os.path.join(ROOT, rel)
    if not os.path.exists(p):
        return None
    return open(p, encoding="utf-8").read()


def local_srun_version():
    """本地 scripts/srun.py 的版本（设备上的旧了就得升级）。"""
    txt = read_text(os.path.join("scripts", LAUNCHER))
    if not txt:
        return None
    m = re.search(r'SRUN_VERSION\s*=\s*["\']([^"\']+)["\']', txt)
    return m.group(1) if m else None


def parse_check(b):
    """CHECK：AA 55 01 03 len ascii crc8"""
    i = b.find(b"\xaa\x55")
    if i < 0 or len(b) < i + 6 or b[i + 3] != 3:
        return None
    n = b[i + 4]
    text = b[i + 5:i + 5 + n].decode("utf-8", "replace")
    items = {}
    for part in text.split(";"):
        if "=" in part:
            k, v = part.split("=", 1)
            items[k] = v
    return items


async def wait_reply(replies, since, timeout):
    loop = asyncio.get_event_loop()
    t0 = loop.time()
    while loop.time() - t0 < timeout:
        if len(replies) > since:
            return replies[-1]
        await asyncio.sleep(0.05)
    return None


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--id", default="tilt_ball")
    ap.add_argument("--name", default=TARGET,
                    help="设备名前缀（默认 whalesbot，选信号最强的）；写全名则精确匹配")
    ap.add_argument("--no-run", action="store_true")
    ap.add_argument("--delay", type=float, default=0.04)
    args = ap.parse_args()
    sid = args.id

    local_ver = local_version(sid)
    print("互动 %s，本地版本 %s" % (sid, local_ver))

    found = await BleakScanner.discover(timeout=8.0, return_adv=True)
    # 同型号设备可能不止一台：全名精确匹配优先，否则选前缀匹配里信号最强的
    cands = []
    for k, v in found.items():
        dev, adv = v if isinstance(v, tuple) else (k, v)
        nm = getattr(dev, "name", None) or getattr(adv, "local_name", None)
        if not nm:
            continue
        rssi = getattr(adv, "rssi", -999)
        cands.append((nm, getattr(dev, "address", k), rssi))
    exact = [c for c in cands if c[0] == args.name]
    pref = [c for c in cands if c[0].lower().startswith(args.name.lower())]
    pick = (exact or sorted(pref, key=lambda c: -c[2]))
    if not pick:
        print("找不到名字以 %s 开头的设备" % args.name)
        print("扫到的设备: %s" % ", ".join(sorted(set(c[0] for c in cands))))
        return 1
    name, addr, rssi = pick[0]
    if len(pick) > 1:
        print("找到 %d 台同名设备，选信号最强的：" % len(pick))
        for c in sorted(pick, key=lambda c: -c[2]):
            print("   %-22s %s  RSSI %s%s" % (c[0], c[1], c[2], "  <= 选中" if c is pick[0] else ""))
    print("设备: %s (%s, RSSI %s)" % (name, addr, rssi))

    replies, checks, data = [], [], []

    async with BleakClient(addr) as client:
        async def cb(s, d):
            b = bytes(d)
            if len(b) >= 12 and b[6] == 0x00 and b[7] == 0xD3:
                replies.append((b[9], b[10]))
            else:
                items = parse_check(b)
                if items is not None:
                    checks.append(items)
                else:
                    data.append(b)

        await client.start_notify(NUS_NOTIFY, cb)

        async def upload(text, name):
            frames = build_frames(text, name)
            replies.clear()
            await client.write_gatt_char(NUS_WRITE, frames[0], response=True)
            r = await wait_reply(replies, 0, 3.0)
            if not r or r[1] != 0:
                return False, r
            for i in range(1, len(frames) - 1):
                await client.write_gatt_char(NUS_WRITE, frames[i], response=True)
                await asyncio.sleep(args.delay)
            await asyncio.sleep(0.4)
            bad = [x for x in replies if x[0] == 0x02 and x[1] != 0]
            if bad:
                return False, ('badfrag', len(bad))
            n = len(replies)
            await client.write_gatt_char(NUS_WRITE, frames[-1], response=True)
            end = await wait_reply(replies, n, 4.0)
            return (end is not None and end[1] == 0), end

        async def run_cmd(cmd):
            ok, r = await upload(cmd, CMD_FILE)
            if not ok:
                print("   写 %s 失败: %s" % (CMD_FILE, r))
                return None
            replies.clear()
            await client.write_gatt_char(NUS_WRITE, exec_frame(LAUNCHER), response=True)
            return await wait_reply(replies, 0, 5.0)

        async def ensure_launcher():
            """设备根目录没有 srun.py（EXEC result=2）时，直接用 BLE 把它装上。"""
            src = read_text(os.path.join("scripts", LAUNCHER))
            if not src:
                print("   !! 仓库里没有 scripts/%s" % LAUNCHER)
                return False
            print("   设备上没有 %s，正在安装…" % LAUNCHER)
            ok, r = await upload(src, LAUNCHER)
            if not ok:
                print("   !! 安装 %s 失败: %s" % (LAUNCHER, r))
                return False
            return True

        # ---- ① 检查 ----
        print("① 检查：EXEC %s (cmd=check)" % LAUNCHER)
        checks.clear()
        r = await run_cmd("check")
        if r and r[1] == 2:
            # result=2 = 根目录没有启动器 -> 自举
            if await ensure_launcher():
                r = await run_cmd("check")
        print("   启动器应答:", r)
        if not r or r[1] != 0:
            print("   !! 启动器没有正常执行")
            return 1
        for _ in range(80):
            if checks:
                break
            await asyncio.sleep(0.05)
        if not checks:
            # 收不到 CHECK 帧 = 启动器太老，不认识 check 命令 -> 升级
            print("   !! 没收到 CHECK 帧（启动器太旧？）-> 升级")
            if await ensure_launcher():
                checks.clear()
                r = await run_cmd("check")
                for _ in range(80):
                    if checks:
                        break
                    await asyncio.sleep(0.05)
            if not checks:
                print("   !! 还是没收到 CHECK 帧")
                return 1
        dev = checks[-1]
        print("   设备上的互动:", dev)

        # 启动器版本对不上 -> 升级（换设备/旧固件都要能用）
        want_srun = local_srun_version()
        have_srun = dev.get("srun")
        if want_srun and have_srun != want_srun:
            print("   启动器版本 %s ≠ 本地 %s -> 升级" % (have_srun or "未知", want_srun))
            if not await ensure_launcher():
                return 1
            checks.clear()
            r = await run_cmd("check")
            for _ in range(80):
                if checks:
                    break
                await asyncio.sleep(0.05)
            if not checks:
                print("   !! 升级后还是收不到 CHECK 帧")
                return 1
            dev = checks[-1]
            print("   升级后:", dev)

        # ---- ② 版本 ----
        dev_ver = dev.get(sid)
        need = (not dev_ver or dev_ver == '-' or dev_ver != local_ver)
        local_common = local_version("common")
        dev_common = dev.get("common")
        need_common = (not dev_common or dev_common == '-' or
                       dev_common != local_common)
        if not dev_ver or dev_ver == '-':
            print("② 版本：设备上没有 %s" % sid)
        elif need:
            print("② 版本：设备 %s ≠ 本地 %s，需要更新" % (dev_ver, local_ver))
        else:
            print("② 版本：一致（%s），跳过传输" % dev_ver)
        print("   公共模块 common：设备 %s / 本地 %s%s" % (
            dev_common, local_common, "（需要更新）" if need_common else ""))

        # ---- ③ 传输 ----
        if need or need_common:
            if need:
                main_text = read_text(os.path.join("scripts", sid, "main.py"))
                ver_text = read_text(os.path.join("scripts", sid, "version.py"))
                size = len(main_text.encode()) + len(ver_text.encode())
                print("③ 传输：%s (%d 字节 → 约 %.1f 秒)" % (
                    sid + "/{main,version}.py", size, size / 1024 * 1.9))
                ok, r = await upload(main_text, XFER + sid + ".py")
                print("   main 上传:", r)
                if not ok:
                    print("   !! main 上传失败")
                    return 1
                ok, r = await upload(ver_text, XFER + sid + "_version.py")
                print("   version 上传:", r)
                if not ok:
                    print("   !! version 上传失败")
                    return 1
            if need_common:
                c_text = read_text(os.path.join("scripts", "common", "ble_io.py"))
                cv_text = read_text(os.path.join("scripts", "common", "version.py"))
                ok, r = await upload(c_text, XFER + "common_ble_io.py")
                print("   common/ble_io.py 上传:", r)
                if not ok:
                    print("   !! 公共模块上传失败")
                    return 1
                ok, r = await upload(cv_text, XFER + "common_version.py")
                print("   common/version.py 上传:", r)
                if not ok:
                    print("   !! 公共模块版本上传失败")
                    return 1
            if need:
                r = await run_cmd("install " + sid)
                print("   install 应答:", r)
                if not r or r[1] != 0:
                    print("   !! install 失败")
                    return 1
            if need_common:
                r = await run_cmd("install_common")
                print("   install_common 应答:", r)
                if not r or r[1] != 0:
                    print("   !! install_common 失败")
                    return 1
        else:
            print("③ 传输：跳过")

        # ---- ④ 运行 ----
        if args.no_run:
            print("④ 运行：跳过（--no-run）")
            return 0
        print("④ 运行：cmd=run %s" % sid)
        data.clear()
        r = await run_cmd("run " + sid)
        print("   应答:", r)
        if not r or r[1] != 0:
            print("   !! 运行失败")
            return 1
        await asyncio.sleep(3.0)
        if data:
            print("✓ 完成，收到业务帧 %d 个" % len(data))
            print("   示例:", data[-1].hex(" "))
        else:
            print("!! 启动器执行了，但**没收到任何业务帧** —— 设备端脚本可能报错")
            print("   USB 看日志：mpremote connect COMxx exec \"exec(open('/srun.py').read())\"")
            print("   常见原因：/sd/script/common/ble_io.py 没装（import ble_io 失败）")
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
