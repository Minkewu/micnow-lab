'use strict';

const $ = (id) => document.getElementById(id);
const KEYS = {key1: '第一键', key2: '第二键', key3: '第三键'};
const ICONS = new Set(['mic', 'summary', 'todos', 'translate', 'email', 'weekly', 'custom', 'enter', 'lock', 'search', 'plus', 'close', 'check', 'chevron', 'copy', 'clock', 'empty']);
const SHORTCUTS = {RightOption: '右 Option', LeftOption: '左 Option', Fn: 'Fn'};
let dashboard = null;
let device = null;
let token = '';
let online = false;
let busy = false;
let polling = false;
let filter = 'all';
let query = '';
let signature = '';
let dialogState = null;
let returnFocus = null;
let returnFocusId = '';
let returnFocusKey = '';
let toastTimer = null;
let undoRevision = null;

function node(tag, className, text) {
  const element = document.createElement(tag);
  if (className) element.className = className;
  if (text !== undefined) element.textContent = String(text);
  return element;
}
function icon(name) {
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  svg.setAttribute('aria-hidden', 'true');
  const use = document.createElementNS('http://www.w3.org/2000/svg', 'use');
  use.setAttribute('href', '#i-' + (ICONS.has(name) ? name : 'custom'));
  svg.append(use);
  return svg;
}
function skillIcon(skill) {
  const name = ICONS.has(skill?.icon) ? skill.icon : 'custom';
  const badge = node('span', 'binding-icon ' + name);
  badge.append(icon(name));
  return badge;
}
function button(label, className, action, accessibleLabel) {
  const control = node('button', className, label);
  control.type = 'button';
  if (accessibleLabel) control.setAttribute('aria-label', accessibleLabel);
  if (action) control.addEventListener('click', action);
  return control;
}
function sourceLabel(skill) { return skill.origin === 'custom' ? '自定义工作稿' : '示例 Skill'; }
function boundKeys(skill) { return ['key2', 'key3'].filter((key) => dashboard?.bindings[key] === skill.id); }
function findSkill(id) { return dashboard?.skills.find((skill) => skill.id === id); }
function getBindingName(key) {
  const id = dashboard?.bindings[key];
  return id ? findSkill(id)?.name || '已移除的 Skill' : '未分配';
}
function currentShortcut() { return SHORTCUTS[device?.config?.shortcut] || device?.config?.shortcut || '尚未设置'; }
function currentMode() { return {hold:'按住说', toggle:'按两次', click:'按一下'}[device?.config?.speak_mode] || '尚未设置'; }
function text(id, value) { $(id).textContent = value; }
function errorText(payload) { return payload?.error?.message || '操作没有完成，请重试。'; }

async function request(path, data) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 6500);
  try {
    const options = {cache: 'no-store', signal: controller.signal};
    if (data !== undefined) {
      options.method = 'POST';
      options.headers = {'Content-Type': 'application/json', 'X-MicNow-Token': token};
      options.body = JSON.stringify({...data, source: 'web'});
    }
    const response = await fetch(path, options);
    const payload = await response.json();
    if (!response.ok || !payload.ok) {
      const error = new Error(errorText(payload));
      error.code = payload?.error?.code;
      error.status = response.status;
      throw error;
    }
    return payload;
  } catch (error) {
    if (!error.status) {
      error.message = '本地服务暂时没有回应。请保持连接程序运行，然后重新连接。';
      error.network = true;
    }
    throw error;
  } finally { clearTimeout(timer); }
}

function showOffline(message) {
  online = false;
  text('error-message', message);
  $('error-banner').hidden = false;
  renderConnection();
  updateControls();
}
function renderConnection() {
  const connected = online && !!device?.connection?.connected;
  $('connection-indicator').className = 'connection-indicator ' + (connected ? 'online' : 'offline');
  text('connection-label', !online ? '本地服务未连接' : connected ? '模拟设备已连接' : '模拟设备已断开');
  text('connection-detail', !online ? '当前状态待确认' : connected ? '无需真实硬件，即可体验配置' : '仍可整理本机的按键分配');
  text('save-state', !online ? '等待重新连接' : busy ? '正在保存' : dashboard ? '已保存到本机' : '正在读取');
}
function renderSpeak() {
  const tool = device?.config?.voice_tool || 'typeless';
  text('voice-tool', tool === 'typeless' ? 'Typeless' : tool);
  text('speak-mode', currentMode());
  text('speak-shortcut', currentShortcut());
}
function updateControls() {
  document.querySelectorAll('[data-online-action]').forEach((control) => {
    control.disabled = busy || !online || (control.hasAttribute('data-catalog-action') && !!dialogState?.stale);
  });
  document.querySelectorAll('.skill-choice, .skill-detail').forEach((control) => { control.disabled = busy || (control.hasAttribute('data-online-action') && !online); });
  $('open-catalog').disabled = busy || !online || !dashboard;
  $('speak-details').disabled = !device || busy;
  $('close-dialog').disabled = busy;
  $('retry-connection').disabled = polling || busy;
  $('undo-action').disabled = busy || !online;
  const save = $('save-binding');
  if (save && dialogState?.kind === 'bind') {
    const selectedAvailable = dialogState.selection === null || !!dialogState.skills.find((item) => item.id === dialogState.selection);
    save.disabled = busy || !online || dialogState.stale || !selectedAvailable || dialogState.selection === dialogState.original;
  }
  $('refresh-dialog').disabled = busy || polling;
  renderConnection();
}
function receiveDashboard(value) {
  // An older GET may finish after a save. Neither registry may move backwards.
  if (dashboard && (value.revision < dashboard.revision || value.platform_revision < dashboard.platform_revision)) return;
  dashboard = value;
  const next = JSON.stringify(value);
  if (next !== signature) {
    signature = next;
    renderBindings();
    renderSkills();
    renderHistory();
  }
  if (dialogState && ['bind', 'catalog'].includes(dialogState.kind) &&
      (dialogState.revision !== value.revision || dialogState.platformRevision !== value.platform_revision)) {
    dialogState.stale = true;
    showDialogError('配置已在其他窗口更新。你的选择已保留，请先读取最新配置再保存。', true);
  }
  updateControls();
}
async function loadState() {
  if (polling || busy) return false;
  polling = true;
  updateControls();
  try {
    const [stateResult, dashboardResult] = await Promise.all([request('/api/state'), request('/api/dashboard')]);
    token = stateResult.token || token;
    if (device?.session_id && stateResult.state.session_id !== device.session_id) {
      dashboard = null; signature = '';
      if (dialogState && ['bind', 'catalog'].includes(dialogState.kind)) {
        dialogState.revision = -1;
        dialogState.stale = true;
      }
    }
    device = stateResult.state;
    online = true;
    $('error-banner').hidden = true;
    renderSpeak();
    receiveDashboard(dashboardResult.dashboard);
    return true;
  } catch (error) {
    showOffline(error.message);
    return false;
  } finally { polling = false; updateControls(); }
}

function renderBindings() {
  for (const key of ['key2', 'key3']) {
    const card = $('binding-' + key);
    const id = dashboard.bindings[key];
    const skill = findSkill(id);
    const missing = !!id && !skill;
    card.classList.toggle('missing', missing);
    const top = node('div', 'key-top');
    top.append(node('span', 'keycap', key === 'key2' ? '2' : '3'), node('span', 'key-purpose', KEYS[key]));
    const main = node('div', 'binding-main');
    const copy = node('div');
    copy.append(node('h3', '', skill?.name || (missing ? 'Skill 已移除' : '未分配')),
      node('p', '', skill?.description || (missing ? '重新选择一个 Skill' : '留给下一件常用的事')));
    main.append(skillIcon(skill || {icon:'empty'}), copy);
    const actions = node('div', 'binding-actions');
    const change = button('更换', 'button secondary', () => openBinding(key), '更换' + KEYS[key] + '的 Skill');
    change.id = 'change-' + key;
    change.dataset.onlineAction = '';
    const preview = button('预览指令', 'button quiet', () => previewBinding(key), '预览' + KEYS[key] + '的指令');
    preview.id = 'preview-' + key;
    if (skill) preview.dataset.onlineAction = ''; else preview.disabled = true;
    actions.append(change, preview);
    card.replaceChildren(top, main);
    if (skill?.availability === 'authorization_required') card.append(node('span', 'binding-tag attention key-authorization', '需连接邮箱'));
    card.append(actions);
  }
}

function renderSkills() {
  if (!dashboard) return;
  const focusId = document.activeElement?.dataset?.focusId;
  const skills = dashboard.skills.filter((skill) => (filter === 'all' || boundKeys(skill).length) &&
    [skill.name, skill.description, skill.category].join(' ').toLowerCase().includes(query.toLowerCase().trim()));
  text('skill-count', dashboard.skills.length);
  $('filter-all').setAttribute('aria-pressed', String(filter === 'all'));
  $('filter-bound').setAttribute('aria-pressed', String(filter === 'bound'));
  const cards = skills.map((skill) => {
    const card = node('article', 'skill-card');
    const top = node('div', 'skill-card-top');
    const title = node('div', 'skill-card-title');
    title.append(node('h3', '', skill.name), node('p', 'skill-source', sourceLabel(skill)));
    const details = button('', 'skill-detail', () => openDetails(skill), '查看' + skill.name + '的详情');
    details.dataset.focusId = 'detail-' + skill.id;
    details.append(icon('chevron'));
    top.append(skillIcon(skill), title, details);
    const bottom = node('div', 'skill-card-bottom');
    const tags = node('div', 'binding-tags');
    const keys = boundKeys(skill);
    if (keys.length) keys.forEach((key) => tags.append(node('span', 'binding-tag', KEYS[key])));
    else tags.append(node('span', 'binding-tag unbound', '尚未绑定'));
    if (skill.availability === 'authorization_required') tags.append(node('span', 'binding-tag attention', '需连接邮箱'));
    const assign = button('分配按键', 'text-button', () => openDestination(skill), '分配' + skill.name + '到按键');
    assign.dataset.onlineAction = '';
    assign.dataset.focusId = 'assign-' + skill.id;
    bottom.append(tags, assign);
    card.append(top, node('p', 'skill-description', skill.description), bottom);
    return card;
  });
  $('skills-grid').replaceChildren(...cards);
  $('skills-empty').hidden = !!skills.length;
  if (!skills.length) {
    text('empty-title', query ? '没有找到匹配的 Skill' : filter === 'bound' ? '还没有绑定 Skill' : '这里还没有 Skill');
    text('empty-description', query ? '试试其他关键词，或查看全部 Skill。' : filter === 'bound' ? '在“全部”中挑一个常用任务，分配到第二键或第三键。' : '点击“添加 Skill”，先选一件你常做的事。');
  }
  // Polling never recreates the search field; restore a focused card action after data updates.
  if (focusId) [...$('skills-grid').querySelectorAll('[data-focus-id]')].find((item) => item.dataset.focusId === focusId)?.focus({preventScroll:true});
  updateControls();
}
function renderHistory() {
  const entries = dashboard.history.slice(0, 3);
  if (!entries.length) {
    $('recent-history').replaceChildren(node('p', 'history-empty', '在按键上点“更换”，开始你的第一次调整。'));
    return;
  }
  $('recent-history').replaceChildren(...entries.map((entry) => {
    const row = node('div', 'history-row');
    const date = new Date(typeof entry.at === 'number' ? entry.at * 1000 : entry.at);
    const time = node('time', '', Number.isNaN(date.getTime()) ? '刚刚' : date.toLocaleTimeString('zh-CN', {hour:'2-digit', minute:'2-digit', hour12:false}));
    if (!Number.isNaN(date.getTime())) { time.dateTime = date.toISOString(); time.title = date.toLocaleString('zh-CN'); }
    row.append(time, node('span', '', entry.message), node('small', '', entry.source === 'agent' ? '由 AI 调整' : '看板调整'));
    return row;
  }));
}

function startDialog(kind, title, eyebrow) {
  const wasOpen = $('action-dialog').open;
  if (!wasOpen) {
    returnFocus = document.activeElement;
    returnFocusId = returnFocus?.id || '';
    returnFocusKey = returnFocus?.dataset?.focusId || '';
  }
  dialogState = {kind};
  text('dialog-title', title);
  text('dialog-eyebrow', eyebrow);
  $('dialog-body').replaceChildren();
  $('dialog-footer').replaceChildren();
  $('dialog-footer').hidden = false;
  $('dialog-error').hidden = true;
  $('refresh-dialog').hidden = true;
  if (!wasOpen) $('action-dialog').showModal();
  $('dialog-body').scrollTop = 0;
}
function showDialogError(message, refresh = false) {
  text('dialog-error-message', message);
  $('dialog-error').hidden = false;
  $('refresh-dialog').hidden = !refresh;
}
function closeDialog() { $('action-dialog').close(); }
function searchInput(placeholder, id, handler) {
  const label = node('label', 'search-field');
  const input = node('input');
  input.type = 'search'; input.id = id; input.placeholder = placeholder;
  input.autocomplete = 'off'; input.setAttribute('aria-label', placeholder);
  input.addEventListener('input', () => handler(input.value));
  label.append(icon('search'), input);
  return label;
}

function openBinding(key, preselection) {
  if (!dashboard || !online || busy) return;
  startDialog('bind', '更换' + KEYS[key] + '的 Skill', '我的按键');
  Object.assign(dialogState, {key, selection: preselection === undefined ? dashboard.bindings[key] : preselection,
    original: dashboard.bindings[key], revision: dashboard.revision, platformRevision: dashboard.platform_revision,
    skills: dashboard.skills.slice(), search:'', stale:false});
  $('dialog-body').append(node('p', 'dialog-intro', '选择一个常用任务，保存后就能在看板上看到新的分配。'),
    searchInput('搜索可绑定的 Skill', 'binding-search', (value) => { dialogState.search = value; renderBindingChoices(); }),
    node('div', 'choice-list'));
  $('dialog-body').querySelector('.choice-list').id = 'binding-choices';
  const summary = node('p', 'dialog-selection'); summary.id = 'selection-summary';
  const save = button('保存更换', 'button primary', saveBinding); save.id = 'save-binding';
  $('dialog-footer').append(summary, save);
  renderBindingChoices();
  $('binding-search').focus({preventScroll:true});
}
function choice(skill, selected, handler) {
  const control = button('', 'skill-choice', handler);
  control.setAttribute('aria-pressed', String(selected));
  const copy = node('span', 'choice-copy');
  copy.append(node('strong', '', skill.name), node('p', '', skill.description));
  if (skill.id) copy.append(node('small', '', sourceLabel(skill) + (skill.availability === 'authorization_required' ? ' · 需连接邮箱' : '')));
  const radio = node('span', 'choice-radio'); radio.append(icon('check'));
  control.append(skillIcon(skill), copy, radio);
  return control;
}
function renderBindingChoices() {
  if (dialogState?.kind !== 'bind') return;
  const draft = dialogState;
  const visible = draft.skills.filter((skill) => [skill.name, skill.description].join(' ').toLowerCase().includes(draft.search.toLowerCase().trim()));
  const controls = visible.map((skill) => choice(skill, draft.selection === skill.id, () => selectBinding(skill.id)));
  if (!visible.length) controls.push(node('p', 'no-choices', '没有找到匹配的 Skill，试试其他关键词。'));
  const unbind = choice({name:'暂不绑定 Skill', description:'清空这个按键的任务，之后可以再添加。', icon:'empty'}, draft.selection === null, () => selectBinding(null));
  unbind.classList.add('unbind-choice');
  controls.push(unbind);
  $('binding-choices').replaceChildren(...controls);
  updateBindingSummary();
}
function selectBinding(id) {
  dialogState.selection = id;
  // Keep keyboard focus on the selected choice, without replacing the search input.
  const choices = [...$('binding-choices').querySelectorAll('.skill-choice')];
  const visible = dialogState.skills.filter((skill) => [skill.name, skill.description].join(' ').toLowerCase().includes(dialogState.search.toLowerCase().trim()));
  choices.forEach((control, index) => control.setAttribute('aria-pressed', String(index < visible.length ? visible[index].id === id : id === null)));
  updateBindingSummary();
}
function updateBindingSummary() {
  const draft = dialogState;
  if (draft?.kind !== 'bind') return;
  const selected = draft.skills.find((skill) => skill.id === draft.selection);
  text('selection-summary', draft.selection === null ? KEYS[draft.key] + '将暂不绑定 Skill。' :
    selected ? KEYS[draft.key] + '将使用「' + selected.name + '」。' : '原来的 Skill 已移除，请选择一个新的任务。');
  updateControls();
}
async function saveBinding() {
  if (!dialogState || busy) return;
  const draft = dialogState;
  const key = draft.key;
  const selection = draft.selection;
  const name = draft.skills.find((skill) => skill.id === selection)?.name;
  await mutate('/api/dashboard/bind', {expected_revision:draft.revision, key, skill_id:selection}, (payload) => {
    closeDialog();
    receiveDashboard(payload.dashboard);
    showToast(KEYS[key] + (selection ? '已更换为「' + name + '」' : '已解除绑定') + ' · 已保存到本机', payload.dashboard);
  });
}

function openDestination(skill) {
  if (!online || busy) return;
  startDialog('destination', '把「' + skill.name + '」放在哪个按键？', '分配 Skill');
  $('dialog-body').append(node('p', 'dialog-intro', 'Speak 保留语音入口，第一键保留 Enter。其他两个按键可以自由分配。'));
  for (const key of ['key2','key3']) {
    const control = choice({name:KEYS[key], description:'当前：' + getBindingName(key), icon:key === 'key2' ? 'summary' : 'todos'}, dashboard.bindings[key] === skill.id, () => openBinding(key, skill.id));
    control.classList.add('destination-choice'); control.dataset.onlineAction = '';
    $('dialog-body').append(control);
  }
  $('dialog-footer').hidden = true;
  updateControls();
  $('dialog-body').querySelector('button')?.focus({preventScroll:true});
}

function openCatalog() {
  if (!dashboard || !online || busy) return;
  startDialog('catalog', '添加一件常做的事', 'Skill 小目录');
  Object.assign(dialogState, {revision:dashboard.revision, platformRevision:dashboard.platform_revision, stale:false});
  renderCatalog();
}
function renderCatalog() {
  $('dialog-body').replaceChildren(node('p', 'dialog-intro', '先把任务放进“我的 Skill”，再分配到喜欢的按键。'));
  for (const skill of dashboard.catalog) {
    const item = node('article', 'catalog-item');
    const top = node('div', 'skill-card-top');
    const copy = node('div', 'skill-card-title');
    copy.append(node('h3', '', skill.name), node('p', 'skill-source', sourceLabel(skill)));
    top.append(skillIcon(skill), copy);
    const add = button('添加到我的 Skill', 'button secondary', () => addSkill(skill));
    add.dataset.onlineAction = ''; add.dataset.catalogAction = '';
    add.disabled = busy || !online || dialogState.stale;
    item.append(top, node('p', 'skill-description', skill.description));
    if (skill.availability === 'authorization_required') item.append(node('p', 'catalog-note authorization-note', '需在 Agent 中连接并授权邮箱。本地体验只保存配置。'));
    item.append(add);
    $('dialog-body').append(item);
  }
  if (!dashboard.catalog.length) $('dialog-body').append(node('p', 'no-choices', '这批示例 Skill 都已添加。回到看板，为它们分配按键吧。'));
  $('dialog-body').append(node('p', 'catalog-note', '这里添加的是 MicNow 示例配置，尚未安装第三方服务，也不会执行外部任务。'));
  $('dialog-footer').replaceChildren(button('返回我的看板', 'button primary', () => { if (!busy) closeDialog(); }));
  updateControls();
}
async function addSkill(skill) {
  if (busy || dialogState?.stale) return;
  const revision = dialogState.revision;
  await mutate('/api/dashboard/add', {expected_revision:revision, skill_id:skill.id}, (payload) => {
    closeDialog();
    receiveDashboard(payload.dashboard);
    showToast('已添加「' + skill.name + '」· 已保存到本机', payload.dashboard);
  });
}

function openDetails(skill, preview) {
  startDialog('detail', preview ? '预览' + KEYS[preview.key] + '的指令' : skill.name, preview ? '仅预览 · 未发送' : 'Skill 详情');
  const header = node('div', 'detail-intro');
  const labels = node('div');
  labels.append(node('h3', '', skill.name), node('p', '', sourceLabel(skill)));
  header.append(skillIcon(skill), labels);
  const instruction = node('div', 'instruction-card', preview?.instructions || skill.instructions || '暂无指令内容。');
  instruction.id = 'instruction-text'; instruction.tabIndex = 0;
  $('dialog-body').append(header, node('p', 'detail-description', skill.description || '这段指令会描述要交给 AI 的任务。'),
    node('p', 'detail-label', '准备交给 AI 的指令'), instruction);
  if (skill.availability === 'authorization_required' || preview?.availability === 'authorization_required') {
    $('dialog-body').append(node('p', 'detail-note attention', '实际使用前，需要在目标 Agent 中连接并授权邮箱。本看板不会读取或发送邮件。'));
  }
  $('dialog-body').append(node('p', 'detail-note', preview?.notice || '这是本地配置预览，没有发送给 Agent，也没有执行任务。'));
  const copy = button('复制指令', 'button primary', () => copyInstruction(instruction.textContent));
  copy.prepend(icon('copy'));
  const result = node('p'); result.id = 'copy-result'; result.setAttribute('role', 'status');
  $('dialog-footer').append(copy, result);
  copy.focus({preventScroll:true});
}
async function previewBinding(key) {
  if (busy || !online) return;
  busy = true; updateControls();
  try {
    const payload = await request('/api/dashboard/preview', {key});
    if (payload.dashboard) receiveDashboard(payload.dashboard);
    const preview = payload.preview;
    const skill = {...(findSkill(preview.skill_id) || {origin:preview.skill_id?.startsWith('custom:') ? 'custom' : 'demo', icon:'custom'}), name:preview.name, instructions:preview.instructions};
    openDetails(skill, preview);
  } catch (error) { handleActionError(error); }
  finally { busy = false; updateControls(); }
}
async function copyInstruction(value) {
  const instruction = $('instruction-text');
  const result = $('copy-result');
  try {
    await navigator.clipboard.writeText(value);
    if (result?.isConnected) result.textContent = '指令已复制，尚未发送。';
  } catch (_) {
    if (!instruction?.isConnected || !result?.isConnected) return;
    const range = document.createRange(); range.selectNodeContents(instruction);
    const selection = window.getSelection(); selection.removeAllRanges(); selection.addRange(range);
    result.textContent = '已选中指令，请按系统复制快捷键。';
  }
}
function openSpeak() {
  if (!device) return;
  startDialog('speak', 'Speak，专注于表达', '语音入口');
  $('dialog-body').append(node('p', 'detail-description', '用 Speak 输入想法，再用其他按键选择常用任务。语音快捷键独立保留，更换 Skill 不会改变它。'));
  const rows = [['语音工具', device.config?.voice_tool === 'typeless' ? 'Typeless' : device.config?.voice_tool || '尚未设置'], ['使用方式', currentMode()], ['当前快捷键', currentShortcut()]];
  for (const [label,value] of rows) { const row = node('div', 'setting-detail'); row.append(node('span','',label), node('strong','',value)); $('dialog-body').append(row); }
  $('dialog-body').append(node('p', 'detail-note', '当前为模拟设备配置。本页不会启动真实麦克风或控制 Typeless。'));
  $('dialog-footer').append(button('知道了', 'button primary', closeDialog));
}

function handleActionError(error) {
  if (error.network) showOffline(error.message);
  const conflict = error.status === 409 || error.code === 'REVISION_CONFLICT';
  if (conflict && dialogState) dialogState.stale = true;
  if ($('action-dialog').open) showDialogError(conflict ? '其他窗口刚刚更新了配置。你的选择已保留，请读取最新配置后再保存。' : error.message, conflict);
  else {
    text('error-message', conflict ? '配置已有新的调整，本次操作未覆盖它。请查看最新分配后再操作。' : error.message);
    $('error-banner').hidden = false;
  }
}
async function mutate(path, data, success) {
  if (busy || !online) return false;
  busy = true; updateControls();
  try {
    const payload = await request(path, data);
    if (dialogState) $('dialog-error').hidden = true;
    success(payload);
    return true;
  } catch (error) { handleActionError(error); return false; }
  finally { busy = false; updateControls(); }
}
async function refreshDialog() {
  const draft = dialogState;
  if (!draft || busy || polling) return;
  const loaded = await loadState();
  if (!loaded || dialogState !== draft) return;
  Object.assign(draft, {revision:dashboard.revision, platformRevision:dashboard.platform_revision, stale:false});
  $('dialog-error').hidden = true;
  if (draft.kind === 'bind') {
    draft.skills = dashboard.skills.slice();
    draft.original = dashboard.bindings[draft.key];
    renderBindingChoices();
    if (draft.selection !== null && !draft.skills.some((skill) => skill.id === draft.selection)) showDialogError('你选择的 Skill 已被移除，请重新选择。');
    else text('selection-summary', '已读取最新配置。' + $('selection-summary').textContent);
  } else if (draft.kind === 'catalog') renderCatalog();
  updateControls();
}
function showToast(message, state) {
  clearTimeout(toastTimer);
  text('toast-message', message);
  undoRevision = state?.can_undo ? state.revision : null;
  $('undo-action').hidden = undoRevision === null;
  $('toast').hidden = false;
  toastTimer = setTimeout(() => { $('toast').hidden = true; }, 9000);
}
async function undo() {
  if (undoRevision === null || busy) return;
  const expected = undoRevision;
  const saved = await mutate('/api/dashboard/undo', {expected_revision:expected}, (payload) => {
    receiveDashboard(payload.dashboard);
    showToast('已撤销上次调整 · 已保存到本机');
  });
  if (!saved && online) {
    const message = $('error-message').textContent;
    await loadState();
    text('error-message', message);
    $('error-banner').hidden = false;
    showToast('本次撤销未完成，请查看最新按键分配。');
  }
}

$('skill-search').addEventListener('input', (event) => { query = event.target.value; renderSkills(); });
$('filter-all').addEventListener('click', () => { filter = 'all'; renderSkills(); });
$('filter-bound').addEventListener('click', () => { filter = 'bound'; renderSkills(); });
$('clear-filters').addEventListener('click', () => { query = ''; filter = 'all'; $('skill-search').value = ''; renderSkills(); });
$('open-catalog').addEventListener('click', openCatalog);
$('speak-details').addEventListener('click', openSpeak);
$('close-dialog').addEventListener('click', closeDialog);
$('action-dialog').addEventListener('cancel', (event) => { if (busy) event.preventDefault(); });
$('action-dialog').addEventListener('close', () => {
  dialogState = null;
  const fallback = returnFocusId ? $(returnFocusId) : [...document.querySelectorAll('[data-focus-id]')].find((item) => item.dataset.focusId === returnFocusKey);
  (returnFocus?.isConnected ? returnFocus : fallback || $('open-catalog')).focus({preventScroll:true});
});
$('refresh-dialog').addEventListener('click', refreshDialog);
$('retry-connection').addEventListener('click', loadState);
$('undo-action').addEventListener('click', undo);
$('dismiss-toast').addEventListener('click', () => { $('toast').hidden = true; clearTimeout(toastTimer); });
document.addEventListener('visibilitychange', () => { if (!document.hidden) loadState(); });
loadState();
setInterval(() => { if (!document.hidden) loadState(); }, 3000);

// This is the same setup job the Agent starts through device_client.py.
let setupSnapshot = null;
let setupBusy = false;
const setupCard = node('section', 'setup-progress-card');
setupCard.hidden = true;
document.querySelector('.bindings-section').before(setupCard);
const hostCard = node('section', 'setup-progress-card host-inspection-card');
hostCard.hidden = true;
setupCard.before(hostCard);
function renderHostInspection(host) {
  if (!host) {hostCard.hidden=true;return;}
  const signature=JSON.stringify(host);
  if(hostCard.dataset.signature===signature)return;
  const expanded=hostCard.querySelector('details')?.open;
  hostCard.dataset.signature=signature;hostCard.hidden=false;hostCard.replaceChildren();
  const header=node('div','section-heading');
  header.append(node('h2','',host.settings.status==='read'?'已读取 Typeless，真机待测试':'Typeless 检测需要核对'),node('span','local-badge','本机只读检测'));
  hostCard.append(header);
  const ui=host.ui_observation, settings=host.settings;
  const row=(key,value,source)=>{const item=node('div','host-evidence-row');item.append(node('span','',key),node('strong','',value),node('small','',source));return item;};
  hostCard.append(row('软件',host.software.status==='installed'?'Typeless '+host.software.version:'尚未确认','本机应用信息'),
    row('听写快捷键',settings.shortcuts.join(' / ')||'尚未确认','设置文件读取'),
    row('使用方式',ui?({toggle:'按一下开始，再按一下结束',hold:'按住说，松开结束'}[ui.dictation_mode]||'尚未确认'):'尚未确认','Agent 上次界面核对'),
    row('麦克风选择',ui?.microphone_label||'尚未确认','Agent 上次界面核对'));
  const permission=value=>({granted:'已开启',denied:'未开启'}[value]||'尚未确认');
  hostCard.append(row('Typeless 权限',`麦克风 ${permission(ui?.microphone_permission)} · 辅助功能 ${permission(ui?.accessibility_permission)}`,'系统权限上次核对'));
  hostCard.append(node('p','detail-note','未修改 Typeless；真实设备收音与出字仍待试说验证。'));
  const details=node('details','detail-note');details.open=!!expanded;
  details.append(node('summary','','来源与核对时间'),node('p','','文件读取：'+new Date(host.inspected_at).toLocaleString()));
  if(settings.saved_microphone)details.append(node('p','','文件保存的麦克风：'+settings.saved_microphone.label+'。保存值不代表当前收音设备。'));
  if(ui)details.append(node('p','','界面核对：'+new Date(ui.observed_at).toLocaleString()+'。重新读取文件不会刷新权限核对时间。'));
  hostCard.append(details,button('重新读取 Typeless 设置','button secondary',async()=>{try{await request('/api/agent-setup/inspect-typeless',{});await loadSetupProgress();}catch(error){handleActionError(error);}}));
}
async function loadSetupProgress() {
  try {
    const value = await request('/api/agent-setup');
    setupSnapshot = value;
    renderHostInspection(value.host_inspection);
    if (!value.run) return;
    const run = value.run;
    setupCard.hidden = false;
    const status = run.current === false ? '设置已变化，请重新检查' : ({running:'正在配置模拟设备',completed:'模拟配置完成',blocked:'配置需要处理',cancelled:'配置已停止'}[run.status]);
    const signature = JSON.stringify([run, setupBusy]);
    if (setupCard.dataset.signature === signature) return;
    setupCard.dataset.signature = signature;
    setupCard.replaceChildren();
    const header = node('div', 'section-heading');
    header.append(node('h2', '', status), node('span', 'local-badge', (run.host === 'codex' ? 'Codex 发起 · ' : '') + '本地模拟'));
    setupCard.append(header);
    const list = node('ol', 'setup-progress-list');
    run.steps.forEach(step => {
      const row = node('li', 'is-' + step.status);
      row.append(node('span', 'setup-step-mark', step.status === 'done' ? '✓' : step.status === 'running' ? '…' : '○'), node('strong', '', step.label));
      if (step.note) row.append(node('span', '', step.note));
      list.append(row);
    });
    setupCard.append(list);
    if (run.error) setupCard.append(node('p', 'detail-note', run.error.message));
    setupCard.append(node('p', 'detail-note', '真实收音、软件安装和外部 App 尚未验证。'));
    const again = button(run.status === 'running' ? '停止配置' : '重新检查', 'button secondary', async () => {
      if (setupBusy) return;
      setupBusy = true;
      again.disabled = true;
      try {
        if (run.status === 'running') await request('/api/agent-setup/cancel', {id:run.id});
        else await request('/api/agent-setup/start', {id:crypto.randomUUID(),session_id:value.current.session_id,expected_revision:value.current.revision,host:'local'});
      } catch (error) { handleActionError(error); }
      finally { setupBusy = false; await loadSetupProgress(); }
    });
    setupCard.append(again);
  } catch {
    if(!hostCard.hidden){hostCard.replaceChildren(node('h2','','本机检测连接中断'),node('p','','恢复连接后重新读取。'));delete hostCard.dataset.signature;}
    if (!setupCard.hidden) {
      setupCard.replaceChildren(node('h2', '', '本地连接中断'), node('p', '', '保留上次配置记录；恢复连接后重新核对。'));
      delete setupCard.dataset.signature;
    }
  }
}
loadSetupProgress();
setInterval(loadSetupProgress, 1000);
