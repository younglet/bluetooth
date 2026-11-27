# 重力小球 (gravityball)

EM 控制器（ESP32-S3，240x320 触摸屏）**平放在桌面**上，用 IMU 测倾角，
靠"倾斜"让小球在屏幕上滚动 —— 像 wooden labyrinth 那类桌面玩具。

![迷宫关](tools/out/L5.png)

## 玩法

1. 开机后保持控制器**平放**约 1 秒，程序自动把当前姿态校准成零点（HUD 会提示）。
2. 用手把控制器**一侧稍微抬起/按下**（不用拿起来，贴着桌面轻抬就行），
   小球就往低的一侧滚。HUD 右上角的小气泡显示当前倾斜方向。
   **灵敏度**：约 3° 的轻抬就够（1 秒滚 ~55px），不用使劲抬。

### 翻转手势（本机触摸不可用，用翻转代替点击）

| 手势 | 效果 |
|---|---|
| 屏幕朝下保持 **1.2 秒** | 重新校准零点（换姿势/换桌子时用） |
| 屏幕朝下保持 **3.5 秒** | **跳过本关**（卡关时用） |

小球被顶死在墙边超过 2.5 秒会自动轻抖一下解开（日志里记 `[unstick]`）。
站在终点区但星星没集齐时，屏幕会提示「还差 N 颗星」。
3. 收集所有 ★（金色），最后滚进绿色终点区。
4. 掉进黑洞 / 碰到红色机关 / 碰到地刺 = 失败，停一下自动重开本关。
5. **全程不用点屏幕**：过关停 1.5s 自动进下一关（同 sudoku 的做法）。
   把设备放平并保持 1.2s 还会**自动找平**（重新校准零点），换姿势玩也不用手动校准。

**10 关**，难度递增：

| 关 | 名字 | 新元素 |
|---|---|---|
| L1 | 一击必过 | 只一个洞、一个终点，零星星，先学会用倾斜 |
| L2 | 绕个洞 | 加一道横墙，一个缺口 |
| L3 | 热身 | 星星 ×3 |
| L4 | 之字 | 星星 ×4，三个洞 |
| L5 | 回廊 | 六层窄通道 |
| L6 | 险径 | 窄通道 + 五个坑 |
| L7 | **红色机关** | 红块在通道里来回扫动，碰到即死（要卡时机） |
| L8 | **地刺** | 地面尖刺，只能贴边绕过 |
| L9 | **机关地刺** | 两种危险物 + 洞同时上 |
| L10 | 迷宫 | 程序生成的完美迷宫 |
| L11 | **蓝桥** | 新元素：**蓝色移动平台**，踩上去被带走，用它渡过大洞 |
| L12 | **加速带** | 新元素：**黄色加速带**（沿重力猛推）+ **冰面**（几乎不减速） |
| L13 | 冰桥 | 冰面 + 平台 + 机关混合 |
| L14 | 终局 | 全部元素大杂烩 |

### 新元素说明

* **红色移动机关**（`scene.Mover`）：在两个点之间**来回扫动**的红块。
  `Mover(x0, y0, x1, y1, w, h, speed, phase)` —— `speed` 是**单程**秒数，
  `phase` 用来让多个机关错开时机；碰到即死。
* **地刺**（`Level.spikes`）：`(x, y, r)` 静态尖刺，碰到即死（球心进入 r+4 内）。
* **蓝色移动平台**：`Mover(..., kind="platform")`，和红机关同一个类，只是 `kind` 不同。
  球碰上去会被**实体碰撞**托住，并跟着平台横向移动；
  站在平台上时脚下的洞 / 地刺 / 加速带 / 冰面**都不生效**（球在平台上面）。
* **加速带**（`Level.boost`）：`(x, y, w, h, factor)`，沿重力方向额外乘 `factor` 的推力，
  `factor=2~3` 就有明显冲力。
* **冰面**（`Level.ice`）：`(x, y, w, h)`，阻尼从 1.6 降到 0.06，球几乎一直滑。
* 两种危险物都有专门的音效（`spike.wav`）和红色高亮（`#D32F2F`）。

## 配色 & 音效

* 配色沿用 **sudoku 的鲸鱼 AI 机器人风格**：深底 `#071727` + 霓虹青 `#7BF9F6`
  （墙 `#14374F`/描边 `#3E9FB5`，星星 `#FFC857`，终点 `#4BE3A0`，
  危险提示 `#FF7B7B`）→ 全部集中在 `src/gravityball_app/theme.py`。
* 音效沿用 sudoku 的生成脚本（`tools/gen_sound.py`，16k/单声道/16bit），
  按玩法加了 5 种：

| 事件 | 文件 | 听感 |
|---|---|---|
| 收集星星 | `star.wav` | 清脆双音"叮" |
| 撞墙 | `bump.wav` | 很轻的闷响（>130px/s 才响，220ms 冷却） |
| 掉洞 | `hole.wav` | 下滑的"呜" |
| 碰到机关/地刺 | `spike.wav` | 急促的"哔哔哔" |
| 过关 | `win.wav` | 上行琶音 |
| 点屏 | `click.wav` | "嗒" |

音效在 SD 卡 `/sd/gravityball/sound/`；**文件缺失会自动静音**，不影响游戏。

## 最高分

存在内部 flash 的 `/gravityball_hi.txt`（不放 SD：skill 里记着"运行中往 SD 写文件会损坏文件系统"）。
HUD 右侧显示 `HIxxx`；全部通关时自动保存并比较。

## 目录

```
gravityball/
├─ src/
│  ├─ gravityball.py          主程序（设备端）
│  └─ gravityball_app/
│     ├─ scene.py             纯逻辑：物理 / 碰撞 / 事件 / 计分（PC 可测）
│     ├─ levels.py            L1~L4 手写关卡 + L5~L8 迷宫关
│     ├─ maze.py              迷宫生成器（递归回溯，纯逻辑）
│     ├─ tilt.py              IMU -> 屏幕平面重力（含轴向映射与校准）
│     ├─ theme.py             配色（鲸鱼风格）
│     ├─ sound.py             音效封装（缺文件自动静音）
│     ├─ record.py            最高分（写内部 flash）
│     └─ render.py            LVGL 矢量渲染
├─ assets/sound/*.wav         音效（推到 /sd/gravityball/sound/）
├─ tools/
│  ├─ preview.py              PC 画关卡 PNG + 自动驾驶验关 + 联通性检查
│  ├─ gen_sound.py            生成音效（--check 体检）
│  ├─ smoke.py                设备端冒烟：14 关全部建出来跑一遍（查对象数/异常）
│  ├─ run_device.py           启动器（跑设备上的 /gravityball.py）
│  ├─ setpos_test.py          验证 set_pos / get_pos 行为
│  ├─ loop_bench.py           逐个测绘图调用的耗时
│  └─ thread_bench.py         验证 IMU 能不能放线程里读
├─ tests/test_scene.py        逻辑单测
└─ tools/out/                 预览图
```

## 部署与运行

```bash
# 1) 推音效到 SD
python <skill>/scripts/em_push.py --port COM41 --pairs "assets/sound=/sd/gravityball/sound/"

# 2) 推代码（代码放 flash，不需要 SD 素材）
python <skill>/scripts/em_push.py --port COM41 \
    --pairs "src/gravityball.py=/gravityball.py" \
    --pairs "src/gravityball_app=/gravityball_app/"

# 3) 跑（mpremote run 只能跑本地脚本，用启动器转一下）
python <skill>/scripts/em_run.py --port COM41 --script tools/run_device.py --log gravityball.log
```

也可以直接：

```bash
mpremote connect COM41 exec "exec(open('/gravityball.py').read())"
```

## PC 端验证

```bash
python tests/test_scene.py        # 逻辑单测（15 项）
python tools/preview.py --auto    # 画关卡 + 自动驾驶跑一遍（能 win 说明可通）
mpremote connect COM41 run tools/smoke.py   # 设备端：10 关建出来各跑 1.2s
```

`preview.py` 里的联通性检查会把墙按小球半径膨胀后做洪水填充，
确认起点能走到所有星星和终点（自动驾驶只收集星星，不会躲洞）。

## 调参

| 参数 | 位置 | 说明 |
|---|---|---|
| `GRAV_GAIN` | `scene.py` | 90° 倾角的加速度 px/s²，太大不好控制 |
| `DAMPING` | `scene.py` | 滚动阻尼，越大越"黏" |
| `RESTITUTION` | `scene.py` | 撞墙弹性 |
| `DEV_X_AXIS` / `DEV_Y_AXIS` | `tilt.py` | **IMU 轴向 → 屏幕方向**，反了就改这里 |
| `IMU_PERIOD` | `gravityball.py` | IMU 采样间隔 ms（读一次 ~22ms，别低于 45） |
| `deadzone` / `alpha` | `tilt.py` | 死区（0.012≈0.7°）/ 低通滤波系数（手感） |
| `curve` | `tilt.py` | 响应曲线指数 0.65 —— **<1 会把小倾角放大**，太小会"推不动" |
| `face_down_z` | `tilt.py` | 判断"屏幕朝下"的 z 阈值（-6） |
| `RECAL_HOLD` / `SKIP_HOLD` | `gravityball.py` | 翻转手势时长：1.2s 校准 / 3.5s 跳关 |
| `DEAD_HOLD` / `CLEAR_HOLD` / `FINISH_HOLD` | `gravityball.py` | 各状态停留多久自动进入下一个 |
| `BUMP_SPEED` / `BUMP_COOLDOWN` | `gravityball.py` | 撞墙音效触发条件 |
| `Rng` / `build_maze_level` | `maze.py` | 迷宫尺寸、种子、星星/洞数量 |

## 本板实测的硬件事实

* `get_imu_acc()` 单次约 **22ms**（UART 同步读 AT32），所以只能 ~20Hz 采样；
  放线程里读反而更慢（~3Hz），别用 `_thread`。
* 静止平放读数约 `(-0.44, 0.14, 10.38)` m/s²，噪声 ±0.02 → 开机取平均当零点即可。
* **IMU 轴向 ≠ 屏幕坐标**：设备 `+x → 屏幕上方`、`+y → 屏幕左方`（用户实测反馈修正）。
* `set_pos()` 对**矢量对象有效**（圆/矩形/标签，约 0.1ms），只有 `show_image` 的图片必须重建。
  → 小球每帧只用 `set_pos` 改坐标，不再 remove+重建。
* `set_label_text` ≈ 0.6ms/次，`get_touch` ≈ 0.24ms/次 → HUD 文字只在内容变化时才更新。
* 屏幕全刷一次 ~20ms，所以**画面静止时能跑 58fps，小球滚动时约 30~40fps**（受刷屏限制）。
* 全部用矢量绘图，不读 SD 图片 → 没有"音频与图片同时读 SD 会 panic"的坑。
