"""音效：文件不存在就自动静音，绝不影响游戏运行。

设备上音效在 SD 卡：/sd/gravityball/sound/*.wav（16k/单声道/16bit）。
本游戏全部用矢量绘图，不读 SD 图片，所以播音和画图不会打架
（skill 里的"音频与图片同时读 SD 会 panic"在这里不成立）。
"""

try:
    import em_audio as audio
except Exception:
    audio = None

SOUND_DIR = "/sd/gravityball/sound/"
SOUND_FILES = {
    "star": "star.wav",
    "bump": "bump.wav",
    "hole": "hole.wav",
    "spike": "spike.wav",
    "win": "win.wav",
    "click": "click.wav",
}

VOLUME = 70


class Sound(object):
    def __init__(self, volume=VOLUME):
        self.enabled = False
        self.have = {}
        if audio is None:
            return
        try:
            import os
            for k, fn in SOUND_FILES.items():
                try:
                    os.stat(SOUND_DIR + fn)
                    self.have[k] = True
                except Exception:
                    self.have[k] = False
            if any(self.have.values()):
                try:
                    audio.set_volume(volume)
                except Exception:
                    pass
                self.enabled = True
        except Exception:
            self.enabled = False

    def play(self, name):
        if not self.enabled or not self.have.get(name):
            return
        try:
            audio.play_wav(SOUND_DIR + SOUND_FILES[name])
        except Exception:
            pass
