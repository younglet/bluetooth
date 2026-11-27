"""check.py —— 版本检查探针（**调试用**，不再需要装到设备上）。

设备端框架已经把版本检查做成启动器的内置命令（`srun.py check`），
所以这个文件只留在仓库里，用 USB 跑一下就能看设备上各互动的版本：

    mpremote connect COMxx run :sd/script/check.py
    # 或者直接把它推到设备再跑：
    mpremote connect COMxx fs cp scripts/check.py :/check.py
    mpremote connect COMxx run :/check.py

它做什么：
扫 /sd/script 下每个互动目录的 version.py，打印「id=版本」清单；
如果能 import em_ble，还会用一帧 CHECK 协议发回网页（网页端 protocol.js 认）。

CHECK 帧格式（和业务帧同族，靠 type 区分）：
    AA 55 | ver=1 | type=3 | len | ascii | crc8
    总长 = 5 + len + 1
    ascii 内容： "tilt_ball=1.3.1;common=1.0.0;srun=1.1.0"
"""

import os

MAGIC0, MAGIC1 = 0xAA, 0x55
PROTO_VER = 1
TYPE_CHECK = 3
SD = '/sd/script'


def _crc8(buf, n):
    s = 0
    for i in range(n):
        s += buf[i]
    return s & 0xFF


def send_check(text):
    payload = text.encode()
    body = bytearray(5 + len(payload) + 1)
    body[0], body[1] = MAGIC0, MAGIC1
    body[2], body[3] = PROTO_VER, TYPE_CHECK
    body[4] = len(payload)
    body[5:5 + len(payload)] = payload
    body[5 + len(payload)] = _crc8(body, 5 + len(payload))
    try:
        import em_ble as ble
        ble.pc_trs(bytes(body))
        return True
    except Exception as e:
        print('send_check failed:', e)
        return False


def read_version(path):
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


def scan():
    out = []
    try:
        names = sorted(os.listdir(SD))
    except Exception:
        return out
    for n in names:
        p = SD + '/' + n
        try:
            if not os.stat(p)[0] & 0x4000:      # 不是目录
                continue
        except Exception:
            continue
        v = read_version(p + '/version.py')
        out.append(n + '=' + (v if v else '-'))
    return out


def main():
    items = scan()
    text = ';'.join(items) if items else 'EMPTY'
    print('CHECK:', text)
    send_check(text)


main()
