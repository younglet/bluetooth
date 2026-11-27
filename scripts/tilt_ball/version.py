"""version.py —— 本互动的版本信息（设备端和仓库都放这个文件）。

**版本号放这个文件里，不放文件名**，理由：
  * BLE 下发只接受「平铺的 .py 文件名」（带路径会被固件拒掉，result=2），
    文件名一变，下发和 EXEC 的名字都要跟着变
  * EXEC 是按名字跑的，文件名必须稳定
  * 一个文件能同时记 VERSION / SCRIPT_ID / BUILD 等多个字段
  * import 名字恒定（import version），跨版本不会崩

改版本号只改这里，网页会读它来判断设备上的是不是最新版。
"""

VERSION = "1.3.1"
SCRIPT_ID = "tilt_ball"
BUILD = 1
