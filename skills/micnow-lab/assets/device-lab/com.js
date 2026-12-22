'use strict';

const byId = (id) => document.getElementById(id);
const setText = (id, value) => { byId(id).textContent = value; };
const commandNames = {'device.info':'读取设备信息','device.capabilities':'读取设备能力','device.status':'读取设备状态','config.get':'读取设备配置','config.set':'保存设备配置','config.verify':'回读核验','speak.press':'按下 Speak','speak.release':'松开 Speak','speak.test':'模拟试按 Speak','lab.snapshot':'同步页面状态','lab.scenario':'切换异常场景'};
let state = null;
let token = '';
let online = false;
let busy = false;
let polling = false;
let logPaused = false;
let logSignature = '';
let configDirty = false;
let scenarioDirty = false;
let platform = null;
let draftSkills = [];
let platformDirty = false;
let editedId = null;
let toastTimer;

function errorMessage(payload) {
  return payload?.error?.message || payload?.result?.error?.message || '操作未完成，请查看当前状态。';
}
function showError(message) { setText('error-message', message); byId('error-banner').hidden = false; }
function toast(message) { setText('toast', message); byId('toast').hidden = false; clearTimeout(toastTimer); toastTimer = setTimeout(() => { byId('toast').hidden = true; }, 3500); }
function result(title, message, failure = false) { setText('result-title', title); setText('result-message', message); byId('action-result').classList.toggle('error', failure); }
function applyEnvelope(payload) {
  if (payload.token) token = payload.token;
  if (payload.state) { state = payload.state; online = true; render(); }
}
function updateDisabled() {
  document.querySelectorAll('[data-device-action]').forEach((button) => { button.disabled = busy || !online; });
  byId('speak-test').disabled = busy || !online || !state?.verification?.config || !state?.connection?.connected;
  byId('save-skill').disabled = busy || !online || !platform || !platformDirty;
  byId('rollback-skill').disabled = busy || !online || !platform || !platform.history_count || platformDirty || !!editedId || editorHasContent();
  byId('reload-skill').disabled = busy;
  byId('stage-skill').disabled = busy || !platform;
  byId('discard-skill').disabled = busy || (!platformDirty && !editorHasContent());
  byId('clear-skill-editor').disabled = busy;
  document.querySelectorAll('#skill-list button, #skill-form input, #skill-form textarea').forEach((control) => { control.disabled = busy || !platform || (control.id === 'skill-id' && !!editedId); });
  document.querySelectorAll('#config-form select, #scenario').forEach((control) => { control.disabled = busy; });
}
async function loadState() {
  if (polling || busy) return;
  polling = true;
  try {
    const response = await fetch('/api/state', {cache:'no-store'});
    const payload = await response.json();
    if (!response.ok || !payload.ok) throw new Error(errorMessage(payload));
    applyEnvelope(payload);
  } catch (error) {
    online = false;
    setText('connection-state', '本地服务未连接');
    byId('connection-state').className = 'connection-state offline';
    setText('device-status', '状态待确认');
    byId('device-led').setAttribute('fill', '#7b8577');
    showError('本地连接服务未回应。保持连接程序运行后，点击重新读取。');
  } finally { polling = false; updateDisabled(); }
}
async function post(path, data) {
  if (!online || !token) throw new Error('请先连接本地服务。');
  const response = await fetch(path, {method:'POST', headers:{'Content-Type':'application/json','X-MicNow-Token':token}, body:JSON.stringify({...data,source:'web'})});
  const payload = await response.json();
  applyEnvelope(payload);
  if (!response.ok || !payload.ok) throw new Error(errorMessage(payload));
  return payload;
}
function command(name, args = {}) { return post('/api/command', {id:'web-' + (crypto.randomUUID ? crypto.randomUUID() : Date.now().toString(36)),command:name,args}); }
async function run(action) {
  if (busy) return;
  busy = true; byId('error-banner').hidden = true; updateDisabled();
  try { await action(); }
  catch (error) { showError(error.message); result('本次操作未通过', error.message, true); }
  finally { busy = false; updateDisabled(); await loadState(); }
}
function byteLabel(value) { return typeof value === 'number' ? value.toLocaleString('zh-CN') + ' B' : '—'; }
function clock(at) { const date = new Date(at * 1000); return Number.isNaN(date.getTime()) ? '—' : date.toLocaleTimeString('zh-CN',{hour12:false,hour:'2-digit',minute:'2-digit',second:'2-digit'}); }

function render() {
  const connected = !!state.connection?.connected;
  setText('connection-state', connected ? '模拟设备已连接' : '模拟设备已断开');
  byId('connection-state').className = 'connection-state ' + (connected ? 'connected' : 'offline');
  setText('device-status', !connected ? '已断开' : state.speak?.active ? '模拟 Speak 已按下' : '等待操作');
  byId('device-led').setAttribute('fill', !connected ? '#7b8577' : state.speak?.active ? '#f08755' : '#d9eb9a');
  const communication = state.communication;
  const transport = communication?.kind || state.connection?.transport;
  setText('transport-name', transport === 'pty' ? 'PTY 虚拟串口' : transport === 'pipe' ? '进程管道 · 非串口' : '等待通道');
  setText('chain-transport', transport === 'pty' ? 'PTY 虚拟串口' : transport === 'pipe' ? '进程管道' : '虚拟串口');
  setText('endpoint', communication?.endpoint || state.connection?.endpoint || '—');
  setText('protocol', communication?.protocol || state.protocol_version || '—');
  setText('config-revision', state.revision ?? '—');
  const stats = communication?.stats || {};
  const hasTraffic = (stats.tx_frames || 0) > 0 && (stats.rx_frames || 0) > 0;
  setText('channel-evidence-icon', hasTraffic ? '✓' : '—');
  byId('channel-evidence-icon').classList.toggle('neutral', !hasTraffic);
  setText('channel-evidence', hasTraffic ? '已收到本地字节通道记录' : '等待本地字节通道返回记录');
  setText('tx-bytes', byteLabel(stats.tx_bytes)); setText('rx-bytes', byteLabel(stats.rx_bytes));
  setText('tx-frames', typeof stats.tx_frames === 'number' ? stats.tx_frames + ' 帧 · 含换行字节' : '等待传输统计');
  setText('rx-frames', typeof stats.rx_frames === 'number' ? stats.rx_frames + ' 帧 · 含换行字节' : '等待传输统计');
  const latest = state.commands?.[state.commands.length - 1];
  setText('roundtrip', typeof latest?.roundtrip_ms === 'number' ? latest.roundtrip_ms.toFixed(1) + ' ms' : '—');
  setText('roundtrip-command', latest ? commandNames[latest.command] || latest.command : '暂无主动操作');
  const errorCount = (stats.timeouts || 0) + (stats.decode_errors || 0) + (stats.unmatched_responses || 0);
  setText('error-total', communication ? errorCount : '—');
  setText('error-breakdown', `超时 ${stats.timeouts || 0} · 解帧 ${stats.decode_errors || 0} · 不匹配 ${stats.unmatched_responses || 0}`);
  byId('error-metric').classList.toggle('alert', errorCount > 0);
  byId('config-status').classList.toggle('success', !!state.verification?.config);
  setText('config-status', state.verification?.config ? '回读已核验' : '尚未核验');
  setText('speak-state', !connected ? '设备断开，等待恢复' : state.speak?.active ? '模拟采音状态：开启' : state.verification?.trial ? '模拟试按已通过' : '模拟采音状态：关闭');
  if (!configDirty) {
    if (['hold','toggle'].includes(state.config?.speak_mode)) byId('speak-mode').value = state.config.speak_mode;
    const shortcut = state.config?.shortcut;
    if (shortcut && ![...byId('shortcut').options].some((item) => item.value === shortcut)) {
      const option = document.createElement('option'); option.value = shortcut; option.textContent = shortcut; byId('shortcut').append(option);
    }
    if (shortcut) byId('shortcut').value = shortcut;
  }
  if (!scenarioDirty) byId('scenario').value = ['ready','disconnected','write-timeout','readback-mismatch'].includes(state.scenario) ? state.scenario : 'ready';
  if (!logPaused) renderFrames(communication);
  updateDisabled();
}

function renderFrames(communication, force = false) {
  const direction = byId('log-filter').value;
  const allFrames = communication?.frames || [];
  const txCommands = new Map(allFrames.filter((frame) => frame.direction === 'tx').map((frame) => [frame.request_id,frame.command]));
  const frames = allFrames.filter((frame) => direction === 'all' || (direction === 'actions' ? (frame.command || txCommands.get(frame.request_id)) !== 'lab.snapshot' : frame.direction === direction));
  const signature = JSON.stringify([state.session_id, direction, allFrames.at(-1)?.seq, frames.length]);
  if (!force && signature === logSignature) return;
  logSignature = signature;
  const opened = new Set([...byId('frames').querySelectorAll('details[open]')].map((item) => item.dataset.seq));
  byId('frames').replaceChildren();
  setText('log-count', frames.length ? `${frames.length} 条报文${logPaused ? ' · 显示已暂停' : ''}` : '暂无匹配报文');
  setText('frame-limit', communication?.frame_limit || 80);
  if (!frames.length) { const empty = document.createElement('div'); empty.className = 'empty'; empty.textContent = direction === 'actions' ? '近期没有主动操作报文。点击“读取设备”，或切换“全部”查看后台同步。' : '近期没有匹配报文。'; byId('frames').append(empty); return; }
  frames.slice().reverse().forEach((frame) => {
    const row = document.createElement('details'); row.className = 'frame'; row.dataset.seq = String(frame.seq); row.open = opened.has(String(frame.seq));
    const summary = document.createElement('summary');
    const directionBadge = document.createElement('span'); directionBadge.className = 'direction ' + (frame.direction === 'rx' ? 'rx' : '') + (['decode-error','oversize','incomplete'].includes(frame.status) ? ' error' : ''); directionBadge.textContent = frame.direction.toUpperCase();
    const main = document.createElement('span');
    const title = document.createElement('span'); title.className = 'frame-title';
    const name = frame.command || txCommands.get(frame.request_id); title.textContent = name ? (commandNames[name] || name) : frame.status === 'received' ? '设备回执' : frame.status;
    const sub = document.createElement('span'); sub.className = 'frame-subtitle'; sub.textContent = `#${frame.seq} · ${frame.request_id || '无请求标识'} · ${frame.status}`;
    main.append(title,sub);
    const side = document.createElement('span'); side.className = 'frame-side'; side.textContent = clock(frame.at);
    const count = document.createElement('small'); count.textContent = `${frame.byte_count} B`; side.append(count);
    summary.append(directionBadge,main,side);
    const raw = document.createElement('pre'); raw.textContent = frame.text + (frame.truncated ? '\n…显示已截断；字节数仍为实际统计。' : '');
    row.append(summary,raw); byId('frames').append(row);
  });
}

async function readDevice() {
  result('正在读取设备', '等待模拟设备返回能力与配置。');
  await command('device.info'); await command('device.capabilities'); await command('config.get');
  result('设备读取完成', '设备信息、能力与当前配置均已回执。读取成功不等于配置已核验。');
}
byId('read-device').addEventListener('click', () => run(readDevice));
byId('config-form').addEventListener('change', () => { configDirty = true; });
byId('config-form').addEventListener('submit', (event) => {
  event.preventDefault();
  run(async () => {
    const shortcut = byId('shortcut').value;
    const speakMode = byId('speak-mode').value;
    result('正在保存并回读', '等待设备回执，随后核对实际配置。');
    const saved = await post('/api/setup',{id:'web-setup-' + Date.now(),shortcut,speak_mode:speakMode,target_app:state.config.target_app || 'codex'});
    configDirty = false; render();
    const recovered = saved.result?.result?.timeout_reconciled;
    result(recovered ? '回执超时，已通过回读确认' : '配置已回读核验', `${recovered ? '未重复写入。' : ''}当前为${speakMode === 'hold' ? '按住说' : '按两次'}，快捷键 ${byId('shortcut').selectedOptions[0].textContent}。`);
  });
});
byId('speak-test').addEventListener('click', () => run(async () => {
  result('正在模拟试按', '实际发送按键与试说命令，等待设备回执。');
  const mode = state.config.speak_mode;
  if (mode === 'hold' && state.speak?.active) await command('speak.release');
  if (!state.speak?.active) { await command('speak.press'); await command('speak.release'); }
  if (mode === 'toggle' && state.speak?.active) { await command('speak.press'); await command('speak.release'); }
  await command('speak.test');
  result('模拟试按已通过', '按键命令与预置反馈均已回执；没有采集真实声音。');
}));
byId('apply-scenario').addEventListener('click', () => run(async () => {
  const name = byId('scenario').value;
  await command('lab.scenario',{name});
  scenarioDirty = false; render();
  result('模拟场景已切换', name === 'ready' ? '已恢复正常连接。请重新保存并回读核验。' : '接下来读取或保存配置，观察异常回执。');
}));
byId('scenario').addEventListener('change', () => { scenarioDirty = true; });
byId('pause-log').addEventListener('click', () => {
  logPaused = !logPaused; byId('pause-log').setAttribute('aria-pressed', String(logPaused));
  setText('pause-log', logPaused ? '继续显示' : '暂停显示');
  if (!logPaused) renderFrames(state?.communication,true);
  else setText('log-count', '显示已暂停 · 后台仍在收发');
});
byId('log-filter').addEventListener('change', () => { if (!logPaused) renderFrames(state?.communication,true); });
byId('dismiss').addEventListener('click', () => { byId('error-banner').hidden = true; });
byId('retry').addEventListener('click', async () => { byId('error-banner').hidden = true; await loadState(); });

function editorHasContent() { return ['skill-id','skill-name','skill-description','skill-instructions'].some((id) => byId(id).value.trim()); }
function dirtyNotice() {
  setText('skill-dirty', platformDirty ? '列表有修改，尚未写入平台 Skill' : editorHasContent() ? '编辑内容尚未加入待保存列表' : '与已保存版本一致');
  setText('skill-count', `${draftSkills.length} / 5`); updateDisabled();
}
function clearEditor() {
  ['skill-id','skill-name','skill-description','skill-instructions'].forEach((id) => { byId(id).value = ''; });
  editedId = null; byId('skill-id').disabled = false; setText('stage-skill','加入待保存列表'); dirtyNotice();
}
function renderSkillList() {
  const container = byId('skill-list'); container.replaceChildren();
  if (!draftSkills.length) { const empty = document.createElement('div'); empty.className = 'empty'; empty.textContent = '还没有自定义任务。'; container.append(empty); }
  draftSkills.forEach((skill) => {
    const item = document.createElement('div'); item.className = 'skill-item';
    const main = document.createElement('div'); main.className = 'skill-item-main';
    const name = document.createElement('strong'); name.textContent = skill.name;
    const id = document.createElement('small'); id.textContent = skill.id; main.append(name,id);
    const edit = document.createElement('button'); edit.type = 'button'; edit.textContent = '编辑'; edit.setAttribute('aria-label','编辑 ' + skill.name);
    edit.addEventListener('click', () => {
      editedId = skill.id; byId('skill-id').value = skill.id; byId('skill-id').disabled = true;
      byId('skill-name').value = skill.name; byId('skill-description').value = skill.description; byId('skill-instructions').value = skill.instructions;
      setText('stage-skill','更新待保存列表'); dirtyNotice(); byId('skill-name').focus();
    });
    const remove = document.createElement('button'); remove.type = 'button'; remove.className = 'delete'; remove.textContent = '移除'; remove.setAttribute('aria-label','从待保存列表移除 ' + skill.name);
    remove.addEventListener('click', () => {
      draftSkills = draftSkills.filter((entry) => entry.id !== skill.id); platformDirty = true;
      if (editedId === skill.id) clearEditor(); renderSkillList(); dirtyNotice();
    });
    item.append(main,edit,remove); container.append(item);
  });
  dirtyNotice();
}
function applyPlatform(value, replaceDraft) {
  platform = value;
  setText('skill-version', '工作稿版本 ' + platform.revision);
  setText('skill-path', platform.skill_path || '—');
  setText('skill-base', platform.base_sha256 || '—');
  setText('skill-document', platform.document || '当前工作稿为空。');
  byId('skill-error').hidden = true;
  if (replaceDraft) { draftSkills = (platform.custom_skills || []).map((item) => ({...item})); platformDirty = false; clearEditor(); renderSkillList(); }
  updateDisabled();
}
async function loadPlatform(discard = false) {
  try {
    const response = await fetch('/api/platform-skill',{cache:'no-store'}); const payload = await response.json();
    if (!response.ok || !payload.ok || !payload.platform_skill) throw new Error(errorMessage(payload));
    if (!discard && platform && (platformDirty || editorHasContent()) && payload.platform_skill.revision !== platform.revision) {
      setText('skill-error','工作稿已被其他入口更新，当前编辑内容已保留。请先复制需要保留的内容，再点击“放弃未保存修改”读取新版本。'); byId('skill-error').hidden = false; return;
    }
    applyPlatform(payload.platform_skill, discard || (!platformDirty && !editorHasContent()));
  } catch (error) { setText('skill-error','平台工作稿暂未读到：' + error.message + ' 串口工作台仍可继续使用。'); byId('skill-error').hidden = false; }
}
byId('skill-form').addEventListener('input', dirtyNotice);
byId('skill-form').addEventListener('submit', (event) => {
  event.preventDefault();
  const entry = {id:byId('skill-id').value.trim(),name:byId('skill-name').value.trim(),description:byId('skill-description').value.trim(),instructions:byId('skill-instructions').value.trim()};
  if (Object.values(entry).some((value) => !value)) { toast('请填写完整的任务信息，内容不能只有空格。'); return; }
  const position = draftSkills.findIndex((item) => item.id === entry.id);
  if (position >= 0 && editedId !== entry.id) { toast('此任务标识已存在，请从列表点击编辑。'); return; }
  if (position < 0 && draftSkills.length >= 5) { toast('本轮最多配置 5 项，请先移除一项。'); return; }
  if (position >= 0) draftSkills[position] = entry; else draftSkills.push(entry);
  platformDirty = true; clearEditor(); renderSkillList();
});
byId('clear-skill-editor').addEventListener('click', clearEditor);
byId('save-skill').addEventListener('click', () => run(async () => {
  if (editorHasContent()) { toast('请先将正在编辑的内容加入待保存列表，或清空编辑。'); return; }
  const payload = await post('/api/platform-skill/apply',{expected_revision:platform.revision,custom_skills:draftSkills});
  if (!payload.platform_skill) throw new Error('服务未返回工作稿版本，请重新读取确认。');
  applyPlatform(payload.platform_skill,true); toast('已保存到同一份平台 Skill 工作稿；当前对话需重新读取。');
}));
byId('rollback-skill').addEventListener('click', () => run(async () => {
  const payload = await post('/api/platform-skill/rollback',{expected_revision:platform.revision});
  if (!payload.platform_skill) throw new Error('服务未返回恢复后的版本，请重新读取确认。');
  applyPlatform(payload.platform_skill,true); toast('已恢复上一版内容，并生成新的工作稿版本。');
}));
byId('reload-skill').addEventListener('click', () => loadPlatform());
byId('discard-skill').addEventListener('click', () => run(async () => { await loadPlatform(true); }));

function changeTab(tab, updateHash = true) {
  const name = tab === 'skill' ? 'skill' : 'serial';
  byId('panel-serial').hidden = name !== 'serial'; byId('panel-skill').hidden = name !== 'skill';
  document.querySelectorAll('[data-tab]').forEach((button) => { if (button.dataset.tab === name) button.setAttribute('aria-current','page'); else button.removeAttribute('aria-current'); });
  if (updateHash) history.replaceState(null,'','#' + name);
  if (name === 'skill') loadPlatform();
}
document.querySelectorAll('[data-tab]').forEach((button) => button.addEventListener('click', () => changeTab(button.dataset.tab)));
window.addEventListener('hashchange', () => changeTab(location.hash.slice(1),false));
window.addEventListener('beforeunload', (event) => { if (platformDirty || editorHasContent()) { event.preventDefault(); event.returnValue = ''; } });
changeTab(location.hash.slice(1),false);
loadState();
setInterval(loadState,1800);
