"""随机迷宫生成（纯逻辑，PC 可测）。

在 cols x rows 的网格上用递归回溯生成**完美迷宫**（任意两点连通且只有一条路径），
再把格子之间的墙转成屏幕上的矩形，并挑出星星 / 洞 / 终点。

坐标系与 scene 一致：左上原点，x 向右，y 向下。
"""

# 方向：0=上 1=右 2=下 3=左
DELTAS = ((0, -1), (1, 0), (0, 1), (-1, 0))


class Rng(object):
    """LCG 伪随机（设备端没有 random 模块，这里保证可复现）。"""

    def __init__(self, seed):
        self.s = (int(seed) * 2654435761 + 12345) & 0x7FFFFFFF

    def below(self, n):
        self.s = (1103515245 * self.s + 12345) & 0x7FFFFFFF
        return (self.s >> 8) % max(1, n)


def gen_maze(cols, rows, seed, cell=40, ox=20, oy=40, wall_t=6):
    """返回 (walls, centers, open_dirs)。

    walls:   [(x, y, w, h), ...]
    centers: [(cx, cy), ...] 每个格子的中心，顺序为 行优先
    open_dirs: 每个格子朝哪个方向是通的（列表的列表）
    """
    n = cols * rows
    open_dirs = [[] for _ in range(n)]
    visited = [False] * n
    stack = [0]
    visited[0] = True
    rng = Rng(seed)
    while stack:
        cur = stack[-1]
        c, r = cur % cols, cur // cols
        cands = []
        for d in range(4):
            dc, dr = DELTAS[d]
            nc, nr = c + dc, r + dr
            if 0 <= nc < cols and 0 <= nr < rows:
                ni = nr * cols + nc
                if not visited[ni]:
                    cands.append((d, ni))
        if not cands:
            stack.pop()
            continue
        d, ni = cands[rng.below(len(cands))]
        open_dirs[cur].append(d)
        open_dirs[ni].append((d + 2) % 4)
        visited[ni] = True
        stack.append(ni)

    walls = []
    centers = []
    for r in range(rows):
        for c in range(cols):
            i = r * cols + c
            x = ox + c * cell
            y = oy + r * cell
            centers.append((x + cell // 2, y + cell // 2))
            dirs = open_dirs[i]
            if 0 not in dirs:                      # 上
                walls.append((x, y, cell, wall_t))
            if 3 not in dirs:                      # 左
                walls.append((x, y, wall_t, cell))
            if r == rows - 1 and 2 not in dirs:     # 底
                walls.append((x, y + cell - wall_t, cell, wall_t))
            if c == cols - 1 and 1 not in dirs:     # 右
                walls.append((x + cell - wall_t, y, wall_t, cell))
    return walls, centers, open_dirs


def bfs_distances(cols, rows, open_dirs, start=0):
    """从 start 出发到各格子的步数（-1 = 不可达）。"""
    dist = [-1] * (cols * rows)
    dist[start] = 0
    q = [start]
    head = 0
    while head < len(q):
        cur = q[head]
        head += 1
        c, r = cur % cols, cur // cols
        for d in open_dirs[cur]:
            dc, dr = DELTAS[d]
            ni = (r + dr) * cols + (c + dc)
            if dist[ni] < 0:
                dist[ni] = dist[cur] + 1
                q.append(ni)
    return dist


def build_maze_level(name, cols, rows, seed, n_stars=4, n_holes=3,
                     par=70.0, cell=40, ox=20, oy=40, start_cell=0):
    """生成一个迷宫关卡。

    * 起点 = 左上角格子
    * 终点 = 离起点最远的格子
    * 星星 = 离起点较远、彼此分散的格子
    * 洞   = 死胡同（不会挡住主路，但要小心）
    """
    from .scene import Level

    walls, centers, open_dirs = gen_maze(cols, rows, seed, cell, ox, oy)
    dist = bfs_distances(cols, rows, open_dirs, start_cell)

    # 终点：最远且不是起点的格子
    far = max((i for i in range(cols * rows) if i != start_cell),
              key=lambda i: dist[i])
    gx, gy = centers[far]
    goal = (gx - 15, gy - 15, 30, 30)

    # 星星：按距离排序，彼此至少隔 2 格
    order = sorted(range(cols * rows),
                   key=lambda i: (-dist[i], i))
    stars = []
    for i in order:
        if i in (start_cell, far):
            continue
        c, r = i % cols, i // cols
        if all(abs(c - (s[0] % cols)) + abs(r - (s[0] // cols)) >= 2
               for s in stars):
            stars.append((i, centers[i]))
        if len(stars) >= n_stars:
            break
    star_xy = [p for _, p in stars]

    # 洞：死胡同，且不能是起点/终点/星星
    dead = []
    for i in range(cols * rows):
        if i in (start_cell, far) or len(open_dirs[i]) != 1:
            continue
        if any(i == s[0] for s in stars):
            continue
        dead.append(i)
    holes = []
    if dead:
        # 均匀取 n_holes 个
        step = max(1, len(dead) // max(1, n_holes))
        for k in range(0, len(dead), step):
            if len(holes) >= n_holes:
                break
            holes.append((centers[dead[k]][0], centers[dead[k]][1], 10))

    return Level(name=name, walls=walls, holes=holes, stars=star_xy,
                 start=centers[start_cell], goal=goal, par=par)
