"""配色：鲸鱼 AI 机器人风格（与 sudoku 保持一致）——深底 0x071727 + 霓虹青 0x7BF9F6。"""

# 背景 / 面板
BG = 0x071727          # 深色背景
PANEL = 0x0B2233       # 卡片 / HUD 底色
HUD_BG = 0x0B2233
HUD_EDGE = 0x1D4A63

# 场地元素
WALL = 0x14374F        # 墙
WALL_EDGE = 0x3E9FB5  # 墙的描边（亮青）
HOLE = 0x03080F       # 洞（比背景更黑）
HOLE_EDGE = 0x1D4A63
STAR = 0xFFC857       # 星星（金）
STAR_EDGE = 0xFFB454
GOAL = 0x10382C       # 终点区
GOAL_EDGE = 0x4BE3A0  # OK 绿
BALL = 0x7BF9F6       # 小球（霓虹青）
BALL_EDGE = 0xFFFFFF

# 文字 / 状态
INK = 0x7BF9F6         # 主文字
MUTED = 0x4E93A3       # 次要文字
ACCENT = 0x7BF9F6
OK = 0x4BE3A0
ERR = 0xFF7B7B
WARN = 0xFFB454

BUBBLE = 0x7BF9F6      # HUD 倾斜指示点

# 危险物（碰到即死）
HAZARD = 0xD32F2F      # 红色移动机关
HAZARD_EDGE = 0xFF5252
SPIKE = 0x8E1111       # 地刺
SPIKE_EDGE = 0xFF8A80

# 友好元素
PLATFORM = 0x1E5A99    # 蓝色移动平台
PLATFORM_EDGE = 0x4FC3F7
BOOST = 0x5A4410       # 加速带（黄）
BOOST_EDGE = 0xFFC857
ICE = 0x1B3E52         # 冰面（淡青底）
ICE_EDGE = 0x7BF9F6

# 中文标签
CN_SIZE = 15           # 中文单字大约宽度
