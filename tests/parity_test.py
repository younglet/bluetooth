"""物理一致性测试：把同一条输入序列喂给 Python 版 scene.Game 和 JS 版 GB.Game，
逐帧比较小球坐标（误差 < 0.01px 才算一致）。

    python tests/parity_test.py        # 打印 Python 轨迹 JSON
    node  tests/parity_test.js         # 打印 JS 轨迹 JSON
    python tests/parity_test.py --cmp  # 自动调用 node 对比
"""
import json
import math
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "legacy", "gravityball", "src"))

from gravityball_app import levels, scene  # noqa: E402

STEPS = 900
DT = 1.0 / 60.0


def input_seq():
    """固定的倾斜输入：绕圈 + 突变，保证覆盖撞墙/洞/冰面等分支。"""
    out = []
    for i in range(STEPS):
        t = i * DT
        gx = 700.0 * math.sin(t * 1.7) + (900.0 if i % 137 == 0 else 0.0)
        gy = 520.0 * math.cos(t * 1.1)
        out.append((DT, gx, gy))
    return out


def run_python(level_idx=3):
    game = scene.Game(levels.LEVELS[level_idx])
    traj = []
    for (dt, gx, gy) in input_seq():
        game.step(dt, gx, gy)
        traj.append([round(game.x, 4), round(game.y, 4), game.state,
                     game.stars_left])
    return traj


def main():
    if "--cmp" in sys.argv:
        py = json.dumps(run_python())
        js = subprocess.check_output(
            ["node", os.path.join(HERE, "parity_test.js")]).decode("utf-8")
        a = json.loads(py)
        b = json.loads(js)
        assert len(a) == len(b), "长度不一致: %d vs %d" % (len(a), len(b))
        worst = 0.0
        bad = 0
        for i, (p, q) in enumerate(zip(a, b)):
            d = max(abs(p[0] - q[0]), abs(p[1] - q[1]))
            worst = max(worst, d)
            if p[2] != q[2] or p[3] != q[3]:
                bad += 1
        print("frames=%d  max_coord_diff=%.6f px  state_mismatch=%d" %
              (len(a), worst, bad))
        print("PASS" if (worst < 0.01 and bad == 0) else "FAIL")
        return 0 if (worst < 0.01 and bad == 0) else 1

    print(json.dumps(run_python()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
