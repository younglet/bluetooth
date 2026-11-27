"""version.py —— 公共模块（common/ble_io.py）的版本信息。

**唯一真相源**：网页的 check_and_run 会读这个文件的 VERSION，
和设备上 /sd/script/common/version.py 比对，不一致就通过 BLE 重新安装
common/ble_io.py —— 所以公共模块改了只要改这里的版本号。

设备上的位置：/sd/script/common/version.py
"""

VERSION = "1.0.0"
SCRIPT_ID = "common"
BUILD = 1
