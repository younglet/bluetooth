# EM 网页互动框架

EM 控制器（ESP32-S3）与浏览器之间的互动框架。

> **一句话范式**
>
> **一个网页互动 = 一个网页 + 一个设备脚本 + 一套通讯协议。**
> 网页负责画面与交互，设备负责感知与硬件，两边用一条自定义协议说话。

本仓库既是**这套框架的参考实现**，也是它的**第一个案例**（重力小球）。
下面第 1~4 章讲**框架**（做新项目时直接复用），第 5~7 章讲**本案例**（看它怎么用框架）。

---

# 第一部分 · 框架

## 1. 框架长什么样

```
        ┌─────────────────────────── 浏览器 ───────────────────────────┐
        │                                                              │
        │  web/index.html   页面（只有按钮 + 画布 + CONFIG）            │
        │  web/app.js       ★ 控制器：连接/发送/运行/check_and_run      │
        │  web/transport.js ★ 传输层：BLE NUS + Com-B 帧                │
        │  web/protocol.js  ★ 协议层：帧信封 + 拆包器 + CHECK 帧        │
        │  web/protocols/<x>.js  ○ 本互动的业务协议                     │
        │  web/views/<y>.js      ○ 本互动的画面                         │
        └──────────────────────────────┬───────────────────────────────┘
                                       │ BLE（NUS）
                                       │ 业务帧：AA 55 | ver | type | … | crc8
        ┌──────────────────────────────┴───────────────────────────────┐
        │  设备 flash 根 /srun.py    ★ 唯一个入口（启动器，固定文件名）   │
        │  /sd/script/<id>/main.py       ○ 本互动的设备主程序           │
        │  /sd/script/<id>/version.py    ○ 版本号（唯一真相源）         │
        │  /sd/script/common/*.py        ★ 公共模块（BLE 收发/组帧）    │
        └──────────────────────────────────────────────────────────────┘

                        ┌──────────────────────────────────────────────┐
                        │  EM 控制器                                   │
                        └──────────────────────────────────────────────┘
```

  根目录永远只有 `srun.py` 一个文件，不随互动数量增长；所有代码藏在 `/sd/script/` 里。
  **而且它不用 USB 预装** —— 网页发现设备上没有它时，会自己通过 BLE 装上去（见 4.6）。

★ = 框架的一部分，做新项目**直接复用，不要改**
○ = 每个互动**自己写**（复制模板改）

## 2. 复用 vs 自定义

### 2.1 必须复用的（框架）

| 文件 | 作用 | 为什么不用改 |
|---|---|---|
| `web/transport.js` | BLE NUS 连接、Com-B 帧构造/解析、脚本下发帧 | 是固件协议，和业务无关 |
| `web/protocol.js` | 帧信封（`AA 55 \| ver \| type \| … \| crc8`）、通用拆包器、**CHECK 帧**（版本检查） | 所有互动共用同一套信封，CHECK 是框架能力 |
| `web/app.js` | 三个动作 + `check_and_run` 全流程 | 交互流程是固定的 |
| `scripts/common/ble_io.py` | 设备端 BLE 发送、TILT 组帧、版本读取 | 设备端公共能力（BLE 自动装，不用 USB 同步） |
| `scripts/srun.py` | **根目录启动器**：读 `_cmd.py` 命令，跑/装 `/sd/script/<id>/` 的代码，顺手清根目录 | 把「根目录只能放平铺文件」这个固件限制封在一个文件里 |
| `scripts/check.py` | 版本探针（**调试用**，USB 跑一下看设备上各互动的版本） | 版本检查已经内建在启动器里 |
| `tools/ble_check_run.py` | PC 侧复刻 `check_and_run`（调试用） | 同上 |
| `tools/sync.py` | USB 一键推框架文件（比 BLE 快） | 装机工具 |

### 2.2 每个互动自定义的（案例）

| 文件 | 你需要做什么 |
|---|---|
| `web/protocols/<x>.js` | 定义你自己的帧类型（type 1..15，type 3 是框架保留的 CHECK） |
| `web/views/<y>.js` | 写 `window.view = { onFrame, update, draw }` |
| `web/index.html` 的 `CONFIG` | 填 `id`（互动名）和 `protocol`（协议名） |
| `scripts/<id>/main.py` | 设备端主程序：采样、按你的协议发帧、画自己的屏幕 |
| `scripts/<id>/version.py` | 版本号（`VERSION`）—— **唯一真相源** |

## 3. 网页上的四个动作

| 动作 | 蓝牙上发生了什么 |
|---|---|
| **连接** | `requestDevice()` 选设备 → GATT connect → 订阅 NUS notify（**搜索和连接是一个动作**） |
| **发送** | 上传 `main.py`/`version.py`/`common` 到根目录中转（`_x_*`）→ 写 `_cmd.py`=`install <id>` → EXEC `srun.py` → 启动器搬进 `/sd/script/` 并删中转 |
| **运行** | 写 `_cmd.py`=`run <id>` → EXEC `srun.py` → 启动器跑 `/sd/script/<id>/main.py` → **等业务帧确认真的跑起来了** |
| **check_and_run** | ①`check` 查设备版本 → ②和本地 `version.py` 比 → ③不一致才 `install` → ④`run` |

> 设备根目录没有 `srun.py` 时，网页会先自己把它装上去再继续（**自举**，不用 USB）。

`check_and_run` 是**推荐的一键入口**，状态信息全程显示在顶部状态栏：

```
① 检查：设备上有 tilt_ball
② 版本：设备 1.2.0 ≠ 本地 1.3.1，需要更新
③ 传输：安装 tilt_ball 1.3.1 …
④ 运行：tilt_ball …
✓ 完成：tilt_ball v1.3.1 已运行
```

## 4. 协议分层

### 4.1 信封（框架，固定）

所有业务帧共用一个信封，所以一条字节流里能安全地混多种帧：

```
AA 55 | ver | type | … payload … | crc8(=前面所有字节和 & 0xFF)
└─帧头─┘              └── 各协议自己定义 ──┘
```

**type 分配约定**：

| type | 归属 |
|---|---|
| `0x03` | **框架保留**：CHECK 帧（版本检查），由 `protocol.js` 直接解析 |
| `0x01` ~ `0x0F` | 各互动协议自定义 |

### 4.2 业务协议（每个互动自己定义）

在 `web/protocols/<x>.js` 里注册，**只描述 type 和字节布局**：

```js
Proto.createProtocol('my_proto', {
  1: {                                   // type = 1
    length: () => 8,                     // 整帧长度（含信封和 crc）
    parse: (buf, off) => ({
      kind: 'my-frame',
      value: (buf[off + 4] << 8) | buf[off + 5],
    }),
  },
});
```

网页侧：

```js
const parser = Proto.createParser(onFrame, ['my_proto']);
parser.push(bytes);   // 任意字节流：拆包、校验、分发全在里面
```

`onFrame(frame)` 会把 CHECK 帧也回调给你（`frame.kind === 'check'`），
但 `app.js` 已经处理好了版本检查，`view` 不会收到它。

### 4.3 传输层（框架，固定）

BLE NUS：服务 `6e400001-…` / 写 `…002` / 通知 `…003`。

Com-B 帧（真机逐字节验证）：

```
AE B0 | len(u16 BE, 含全帧) | 0A/01 | session(u8) | cmd(u16 BE) | payload… | crc16(u16 BE)
```

* `crc16` = 反射式 CRC-16，poly `0x8005`，init `0xFFFF`，xorout 0，**大端**。
* `cmd = 0x80D3` 是脚本通道：

```
BEGIN : 01 | session | size(u32 BE) | crc32(BE) | nameLen | name
DATA  : 02 | session | fragIndex(u16 BE) | data…
END   : 03 | session
EXEC  : 05 | nameLen | name
STOP  : 06 | ABORT : 04 | session
```

### 4.4 设备文件布局：为什么需要启动器

固件的三条硬约束（都是实测的）：

| 约束 | 后果 |
|---|---|
| EXEC 按名字跑脚本，**只认 flash 根目录的平铺 `.py`** | `/sd/script/x/main.py`、`tilt_ball/main.py`、`sd/...` 全是 `result=2` |
| BLE 上传**只接受平铺的 `.py` 文件名** | 带路径直接 `result=2`，写不进子目录 |
| 没有「网页 → 设备」的下行数据通道 | 版本只能靠设备端脚本主动上报 |

所以「网页直接 EXEC 到 `/sd/script/<id>/` 里的代码」做不到。做法是**根目录只放一个启动器**：

```
flash 根  /srun.py              ← 唯一固定入口（框架文件，永不随项目增加）
          /_cmd.py              ← 瞬时命令文件（启动器读完立刻删）
          /_x_*.py              ← 瞬时中转（install 时存在几秒，装完立刻删）

/sd/script/
   ├─ common/ble_io.py          ← 公共模块
   ├─ common/version.py         ← 公共模块版本号
   └─ <id>/
        ├─ main.py              ← 互动主程序
        └─ version.py           ← 版本号（唯一真相源）
```

中转文件一律用 `_x_` 前缀（`_x_<id>.py`、`_x_<id>_version.py`、`_x_common_ble_io.py`…），
这样启动器能安全地只清自己的东西 —— **用户自己放在根目录的脚本不会被误删**。

一次「发送 + 运行」的实际动作：

```
① BLE 上传  main.py    -> /_x_<id>.py             （中转）
② BLE 上传  version.py -> /_x_<id>_version.py     （中转）
③ BLE 上传  "_cmd.py" = "install <id>"
④ EXEC /srun.py
      启动器: /_x_<id>.py         -> /sd/script/<id>/main.py     （删中转）
              /_x_<id>_version.py -> /sd/script/<id>/version.py  （删中转）
⑤ BLE 上传  "_cmd.py" = "run <id>"
⑥ EXEC /srun.py
      启动器: exec /sd/script/<id>/main.py
```

这样：
* **根目录不会随互动数量增长**，永远只有 `srun.py`（+ 瞬间的中转文件）
* 所有互动代码都在 `/sd/script/<id>/`，一个项目一个目录
* `version.py` 也能靠 BLE 更新，版本闭环成立

### 4.5 启动器的命令

| 命令 | 干什么 |
|---|---|
| `run <id>` | 跑 `/sd/script/<id>/main.py` |
| `install <id>` | 把根目录的中转文件装进 `/sd/script/<id>/`（只装不跑） |
| `install_common` | 只装公共模块 `/sd/script/common/` |
| `check` | 扫 `/sd/script/*/version.py`，用 CHECK 帧回报版本 |
| `clean` | 清掉根目录里的 `_x_*` 中转残留 |
| `ls` / `root` | 打印 `/sd/script` 树 / flash 根目录（排查用） |
| `version` | 打印启动器自己的版本 |

**根目录永远干净**：启动器**每次跑完都会扫一遍根目录**，把所有 `_x_*` 删掉
（就算传输中途断掉也不会攒下垃圾）。所以根目录里除了 `srun.py` 和用户自己的脚本，
什么都不该有。

### 4.6 版本怎么闭环

```
scripts/<id>/version.py     ← 唯一真相源（人改这里）
        │  BLE 上传（check_and_run 的第 ③ 步，走启动器 install）
        ▼
/sd/script/<id>/version.py  ← 设备上的实际版本
        │  启动器 check 命令扫描读取
        ▼
网页 CHECK 帧 → 版本比对
```

改版本号的完整流程：

```bash
# 1. 改 scripts/<id>/version.py 里的 VERSION
# 2. 网页点 check_and_run —— 会自动检测到版本不同 -> install -> run
```

公共模块也一样闭环：`scripts/common/version.py` 是它的唯一真相源，
设备上的 `/sd/script/common/version.py` 不一致时网页会重新装 `common/ble_io.py`。

所以 **除了启动器 `srun.py`，所有框架文件都能用 BLE 装**（不用 USB 同步）。
嫌 BLE 慢的话可以 USB 一把推：

```bash
python tools/sync.py --port COM41
# 等价于：
#   mpremote connect COM41 fs cp scripts/srun.py              :/srun.py
#   mpremote connect COM41 fs cp scripts/common/ble_io.py     :/sd/script/common/ble_io.py
#   mpremote connect COM41 fs cp scripts/common/version.py    :/sd/script/common/version.py
```

### 4.7 自举：不用 USB 也能用（换台同型号设备照样行）

设备上的 EXEC 按名字跑脚本，**根目录没有 `srun.py` 就什么都干不了**。
但网页能自己解决：

```
① EXEC srun.py  -> 固件回 result=2（文件不存在）
② 网页直接把 scripts/srun.py 用 BLE 传到根目录（就叫 srun.py）
③ 重新 EXEC srun.py -> 正常
```

而且不只看“有没有”，还看**版本对不对**（同型号设备刷过旧固件的情况）：

| 现象 | 网页的判断 | 动作 |
|---|---|---|
| EXEC `result=2` | 根目录没有启动器 | 装一份新的 |
| 收不到 CHECK 帧 | 启动器太老，不认识 `check` | 装一份新的 |
| CHECK 里 `srun=` 版本 ≠ 本地 | 启动器该升级了 | 装一份新的 |

所以 **新设备 / 换设备 / 旧固件都不需要 USB**：接上蓝牙 → 开网页 → 点 check_and_run，
网页会把启动器、公共模块、互动脚本全装好。（`tools/sync.py` 只是“第一次装机更快”的可选工具。）

> 同型号设备多台时，网页的设备名过滤是 `whalesbot` 前缀，选信号最强的那个即可；
> 状态栏会显示连的是哪台，选错了能一眼看出来。

## 5. 做一个新互动：五步

```bash
# 1. 复制模板
cp -r scripts/tilt_ball scripts/my_thing      # 改 main.py / version.py
cp web/protocols/tilt_v1.js web/protocols/my_proto.js
cp web/views/ball.js web/views/my_view.js
```

2. **写协议** `web/protocols/my_proto.js`：`Proto.createProtocol('my_proto', {...})`
3. **写画面** `web/views/my_view.js`：`window.view = { onFrame, update, draw }`
4. **改 CONFIG**（`web/index.html`）：

```html
<script>
window.CONFIG = {
  id:       'my_thing',       // 设备 /sd/script/my_thing/
  protocol: 'my_proto',       // web/protocols/ 里注册的协议名
};
</script>
```

5. **实测**：

```bash
python tools/ble_check_run.py --id my_thing   # 或网页点 check_and_run
```

### 设备端脚本的两个硬约束

* **PC 断连 8 秒自动退出**（`EXIT_AFTER`）：否则设备被占住，网页没法下发新脚本。
* **开机 15 秒没人连接也退出**（`BOOT_GRACE`）：方便网页下发新程序。

---

# 第二部分 · 本案例（重力小球）

## 6. 这个案例怎么用框架

| 层 | 文件 | 内容 |
|---|---|---|
| 协议【案例】 | `web/protocols/tilt_v1.js` | type 1 = TILT 数据帧（15B），type 2 = STATUS 状态帧（10B） |
| 画面【案例】 | `web/views/ball.js` | 把倾斜当重力，驱动 Canvas 里的小球 |
| 物理【案例】 | `web/gravity.js` | 关卡/碰撞，纯逻辑，Node 里也能跑 |
| 设备【案例】 | `scripts/tilt_ball/main.py` | 读 IMU，按 TILT v1 发帧；屏幕只画水平仪 |
| 版本【案例】 | `scripts/tilt_ball/version.py` | `VERSION = "1.3.1"` |

**TILT v1 协议**（`type = 1`，15 字节）：

| 偏移 | 字段 | 说明 |
|---|---|---|
| 0 | `AA 55` | 帧头 |
| 2 | `ver` | 1 |
| 3 | `type` | 1 |
| 4 | `seq` | 递增序号 |
| 5 | `flags` | bit0 已校准 / bit1 屏幕朝下 |
| 6 | `gx` i16 | 倾斜 x（×10000），> 0 = 球往右 |
| 8 | `gy` i16 | 倾斜 y（×10000），> 0 = 球往下 |
| 10 | `ax` i16 | 原始加速度 x（×100） |
| 12 | `ay` i16 | 原始加速度 y（×100） |
| 14 | `crc8` | 和校验 |

## 7. 跑起来

```bash
# 起本地服务器（Web Bluetooth 需要 localhost / https）
python tools/serve.py            # 不发缓存，浏览器不会拿到旧的 app.js
# 或者：python -m http.server 8080
```

浏览器打开 **http://localhost:8080/web/**（Chrome / Edge）：

1. **连接设备** → 弹框里选 `whalesbot_XXXXXX` → 自动连上
2. **check_and_run** → 检查 → 比对版本 → 传输 → 运行（一次性做完）
   （新设备第一次跑会自动把启动器 `srun.py` 装上，不用先跑 mpremote）
3. 控制器**平放桌面**自动校准 → 抬起一边，小球朝低处滚
4. 收集 ★ 进绿色终点；掉洞/碰红机关/地刺 = 失败，1.2 秒自动重开

没有设备也能玩：方向键 = 倾斜。

---

## 8. 蓝牙传输速度（实测）

设备 <-> 网页的脚本下发速度（CHUNK=60 字节，每片间隔 40ms）：

| 数据量 | 耗时 | 速率 |
|---|---|---|
| 2 KB | ≈ 3.9 秒 | ≈ 530 B/s |
| **1 KB** | **≈ 1.9 秒** | 500 B/s 左右 |

> **经验值：1KB 大约需要 2 秒。**

Web Bluetooth 单次写 60 字节、中间 sleep 40ms 是实测定下来的上限：
分片 ≥120 字节会中途丢包（后续全 `result=5`），间隔 <40ms 也会丢。

网页的进度提示按实测速率换算剩余时间（`estimateSec`）。

> 实际影响：`scripts/tilt_ball/main.py` 有 13 KB，一次传输 ≈ **27 秒**。
> 所以框架默认**只在版本不一致时才重传**（`check_and_run` 的第 ② 步），
> 版本没变就是 0 秒。想再快一点可以先用 USB 推：`python tools/sync.py --port COMxx --install tilt_ball`。

## 9. 目录

```
bluetooth/
├─ web/                        【框架 + 案例】
│  ├─ index.html               页面（按钮 + 画布 + CONFIG）
│  ├─ app.js            ★ 控制器：连接/发送/运行/check_and_run
│  ├─ transport.js      ★ 传输层：BLE NUS + Com-B
│  ├─ protocol.js       ★ 协议层：信封 + 拆包器 + CHECK 帧
│  ├─ protocols/
│  │  └─ tilt_v1.js     ○ 本案例协议
│  ├─ views/
│  │  └─ ball.js        ○ 本案例画面
│  └─ gravity.js        ○ 本案例物理（纯逻辑）
├─ scripts/
│  ├─ common/
│  │  ├─ ble_io.py      ★ 设备端公共模块（BLE 收发 + 组帧 + 版本）
│  │  └─ version.py     ★ 公共模块版本号（BLE 自动安装的判据）
│  ├─ check.py          ○ 版本探针（调试用，USB 跑）
│  ├─ manifest.json     互动清单
│  ├─ _template.py      设备端脚本模板
│  ├─ srun.py           ★ 根目录启动器（设备 flash 根 /srun.py）
│  ├─ tilt_ball/        ○ 案例：main.py / version.py
│  └─ tilt_log/         ○ 案例：另一种互动形态（多发状态帧）
├─ tools/
│  ├─ ble_check_run.py  ★ 复刻网页 check_and_run（PC 调试）
│  ├─ sync.py             USB 一键推框架文件（可选，比 BLE 快）
│  ├─ serve.py            本地服务器（不发缓存）
│  └─ ble_capture.py      抓包 -> build/bt_capture.bin
├─ em/
│  ├─ bt_tilt.py          早期单文件遥控（USB 直跑，仍可用）
│  ├─ ble_probe.py        蓝牙自检：打印广播名 / 开关广播
│  └─ run_device.py       本地启动器
├─ tests/
│  ├─ tilt_protocol_test.js  协议往返 / 拆包 / CHECK 帧 / Com-B 帧构造
│  ├─ em_protocol_test.py    设备端组帧 vs 网页端解析，逐字节一致
│  ├─ page_smoke_test.js     页面冒烟（120 帧）
│  ├─ page_flow_test.js      端到端（假 BLE 设备跑真实 app.js）
│  ├─ srun_test.py           启动器回归测试（PC 上跑，验根目录保持干净）
│  ├─ parse_capture.js       解析真机抓包
│  └─ parity_test.py/.js     JS 物理 vs Python 物理
├─ build/                生成物（抓包等）
├─ legacy/                 老项目（参考，不再维护）
└─ README.md
```

## 10. 自测

```bash
node   tests/tilt_protocol_test.js   # 协议 + CHECK 帧 + Com-B 帧构造
python tests/em_protocol_test.py     # 设备端 vs 网页端逐字节一致
node   tests/page_smoke_test.js      # 页面冒烟
node   tests/page_flow_test.js       # 端到端：连接→发送→运行→收数据→check_and_run
python tests/srun_test.py            # 启动器：install/run/check/clean + 根目录保持干净
python tests/parity_test.py --cmp    # JS 物理 vs Python 物理（900 帧误差 0）
```

真机：

```bash
python tools/ble_check_run.py        # 一键：检查 → 版本 → 传输 → 运行（自动选信号最强的同型号设备）
python tools/sync.py --port COM41    # USB 推框架文件（可选，比 BLE 快）
python tools/serve.py                # 起本地服务器（网页）
python tools/ble_capture.py --run tilt_ball
```

## 11. 实测结论与坑

### 设备与广播

* 本机广播名 `whalesbot_XXXXXX`（每台不一样，USB 上读得到实际名字）；
  周边还有一堆同名族，扫的时候看清 RSSI。
* 设备**默认就在广播**；BLE 开关在 NVS 里，`em/ble_probe.py` 可强制打开。
* **设备被脚本占住时就不再广播**（`ble.is_connected()` 变 True）。
  解法：USB 复位，或

  ```bash
  mpremote connect COM41 exec "import em_ble as b,time;b.enable(False);time.sleep_ms(700);b.enable(True)"
  ```

* **设备开机会自动运行上一次 EXEC 的脚本**（记在 `/.last_run`）。
  刚重启完「发送」会没应答 —— 等 8~15 秒让它自己退出，或再点一次。

### 脚本命令

* **设备上有脚本在跑时，所有脚本命令一个应答都没有**（BEGIN/DATA/END/EXEC 全沉默）。
  网页靠「最近 2 秒有没有收到业务帧」判断忙，忙就断开等 12 秒再重连。
* **上传文件名必须以 `.py` 结尾**，且**不能带路径**（`result=2`）。
* **分片 ≤60 字节、间隔 ≥40ms**；`session` 固定 1；`fragIndex` 大端递增。
* **设备刚复位后的第一次上传容易丢包**（第 7 片左右开始全错），重来一轮就好。
* EXEC 不存在的文件 → `result=2`；存在 → `result=0`（这就是「检查存在」的依据）。

### 网页实现

* **等应答要记「写入前」的队列长度**：应答可能同步到达，写完再数会漏掉
  （表现为「设备没应答」）。
* **不能用 `Buffer`**（浏览器没有）；解析用 `String.fromCharCode` / `TextDecoder`。
* **发送和运行要在同一条 BLE 连接里做完**：断开重来时设备可能仍是 stale connected，
  反而更扫不到。

### 已知限制

* **EXEC 被接受 ≠ 脚本跑起来了**：设备端脚本可能 import 失败（比如 `common/ble_io.py` 没装）
  而**秒退**。所以网页在「运行」后**会等 3 秒看有没有业务帧**，没收到就报
  “没收到数据帧”而不是谎报“已启动”。
  排查：`mpremote connect COMxx exec "exec(open('/srun.py').read())"` 看日志，
  错误也会落在设备的 `/sd/script/srun_err.txt`。

* `check` 跑完会把 `/.last_run` 记成启动器（`srun.py`），
  所以设备重启后自启动的是启动器而不是真脚本（启动器读不到命令就直接退出，无害）。
* 中转文件（`/_x_*.py`）在 install 期间会短暂出现在根目录，装完立刻删除；
  就算中途断电/断连，**下次启动器跑完会自动把 `_x_*` 扫干净**（不用手工删）。
* 设备 flash 根目录**必须**有一个 `srun.py`（固件的 EXEC 只认根目录平铺 .py）。
  网页能自己装（自举），但如果连启动器都没有，网页会先看到 result=2 再自动补装。

## 12. 常见问题

| 现象 | 多半是 |
|---|---|
| 扫不到设备 | 蓝牙没开（USB 跑 `ble_probe.py`）/ 被脚本占住（USB 重启蓝牙）/ Chrome 没授权 |
| 连上了没数据 | 设备脚本没在跑；或 `CONFIG.protocol` 和 `Proto.createProtocol` 名字不一致 |
| 「发送」没应答 | 设备忙（脚本在跑 / 刚重启开机自启还在跑）→ 等一会儿再点 |
| 「发送」报分片被拒 | 刚复位的首次上传丢包 → 再点一次 |
| 「运行」报 result=2 | 根目录没有 `srun.py` → 网页会自动补装（自举）；急的话 `python tools/sync.py --port COMxx` |
| `check_and_run` 说设备没有脚本 | 设备上 `/sd/script/<id>/` 不存在 → 会自动 install 一次 |
| 版本一直显示不一致 | `check_and_run` 没走完 install（看状态栏第 ③ 步是否成功） |
| 数据流但画面不动 | `window.view` 没挂上 / `onFrame` 没接 / 坐标轴反了（改设备端轴向映射） |
| 小球方向反了 | 改 `scripts/tilt_ball/main.py` 的 `DEV_X_AXIS` / `DEV_Y_AXIS` |
