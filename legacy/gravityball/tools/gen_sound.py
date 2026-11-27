"""生成设备用的音效 WAV（16kHz / 单声道 / 16bit PCM）。

风格参考 sudoku（tools/gen_sound.py），这里按重力小球的需要加了几种。

用法：
    python tools/gen_sound.py            # 输出到 assets/sound/
    python tools/gen_sound.py --check    # 只检查现有 wav 格式
"""

import math
import os
import struct
import sys
import wave

RATE = 16000


def _write(path, samples):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        frames = bytearray()
        for s in samples:
            v = int(max(-1.0, min(1.0, s)) * 32767)
            frames += struct.pack("<h", v)
        w.writeframes(bytes(frames))
    print("wrote", path, len(samples), "samples")


def _env(i, n, attack=0.01, release=0.3):
    """简单包络，避免爆音（喇叭小，峰值别超过 -9dBFS）。"""
    t = i / float(n)
    a = min(1.0, (t / attack)) if attack > 0 else 1.0
    r = 1.0
    if t > 1.0 - release:
        r = (1.0 - t) / release
    return a * r


def tone(freq, dur, vol=0.3, kind="sine", attack=0.01, release=0.4, sweep=0.0):
    """tone(freq, dur, ...)：sweep 为终止频率，做滑音。"""
    n = int(RATE * dur)
    out = []
    phase = 0.0
    for i in range(n):
        f = freq + (sweep - freq) * (i / float(max(1, n - 1)))
        phase += 2 * math.pi * f / RATE
        if kind == "square":
            v = 1.0 if math.sin(phase) >= 0 else -1.0
        elif kind == "tri":
            v = 2.0 / math.pi * math.asin(max(-1.0, min(1.0, math.sin(phase))))
        else:
            v = math.sin(phase)
        out.append(v * vol * _env(i, n, attack, release))
    return out


def seq(parts):
    """把 (delay_s, samples) 拼起来。"""
    out = []
    for delay, s in parts:
        out += [0.0] * int(RATE * delay)
        out += s
    return out


def build():
    out = {}
    # 收集星星：清脆的双音"叮"
    out["star"] = seq([
        (0.00, tone(1318, 0.07, 0.26, "tri", 0.005, 0.5)),
        (0.05, tone(1760, 0.12, 0.26, "tri", 0.005, 0.6)),
    ])
    # 撞墙：很轻的闷响（会被下一次播放打断，所以很短）
    out["bump"] = tone(200, 0.05, 0.20, "square", 0.005, 0.8, sweep=140)
    # 掉洞：下滑的"呜"
    out["hole"] = tone(520, 0.35, 0.28, "square", 0.005, 0.55, sweep=110)
    # 碰到机关/地刺：急促的"哔"
    out["spike"] = seq([
        (0.00, tone(880, 0.06, 0.26, "square", 0.005, 0.6)),
        (0.07, tone(660, 0.06, 0.26, "square", 0.005, 0.6)),
        (0.14, tone(440, 0.16, 0.28, "square", 0.005, 0.6)),
    ])
    # 过关：上行琶音
    out["win"] = seq([
        (0.00, tone(523, 0.12, 0.26, "tri", 0.01, 0.5)),
        (0.00, tone(659, 0.12, 0.26, "tri", 0.01, 0.5)),
        (0.00, tone(784, 0.12, 0.26, "tri", 0.01, 0.5)),
        (0.00, tone(1047, 0.26, 0.28, "tri", 0.01, 0.5)),
    ])
    # UI 点击
    out["click"] = tone(1400, 0.05, 0.26, "tri", 0.005, 0.6)
    return out


def check(path):
    ok = True
    try:
        with wave.open(path, "rb") as w:
            info = (w.getnchannels(), w.getsampwidth(), w.getframerate())
        good = info == (1, 2, RATE)
        ok = ok and good
        print("%-40s %s %s" % (os.path.basename(path), info,
                                "OK" if good else "BAD(需要 1ch/2byte/16k)"))
    except Exception as e:
        ok = False
        print("%-40s 读取失败 %s" % (os.path.basename(path), e))
    return ok


def main():
    here = os.path.dirname(os.path.abspath(__file__))
    sound_dir = os.path.join(here, "..", "assets", "sound")
    if "--check" in sys.argv:
        allok = True
        for f in sorted(os.listdir(sound_dir)) if os.path.isdir(sound_dir) else []:
            if f.endswith(".wav"):
                allok = check(os.path.join(sound_dir, f)) and allok
        print("all ok" if allok else "has bad files")
        return
    for name, samples in build().items():
        _write(os.path.join(sound_dir, name + ".wav"), samples)


if __name__ == "__main__":
    main()
