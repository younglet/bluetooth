"""ble_probe.py —— 蓝牙自检小工具（USB 连上设备后跑）。

    mpremote connect COMxx run em/ble_probe.py

打印这台设备的**真实广播名**、蓝牙开关状态、有没有 PC 连着，
顺便把蓝牙打开（不打开的话网页根本扫不到）。

排查思路：
  * 网页扫不到设备 -> 先跑这个工具打开广播
  * 网页连上了但收不到数据 -> 看「PC 是否已连接」是不是 True
  * 设备被脚本占住（不再广播）-> 跑一次「关广播再开广播」把它踢出来
"""

import time


def main():
    try:
        import em_ble as ble
    except ImportError:
        print("这个脚本要在设备上跑（mpremote run em/ble_probe.py）")
        return

    try:
        print("广播名 name    :", ble.device_name())
    except Exception as e:
        print("读名字失败:", e)

    try:
        print("开关 enabled   :", ble.is_enabled())
    except Exception as e:
        print("读开关失败:", e)

    try:
        ble.enable(True)
        time.sleep_ms(300)
        print("已请求打开广播, enabled =", ble.is_enabled())
    except Exception as e:
        print("打开广播失败:", e)

    try:
        print("PC 是否已连接  :", ble.is_connected())
    except Exception as e:
        print("读连接状态失败:", e)

    print("---- 排查 ----")
    print("1) 网页点「连接设备」，浏览器弹框里选这个名字的设备")
    print("2) 还是连不上 -> USB 复位：mpremote connect COMxx soft-reset")
    print("3) 设备被脚本占住不再广播 -> 重启蓝牙：")
    print("   mpremote connect COMxx exec \"import em_ble as b,time;"
          "b.enable(False);time.sleep_ms(700);b.enable(True)\"")


main()
