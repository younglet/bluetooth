"""PC 端蓝牙抓包小工具（验证「设备 -> 网页」这条链路）。

    python tools/ble_capture.py                 # 扫设备 + 订阅 NUS 通知，存 5 秒的原始字节
    python tools/ble_capture.py --seconds 10    # 多抓一会儿

输出：
  * 扫描到的所有 BLE 设备（名字 / RSSI）
  * 设备的 GATT 服务和特征
  * 收到的原始字节（十六进制，前 8 帧）+ 存成 build/bt_capture.bin

拿到 build/bt_capture.bin 后可以用 node tests/parse_capture.js 验证网页端解析器。
"""
import argparse
import asyncio
import json
import os
import subprocess
import sys

try:
    from bleak import BleakClient, BleakScanner
except ImportError:
    print("需要 bleak：pip install bleak")
    sys.exit(1)

NUS_SERVICE = "6e400001-b5a3-f393-e0a9-e50e24dcca9e"
NUS_NOTIFY = "6e400003-b5a3-f393-e0a9-e50e24dcca9e"
NUS_WRITE = "6e400002-b5a3-f393-e0a9-e50e24dcca9e"

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
OUT_DIR = os.path.join(ROOT, "build")
OUT = os.path.join(OUT_DIR, "bt_capture.bin")


def hexs(b):
    return " ".join("%02X" % x for x in b)


def script_frames(text, name, chunk=60):
    """用 web/transport.js 组帧（保证和网页完全一致）。"""
    p = os.path.join(ROOT, "web", "transport.js").replace("\\", "/")
    js = ("require(%s);const T=globalThis.Transport;"
          "const c=new TextEncoder().encode(process.argv[1]);"
          "const f=T.scriptFrames(process.argv[2],c,%d,1,false);"
          "const h=a=>Array.from(a).map(b=>b.toString(16).padStart(2,'0')).join('');"
          "process.stdout.write(JSON.stringify(f.map(h)));") % (json.dumps(p), chunk)
    return [bytes.fromhex(x) for x in
            json.loads(subprocess.check_output(["node", "-e", js, text, name]).decode())]


def exec_frame(name):
    p = os.path.join(ROOT, "web", "transport.js").replace("\\", "/")
    js = ("require(%s);const T=globalThis.Transport;"
          "const nm=new TextEncoder().encode(process.argv[1]);"
          "const h=a=>Array.from(a).map(b=>b.toString(16).padStart(2,'0')).join('');"
          "process.stdout.write(h(T.buildComBFrame([0x05, nm.length, ...nm], 0x80D3)));"
          ) % json.dumps(p)
    return bytes.fromhex(subprocess.check_output(["node", "-e", js, name]).decode())


async def start_via_launcher(client, sid):
    """写 _cmd.py = "run <id>"，再 EXEC srun.py。"""
    for f in script_frames("run " + sid, "_cmd.py"):
        await client.write_gatt_char(NUS_WRITE, f, response=True)
        await asyncio.sleep(0.05)
    await asyncio.sleep(0.6)
    await client.write_gatt_char(NUS_WRITE, exec_frame("srun.py"), response=True)


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seconds", type=float, default=5.0)
    ap.add_argument("--name", default="whalesbot")
    ap.add_argument("--run", default=None,
                    help="连上后先跑这个互动（写 _cmd.py=run <id> + EXEC srun.py）")
    args = ap.parse_args()

    print("== 扫描 BLE 设备 ==")
    found = await BleakScanner.discover(timeout=8.0, return_adv=True)
    if not found:
        print("什么都没扫到：设备蓝牙可能没开，或适配器没开")
        return 1
    target = None
    exact = None
    pref = []
    for key, val in found.items():
        # bleak 3.x: {address: (BLEDevice, AdvertisementData)}
        dev, adv = (val if isinstance(val, tuple) else (key, val))
        addr = getattr(dev, "address", key)
        nm = getattr(dev, "name", None) or getattr(adv, "local_name", None)
        rssi = getattr(adv, "rssi", -999)
        print("  %s  name=%s  rssi=%s" % (addr, nm, rssi))
        if (nm or "").lower() == args.name.lower():
            exact = addr
        elif (nm or "").lower().startswith(args.name.lower()):
            pref.append((rssi, addr))
    if exact:
        print("精确匹配到：%s" % exact)
        target = exact
    elif pref:
        # 同型号可能不止一台，选信号最强的
        pref.sort(reverse=True)
        target = pref[0][1]
        if len(pref) > 1:
            print("找到 %d 台，选信号最强的" % len(pref))
    if target is None:
        print("没找到名字以 %s 开头的设备" % args.name)
        return 1
    print("选中：%s" % target)

    chunks = []
    frames = []

    async with BleakClient(target) as client:
        print("\n== GATT 服务 ==")
        for s in client.services:
            print("  service %s" % s.uuid)
            for c in s.characteristics:
                props = ",".join(c.properties)
                print("      char %s  [%s]" % (c.uuid, props))

        def on_notify(sender, data):
            chunks.append(bytes(data))
            if len(frames) < 8:
                frames.append(bytes(data))
                print("  notify %d 字节: %s" % (len(data), hexs(data)))

        try:
            await client.start_notify(NUS_NOTIFY, on_notify)
            print("\n已订阅 %s" % NUS_NOTIFY)
        except Exception as e:
            print("订阅失败:", e)
            return 1

        if args.run:
            # 走启动器：先写 _cmd.py=run <id>，再 EXEC srun.py
            print("启动互动: %s" % args.run)
            await start_via_launcher(client, args.run)
            await asyncio.sleep(1.5)

        print("正在收 %d 秒..." % args.seconds)
        await asyncio.sleep(args.seconds)

    blob = b"".join(chunks)
    os.makedirs(OUT_DIR, exist_ok=True)
    with open(OUT, "wb") as f:
        f.write(blob)
    print("\n共收到 %d 帧 / %d 字节 -> %s" % (len(chunks), len(blob), OUT))
    if frames:
        print("前 8 帧:")
        for fr in frames:
            print("  " + hexs(fr))
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
