"""最高分保存：写到内部 flash 的 /gravityball_hi.txt。

为什么放内部 flash 而不是 SD：skill 里记着"运行中往 SD 写文件会损坏文件系统"，
而内部 flash 的小文件写入很安全，且刷固件不丢。
"""

PATH = "/gravityball_hi.txt"


def load():
    try:
        with open(PATH) as f:
            return int(f.read().strip() or 0)
    except Exception:
        return 0


def save(score):
    """返回 True 表示写了新纪录。"""
    try:
        old = load()
        if score <= old:
            return False
        with open(PATH, "w") as f:
            f.write(str(int(score)))
        return True
    except Exception:
        return False
