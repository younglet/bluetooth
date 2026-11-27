/* app.js —— 网页互动的通用控制器【框架 · 复用】
 *
 * 一个网页互动 = 一个网页 + 一个设备脚本 + 一套协议
 *   · 设备脚本：scripts/<id>/main.py（装到设备 /sd/script/<id>/）
 *   · 协议：web/protocols/<x>.js（Proto.createProtocol）
 *   · 画面：web/views/<view>.js（挂 window.view = {onFrame, update, draw}）
 *
 * 页面上的动作：
 *   连接          扫描 + 连接一步完成
 *   发送          把 scripts/<id>/ 同步到设备（走启动器 install）
 *   运行          让设备跑 /sd/script/<id>/main.py（走启动器 run）
 *   check_and_run 检查存在 -> 检查版本 -> 传输 -> 运行
 *
 * ★ 设备端布局（根目录永远只有 srun.py）
 *   /srun.py                       框架启动器（固定，不进 /sd）
 *   /_cmd.py                       瞬时命令文件（读完即删）
 *   /_x_*.py                       瞬时中转（用完即删，启动器每次跑完还会兜底清扫）
 *   /sd/script/<id>/main.py        互动主程序
 *   /sd/script/<id>/version.py     版本号（唯一真相源）
 *   /sd/script/common/ble_io.py    公共模块（BLE 自动安装，不用 USB 同步）
 *   /sd/script/common/version.py   公共模块版本号
 *
 * ★ 为什么要启动器
 *   实测固件：EXEC 只认 flash 根目录的平铺 .py；BLE 上传也只接受平铺文件名。
 *   所以网页没法直接 EXEC /sd/script/<id>/main.py。
 *   做法：写一行命令到 /_cmd.py，再 EXEC /srun.py，让启动器去跑 / 装。
 *   好处：根目录不会随互动数量增长，所有代码都藏在 /sd/script/ 里。
 *
 * ★ 自举（不需要 USB 同步任何文件）
 *   EXEC srun.py 返回 result=2 = 设备根目录没有启动器。
 *   这时网页直接把 scripts/srun.py 通过 BLE 传上去（就叫 srun.py），再重试。
 *   公共模块 common/ble_io.py 靠版本比对自动装，同样不用 USB。
 */
(function () {
  'use strict';

  const T = window.Transport, P = window.Proto;
  const $ = (id) => document.getElementById(id);
  const CFG = window.CONFIG || {};

  const SCRIPT_ID = CFG.id || 'tilt_ball';        // 互动 id
  const PROTOCOL = CFG.protocol || 'tilt_v1';     // 业务协议
  const LAUNCHER = 'srun.py';                     // 设备 flash 根目录的启动器
  const CMD_FILE = '_cmd.py';                     // 命令文件（写完即被启动器删掉）
  const XFER = '_x_';                            // 中转文件前缀（启动器只清这类文件）
  const FRAMEWORK_KEYS = ['common', 'srun'];      // CHECK 清单里的框架项（不当作互动）

  // ---------------------------------------------------------------- 状态
  let device = null, writeChar = null, notifyChar = null;
  let connected = false;
  let lastDataAt = 0;                     // 最近收到业务帧的时间
  const replies = [];                     // 设备对脚本命令的应答
  const parser = P.createParser(onFrame, [PROTOCOL]);
  let lastCheck = null;                   // 最近一次 CHECK 结果 {id: ver}
  let dataFrames = 0;                     // 收到的业务帧总数（用来判断脚本是不是真跑起来了）
  let launcherBytes = null, launcherVer = null;   // 本地 srun.py（内容 + 版本）

  // ---------------------------------------------------------------- 状态栏
  function setStatus(text, bad) {
    const el = $('status');
    el.textContent = text;
    el.className = bad ? 'bad' : '';
  }

  // ---------------------------------------------------------------- 连接
  async function connect() {
    if (!navigator.bluetooth) {
      setStatus('此浏览器不支持 Web Bluetooth（请用 Chrome/Edge，且需 localhost 或 https）', true);
      return;
    }
    setStatus('等待选择设备…');
    try {
      const opts = { optionalServices: [T.NUS_SERVICE] };
      if (new URLSearchParams(location.search).get('all')) {
        opts.acceptAllDevices = true;
      } else {
        opts.filters = [{ namePrefix: 'whalesbot' }];
      }
      device = await navigator.bluetooth.requestDevice(opts);
      await openGatt();
    } catch (e) {
      if (e && e.name === 'NotFoundError') setStatus('已取消选择设备');
      else setStatus('连接失败：' + (e && e.message ? e.message : e), true);
    }
  }

  async function openGatt() {
    if (!device.gatt.connected) await device.gatt.connect();
    device.addEventListener('gattserverdisconnected', onDisconnected);
    const svc = await device.gatt.getPrimaryService(T.NUS_SERVICE);
    const chars = await svc.getCharacteristics();
    writeChar = chars.find((c) => c.uuid === T.NUS_WRITE) || null;
    notifyChar = chars.find((c) => c.uuid === T.NUS_NOTIFY) || null;
    if (!writeChar || !notifyChar) throw new Error('设备缺少 NUS 特征');
    notifyChar.removeEventListener('characteristicvaluechanged', onNotify);
    notifyChar.addEventListener('characteristicvaluechanged', onNotify);
    await notifyChar.startNotifications();
    connected = true;
    setStatus('已连接 ' + devName() + '（确认一下名字，附近有多台同名板子）');
  }

  function onDisconnected() {
    connected = false;
    setStatus('设备已断开', true);
  }

  function onNotify(ev) {
    const v = ev.target.value;
    if (!v) return;
    const bytes = new Uint8Array(v.buffer, v.byteOffset, v.byteLength);
    const r = T.parseScriptReply(bytes);
    if (r) { replies.push(r); return; }   // 脚本通道应答
    parser.push(bytes);                    // 业务帧（含框架的 CHECK）
  }

  function onFrame(frame) {
    lastDataAt = performance.now();
    if (frame.kind === 'check') { lastCheck = frame.items; return; }
    dataFrames++;
    if (window.view && window.view.onFrame) window.view.onFrame(frame);
  }

  // ---------------------------------------------------------------- 启动器
  // 写一行命令到 /_cmd.py，再 EXEC /srun.py
  //
  // **自举**：EXEC 返回 result=2 = 设备根目录没有 srun.py
  // （固件的 EXEC 只认 flash 根目录平铺的 .py，见 README 4.4）。
  // 这时把 scripts/srun.py 用 BLE 传上去（就叫 srun.py），再重试一次。
  // 常见于两种情况：① 新设备；② 附近有多台同名板子，**选错了设备**。
  async function runCmd(cmd) {
    const bytes = new TextEncoder().encode(cmd);
    if (!await uploadFile(CMD_FILE, bytes)) throw new Error('写命令文件失败');
    let r = await execLauncher();
    if (r && r.result === 2) {
      setStatus('当前设备（' + devName() + '）根目录没有启动器 srun.py，正在自动安装…');
      if (!await installLauncher()) return null;
      setStatus('启动器已安装，正在重试…');
      r = await execLauncher();
      if (r && r.result === 2) {
        setStatus('设备根目录仍然没有 srun.py —— 可能连错设备了？' +
                  '（当前：' + devName() + '）', true);
      }
    }
    return r;
  }

  // 只发一个 EXEC 帧（等启动器的应答）
  async function execLauncher() {
    const mark = replies.length;
    await writeBytes(T.execFrame(LAUNCHER));
    return await waitReply(4000, mark);
  }

  // 当前连的是哪台设备（名字/地址），排查“选错设备/同型号多台”用
  function devName() {
    if (!device) return '未知设备';
    return device.name || device.id || '未命名设备';
  }

  // 本地 srun.py（内容 + 版本号），只取一次
  async function loadLauncher() {
    if (launcherBytes === null) {
      launcherBytes = await fetchFile('../scripts/srun.py');
      const m = new TextDecoder().decode(launcherBytes)
                  .match(/SRUN_VERSION\s*=\s*["']([^"']+)["']/);
      launcherVer = m ? m[1] : '?';
    }
    return launcherBytes;
  }

  // 把本地 srun.py 传到设备根目录（覆盖旧的）
  async function installLauncher() {
    await loadLauncher();
    setStatus('正在安装启动器 srun.py（v' + launcherVer + '，约 20 秒）…');
    if (!await uploadFile(LAUNCHER, launcherBytes)) {
      setStatus('启动器安装失败', true);
      return false;
    }
    return true;
  }

  // **保证设备上的启动器存在且是最新版**（同型号设备也得能用）
  //   · EXEC result=2      -> 设备根本没装 srun.py
  //   · 收不到 CHECK 帧     -> 启动器太老，不认识 check 命令
  //   · CHECK 里 srun 版本旧 -> 启动器该升级了
  async function ensureLauncher() {
    lastCheck = null;
    const r = await runCmd('check');
    if (!r) return { ok: false, why: '设备无应答（可能有程序在跑）' };
    if (r.result === 2) return { ok: false, why: '设备根目录没有 srun.py', missing: true };
    if (r.result !== 0) return { ok: false, why: '启动器失败 result=' + r.result };

    const t0 = performance.now();
    while (!lastCheck && performance.now() - t0 < 3000) await sleep(50);
    if (!lastCheck) return { ok: false, why: '启动器不认识 check 命令（太旧）', outdated: true };

    await loadLauncher();
    const sv = lastCheck['srun'];
    if (!sv || sv !== launcherVer) {
      return { ok: false, why: '启动器版本 ' + (sv || '未知') + ' ≠ 本地 ' + launcherVer, outdated: true };
    }
    return { ok: true, check: lastCheck };
  }

  // 等业务帧 —— 用来确认设备脚本**真的跑起来了**（而不是 EXEC 被接受而已）
  async function waitData(ms) {
    const n0 = dataFrames;
    const t0 = performance.now();
    while (performance.now() - t0 < ms && dataFrames === n0) await sleep(100);
    return dataFrames > n0;
  }

  // ensureLauncher 的外层：发现启动器缺失/过旧就装一份新的再试
  async function ensureLauncherReady() {
    let st = await ensureLauncher();
    if (st.ok) return true;
    if (!st.missing && !st.outdated) {
      setStatus(st.why || '启动器不可用', true);
      return false;
    }
    setStatus(st.why + '，正在安装…');
    if (!await installLauncher()) return false;
    setStatus('启动器已更新，重新检查…');
    st = await ensureLauncher();
    if (st.ok) return true;
    setStatus('启动器仍然不可用：' + (st.why || '?') +
              '（设备：' + devName() + '）', true);
    return false;
  }

  // ---------------------------------------------------------------- 发送
  async function sendScript() {
    if (!connected) { setStatus('请先连接设备', true); return; }
    const btn = $('btnSend');
    btn.disabled = true;
    try {
      await ensureIdle();
      // 先保证设备上的启动器是最新版的（不然装不进去）
      if (!await ensureLauncherReady()) return;
      setStatus('发送中：' + SCRIPT_ID + '/main.py …');
      const r = await installAll({ main: true, common: true });
      if (!r) return;
      setStatus('已装到 /sd/script/' + SCRIPT_ID + '/main.py，点「运行」启动');
    } catch (e) {
      setStatus('发送失败：' + (e && e.message ? e.message : e), true);
    } finally {
      btn.disabled = false;
    }
  }

  // 把 scripts/<id>/main.py 等装到设备 /sd/script/<id>/
  //   1) BLE 上传到根目录 /_x_<id>.py（BLE 只能写平铺名）
  //   2) 写 _cmd.py = "install <id>"，EXEC srun.py
  //   3) 启动器把它们搬进 /sd/script/，装完删掉根目录的中转文件
  async function installAll(opts) {
    const wantMain = !!(opts && opts.main);
    const wantCommon = !!(opts && opts.common);
    const files = [];
    let total = 0;

    if (wantMain) {
      const mainBytes = await fetchFile('../scripts/' + SCRIPT_ID + '/main.py');
      const verBytes = await fetchFile('../scripts/' + SCRIPT_ID + '/version.py');
      total += mainBytes.length + verBytes.length;
      files.push([XFER + SCRIPT_ID + '.py', mainBytes]);
      files.push([XFER + SCRIPT_ID + '_version.py', verBytes]);
    }
    if (wantCommon) {
      const cBytes = await fetchFile('../scripts/common/ble_io.py');
      const cvBytes = await fetchFile('../scripts/common/version.py');
      total += cBytes.length + cvBytes.length;
      files.push([XFER + 'common_ble_io.py', cBytes]);
      files.push([XFER + 'common_version.py', cvBytes]);
    }
    if (!files.length) return true;

    setStatus('传输中…（' + total + ' 字节，约 ' + estimateSec(total) + ' 秒）');
    for (const [name, bytes] of files) {
      if (!await uploadFile(name, bytes)) return false;
    }

    if (wantMain) {
      const r = await runCmd('install ' + SCRIPT_ID);
      if (!r || r.result !== 0) {
        setStatus('安装失败：' + (r ? 'result=' + r.result : '启动器无应答') +
                  '（设备：' + devName() + '）', true);
        return false;
      }
    }
    if (wantCommon) {
      const r = await runCmd('install_common');
      if (!r || r.result !== 0) {
        setStatus('公共模块安装失败：' + (r ? 'result=' + r.result : '启动器无应答') +
                  '（设备：' + devName() + '）', true);
        return false;
      }
    }
    return true;
  }

  // ---------------------------------------------------------------- 运行
  async function runScript() {
    if (!connected) { setStatus('请先连接设备', true); return; }
    try {
      await ensureIdle();
      if (!await ensureLauncherReady()) return;
      const r = await runCmd('run ' + SCRIPT_ID);
      if (!r || !r.ok) {
        setStatus('启动失败：' + (r ? 'result=' + r.result : '启动器无应答'), true);
        return;
      }
      // EXEC 被接受 != 脚本跑起来了 —— 等一下业务帧确认
      if (await waitData(3000)) {
        setStatus('已启动 ' + SCRIPT_ID + '（数据正常）');
      } else {
        setStatus('⚠ 启动器执行了，但没收到数据帧 —— 设备脚本可能报错。' +
                  'USB 看日志：mpremote connect COMxx exec "exec(open(\'/srun.py\').read())"', true);
      }
    } catch (e) {
      setStatus('运行失败：' + (e && e.message ? e.message : e), true);
    }
  }

  // ---------------------------------------------------------------- check_and_run
  async function checkAndRun() {
    if (!connected) { setStatus('请先连接设备', true); return; }
    const btn = $('btnCheck');
    btn.disabled = true;
    try {
      // ---- ① 检查：让启动器跑 check，扫 /sd/script 各目录的 version.py ----
      setStatus('① 检查：读取设备上的互动清单…');
      await ensureIdle();
      // 先保证设备上的启动器存在且是最新版（同型号新设备也得能用）
      if (!await ensureLauncherReady()) {
        setStatus('① 检查：启动器不可用', true);
        return;
      }
      const t0 = performance.now();
      while (!lastCheck && performance.now() - t0 < 3000) await sleep(50);
      if (!lastCheck) { setStatus('① 检查：没收到版本清单', true); return; }
      const ids = Object.keys(lastCheck).filter((k) => FRAMEWORK_KEYS.indexOf(k) < 0);
      setStatus('① 检查：设备上有 ' + (ids.length ? ids.join(', ') : '(空)') +
                '（' + devName() + '）');

      // ---- ② 版本 ----
      const localVer = await localVersion(SCRIPT_ID);
      const devVer = lastCheck[SCRIPT_ID];
      const needSync = (!devVer || devVer === '-' || devVer !== localVer);
      const localCommon = await localVersion('common');
      const devCommon = lastCheck['common'];
      const needCommon = (!devCommon || devCommon === '-' || devCommon !== localCommon);
      let msg2;
      if (!devVer || devVer === '-') {
        msg2 = '② 版本：设备上没有 ' + SCRIPT_ID + '（本地 ' + localVer + '）';
      } else if (needSync) {
        msg2 = '② 版本：设备 ' + devVer + ' ≠ 本地 ' + localVer + '，需要更新';
      } else {
        msg2 = '② 版本：一致（' + devVer + '），跳过传输';
      }
      if (needCommon) {
        msg2 += '；公共模块 ' + (devCommon || '无') + ' ≠ 本地 ' + localCommon + '，一并更新';
      }
      setStatus(msg2);

      // ---- ③ 传输 ----
      if (needSync || needCommon) {
        setStatus('③ 传输：安装 ' + SCRIPT_ID + ' ' + localVer + ' …');
        await ensureIdle();
        if (!await installAll({ main: needSync, common: needCommon })) return;
        setStatus('③ 传输：已装到 /sd/script/' + SCRIPT_ID + '/main.py');
      } else {
        setStatus('③ 传输：跳过');
      }

      // ---- ④ 运行 ----
      setStatus('④ 运行：' + SCRIPT_ID + ' …');
      await ensureIdle();
      const r2 = await runCmd('run ' + SCRIPT_ID);
      if (!r2 || !r2.ok) {
        setStatus('④ 运行失败：' + (r2 ? 'result=' + r2.result : '启动器无应答'), true);
        return;
      }
      // EXEC 被接受 != 脚本真的跑起来了
      if (await waitData(3000)) {
        setStatus('✓ 完成：' + SCRIPT_ID + ' v' + localVer + ' 已运行（数据正常）');
      } else {
        setStatus('⚠ 启动器执行了，但没收到数据帧 —— 设备脚本可能报错。' +
                  'USB 看日志：mpremote connect COMxx exec "exec(open(\'/srun.py\').read())"', true);
      }
    } catch (e) {
      setStatus('check_and_run 失败：' + (e && e.message ? e.message : e), true);
    } finally {
      btn.disabled = false;
    }
  }

  // 读仓库里的 version.py，取 VERSION 字段（which = 互动 id 或 'common'）
  async function localVersion(which) {
    try {
      const resp = await fetch('../scripts/' + which + '/version.py', { cache: 'no-store' });
      if (!resp.ok) return '?';
      const m = (await resp.text()).match(/VERSION\s*=\s*["']([^"']+)["']/);
      return m ? m[1] : '?';
    } catch (e) {
      return '?';
    }
  }

  // ---------------------------------------------------------------- 上传
  async function uploadFile(name, bytes) {
    const frames = T.scriptFrames(name, bytes, 60, 1, false); // 只写文件，不 EXEC
    for (let round = 1; round <= 3; round++) {
      replies.length = 0;
      let mark = replies.length;
      await writeBytes(frames[0]);                                   // BEGIN
      const begin = await waitReply(2500, mark);
      if (!begin) {
        setStatus('设备没应答（可能有脚本在跑），腾出设备后重试…', true);
        await ensureIdle(true);
        continue;
      }
      if (!begin.ok) { setStatus('BEGIN 被拒 result=' + begin.result, true); return false; }

      const t0 = performance.now();
      for (let i = 1; i < frames.length - 1; i++) {                   // DATA
        await writeBytes(frames[i]);
        await sleep(40);                                             // 每片间隔 ≥40ms
        if (i % 20 === 0) {
          const pct = Math.round(i / (frames.length - 2) * 100);
          const done = i - 1, total = frames.length - 3;
          const rate = done / ((performance.now() - t0) / 1000);
          setStatus('发送中… ' + pct + '%（' + done + '/' + total + ' 帧，' +
                    rate.toFixed(0) + ' B/s，约 ' + estimateSec(total - done, rate) + ' 秒）');
        }
      }
      await sleep(400);
      const bad = replies.filter((x) => x.sub === 0x02 && !x.ok);
      if (bad.length) { setStatus('分片被拒 ' + bad.length + ' 个，重传…', true); await sleep(1000); continue; }

      replies.length = 0;
      mark = replies.length;
      await writeBytes(frames[frames.length - 1]);                    // END
      const end = await waitReply(3000, mark);
      if (!end || !end.ok) { setStatus('END 未确认，重试中…', true); await sleep(1000); continue; }
      return true;
    }
    return false;
  }

  // 实测约 500 B/s（1KB ≈ 2 秒）
  function estimateSec(remainingBytes, rate) {
    return Math.max(0, Math.ceil(remainingBytes / (rate || 500)));
  }

  async function fetchFile(url) {
    const resp = await fetch(url, { cache: 'no-store' });
    if (!resp.ok) throw new Error('取不到 ' + url + '（HTTP ' + resp.status + '）');
    return new TextEncoder().encode(await resp.text());
  }

  // ---------------------------------------------------------------- 腾设备
  // 设备上有脚本在跑时，固件会无视一切脚本命令。
  // 我们的脚本「PC 断连 8 秒后自动退出」，所以断开等一下再连回来即可腾出设备。
  async function ensureIdle(force) {
    const now = performance.now();
    const busy = lastDataAt && (now - lastDataAt) <= 2000;   // 2 秒内收到过数据 = 在跑
    if (!force && !busy) return;
    setStatus('设备上还有脚本在跑，断开让它退出…');
    try { await device.gatt.disconnect(); } catch (e) { /* ignore */ }
    await sleep(12000);            // 脚本断连 8 秒后退出，留点余量
    await openGatt();
  }

  // ---------------------------------------------------------------- 工具
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

  async function writeBytes(bytes) {
    if (!writeChar) throw new Error('没找到写入特征');
    await writeChar.writeValue(bytes);
  }

  function waitReply(timeout, since) {
    const start = (since === undefined) ? replies.length : since;
    return new Promise((resolve) => {
      const t0 = performance.now();
      const tick = () => {
        if (replies.length > start) return resolve(replies[replies.length - 1]);
        if (performance.now() - t0 > timeout) return resolve(null);
        setTimeout(tick, 40);
      };
      tick();
    });
  }

  // ---------------------------------------------------------------- 主循环
  let last = performance.now();
  function frame(now) {
    const dt = Math.min(0.05, (now - last) / 1000);
    last = now;
    if (window.view) {
      if (window.view.update) window.view.update(dt, now);
      if (window.view.draw) window.view.draw();
    }
    requestAnimationFrame(frame);
  }

  // ---------------------------------------------------------------- 绑定
  $('btnConnect').onclick = connect;
  $('btnSend').onclick = sendScript;
  $('btnRun').onclick = runScript;
  $('btnCheck').onclick = checkAndRun;

  setStatus('点「连接设备」开始（Chrome/Edge，需 localhost）');
  requestAnimationFrame(frame);
})();
