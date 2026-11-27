/* parity_test.js —— 跑 JS 版物理，输出轨迹 JSON（与 Python 版逐帧对比）
 * 用法: node tests/parity_test.js
 */
'use strict';
require('../web/gravity.js');

const GB = globalThis.GB;
const STEPS = 900;
const DT = 1.0 / 60.0;

const game = new GB.Game(GB.LEVELS[3]);
const traj = [];
for (let i = 0; i < STEPS; i++) {
  const t = i * DT;
  let gx = 700.0 * Math.sin(t * 1.7) + (i % 137 === 0 ? 900.0 : 0.0);
  const gy = 520.0 * Math.cos(t * 1.1);
  game.step(DT, gx, gy);
  traj.push([
    Math.round(game.x * 1e4) / 1e4,
    Math.round(game.y * 1e4) / 1e4,
    game.state,
    game.starsLeft,
  ]);
}
process.stdout.write(JSON.stringify(traj));
