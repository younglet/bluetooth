#!/usr/bin/env python3
"""srun_test.py —— 启动器（scripts/srun.py）的回归测试（PC 上跑，不用设备）。

把 srun.py 里的路径常量改到临时目录，然后逐条验证它的行为：

  1. install <id>   把中转文件装进 <sd>/<id>/，并且**根目录不留任何中转文件**
  2. run <id>       真的把 /sd/script/<id>/main.py 跑起来
  3. check          扫出各互动的版本，并发一帧 CHECK 协议
  4. install_common 装公共模块
  5. clean          清掉根目录里的中转残留（用户自己的脚本不受影响）
  6. 各种边界：缺文件、未知命令、空命令

    python tests/srun_test.py
"""

import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT_DIR = os.path.dirname(HERE)
SRUN = os.path.join(ROOT_DIR, 'scripts', 'srun.py')

try:
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
except Exception:
    pass

pass_n = 0
fail_n = 0


def check(name, cond, extra=''):
    global pass_n, fail_n
    if cond:
        pass_n += 1
        print('  OK   ' + name)
    else:
        fail_n += 1
        print('  FAIL ' + name + ('  <- ' + str(extra) if extra else ''))


class Fake(object):
    """一台假设备：flash 根目录 + SD 卡。"""

    def __init__(self):
        self.base = tempfile.mkdtemp(prefix='srun_test_')
        self.root = os.path.join(self.base, 'flash')
        self.sd = os.path.join(self.base, 'sd', 'script')
        os.makedirs(self.root)
        os.makedirs(os.path.join(self.sd, 'common'))
        # 启动器自己的副本（路径改成临时目录）
        src = open(SRUN, encoding='utf-8').read()
        src = src.replace("ROOT = '/'", "ROOT = %r" % self.root)
        src = src.replace("SD = '/sd/script'", "SD = %r" % self.sd)
        self.srun = os.path.join(self.base, 'srun.py')
        with open(self.srun, 'w', encoding='utf-8') as f:
            f.write(src)
        # 假的 em_ble（check 命令要靠它把 CHECK 帧发出去）
        self.pkt = os.path.join(self.base, 'pkt.bin')
        with open(os.path.join(self.base, 'em_ble.py'), 'w', encoding='utf-8') as f:
            f.write(
                "def pc_trs(data):\n"
                "    f = open(%r, 'ab')\n"
                "    f.write(data)\n"
                "    f.close()\n" % self.pkt)

    def root_files(self):
        return sorted(os.listdir(self.root))

    def sd_files(self, sub=''):
        p = os.path.join(self.sd, sub) if sub else self.sd
        try:
            return sorted(os.listdir(p))
        except OSError:
            return []

    def put(self, name, content):
        with open(os.path.join(self.root, name), 'w', encoding='utf-8') as f:
            f.write(content)

    def run(self, cmd):
        """写 _cmd.py 然后跑一次启动器，返回 (stdout, stderr)。"""
        self.put('_cmd.py', cmd)
        env = dict(os.environ)
        env['PYTHONPATH'] = self.base
        env['PYTHONIOENCODING'] = 'utf-8'
        p = subprocess.run([sys.executable, self.srun], capture_output=True,
                           env=env, cwd=self.base)
        return p.stdout.decode('utf-8', 'replace'), p.stderr.decode('utf-8', 'replace')

    def cleanup(self):
        shutil.rmtree(self.base, ignore_errors=True)


def main():
    d = Fake()
    try:
        # 用户自己放在根目录的脚本 —— 启动器不许碰
        d.put('my_own_script.py', "print('hello from user script')\n")

        # ---- 1. install ----
        d.put('_x_demo.py', "print('demo main running')\n")
        d.put('_x_demo_version.py', 'VERSION = "2.3.4"\n')
        d.put('_x_common_ble_io.py', "# ble_io\n")
        d.put('_x_common_version.py', 'VERSION = "1.0.0"\n')
        out, err = d.run('install demo')
        check('install 装了 main.py', 'main.py' in d.sd_files('demo'), d.sd_files('demo'))
        check('install 装了 version.py', 'version.py' in d.sd_files('demo'), d.sd_files('demo'))
        check('install 装了公共模块', 'ble_io.py' in d.sd_files('common'), d.sd_files('common'))
        check('根目录没有中转残留',
              not [f for f in d.root_files() if f.startswith('_x_')], d.root_files())
        check('根目录没有 _cmd.py 残留', '_cmd.py' not in d.root_files(), d.root_files())
        check('根目录保留用户自己的脚本', 'my_own_script.py' in d.root_files(), d.root_files())
        check('install 输出了搬运日志', '->' in out, out)

        # ---- 2. run ----
        out, err = d.run('run demo')
        check('run 真的执行了 main.py', 'demo main running' in out, out + err)
        check('run 之后根目录仍然干净',
              not [f for f in d.root_files() if f.startswith('_x_')], d.root_files())

        # ---- 3. check ----
        if os.path.exists(d.pkt):
            os.remove(d.pkt)
        out, err = d.run('check')
        check('check 打印了版本清单', 'demo=2.3.4' in out, out + err)
        raw = open(d.pkt, 'rb').read() if os.path.exists(d.pkt) else b''
        check('check 发了一帧 CHECK 协议', len(raw) > 6 and raw[0] == 0xAA and raw[1] == 0x55,
              raw[:16])
        check('CHECK 帧 type=3', len(raw) > 3 and raw[3] == 3, raw[:16])
        if len(raw) > 5:
            n = raw[4]
            text = raw[5:5 + n].decode('utf-8', 'replace')
            check('CHECK 内容含 demo 和 common',
                  'demo=2.3.4' in text and 'common=1.0.0' in text, text)
            check('CHECK 内容含启动器版本', 'srun=' in text, text)
            crc = sum(raw[:5 + n]) & 0xFF
            check('CHECK crc8 正确', raw[5 + n] == crc, (raw[5 + n], crc))

        # ---- 4. install_common ----
        d.put('_x_common_ble_io.py', "# ble_io v2\n")
        d.put('_x_common_version.py', 'VERSION = "1.1.0"\n')
        out, err = d.run('install_common')
        check('install_common 装了公共模块',
              'ble_io.py' in d.sd_files('common'), d.sd_files('common'))
        check('install_common 后根目录干净',
              not [f for f in d.root_files() if f.startswith('_x_')], d.root_files())

        # ---- 5. clean ----
        d.put('_x_junk.py', "print('junk')\n")
        d.put('_x_junk2.py', "print('junk2')\n")
        out, err = d.run('clean')
        check('clean 清掉了中转残留',
              not [f for f in d.root_files() if f.startswith('_x_')], d.root_files())
        check('clean 没动用户脚本', 'my_own_script.py' in d.root_files(), d.root_files())

        # ---- 6. 边界 ----
        out, err = d.run('install nosuch')
        check('装不存在的 id 会报错', '找不到中转文件' in out, out + err)
        out, err = d.run('run nosuch')
        check('跑不存在的 id 会报错', '找不到' in out, out + err)
        out, err = d.run('frobnicate')
        check('未知命令有提示', '不认识的命令' in out, out + err)
        out, err = d.run('')
        check('空命令有提示', '没有命令' in out, out + err)
        out, err = d.run('root')
        check('root 打印根目录', 'flash 根目录' in out, out + err)
        out, err = d.run('ls')
        check('ls 打印 /sd/script 树', 'demo' in out, out + err)

        # ---- 7. 老格式兼容 ----
        d.put('legacy.py', "print('legacy main')\n")
        d.put('legacy_version.py', 'VERSION = "0.9.0"\n')
        out, err = d.run('install legacy')
        check('老格式中转文件也能装', 'main.py' in d.sd_files('legacy'), d.sd_files('legacy'))
        check('老格式装完根目录也干净',
              not [f for f in d.root_files() if f.startswith('_x_')], d.root_files())

    finally:
        d.cleanup()

    print('\npass=%d  fail=%d' % (pass_n, fail_n))
    return 0 if fail_n == 0 else 1


if __name__ == '__main__':
    sys.exit(main())
