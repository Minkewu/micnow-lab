// Shared local plans only. This module has no hardware, simulator or OS-input dependency.
import { readFileSync, writeFileSync, renameSync, mkdirSync, existsSync, lstatSync } from 'node:fs';
import { randomUUID, randomBytes, timingSafeEqual } from 'node:crypto';
import path from 'node:path';

const clone = value => JSON.parse(JSON.stringify(value));
const stable = value => JSON.stringify(value, (_, v) => v && !Array.isArray(v) && typeof v === 'object' ? Object.fromEntries(Object.keys(v).sort().map(k => [k, v[k]])) : v);
const equal = (a, b) => stable(a) === stable(b);
const id = value => typeof value === 'string' && /^[a-zA-Z0-9][a-zA-Z0-9:_-]{0,95}$/.test(value) && !['constructor','prototype','__proto__'].includes(value);
const object = value => value && typeof value === 'object' && !Array.isArray(value);
function fail(code, message, status = 409) { throw Object.assign(Error(message), {code, status}); }
function safePath(file) {
  for (let p = path.resolve(file); p !== path.dirname(p); p = path.dirname(p)) {
    if (existsSync(p) && lstatSync(p).isSymbolicLink()) fail('UNSAFE_PATH','本地配置路径发生变化，停止写入。');
  }
}
function writeJSON(file, data) {
  safePath(file); mkdirSync(path.dirname(file), {recursive:true, mode:0o700});
  const temp = file + '.' + randomUUID() + '.tmp';
  writeFileSync(temp, JSON.stringify(data), {mode:0o600, flag:'wx'}); renameSync(temp,file);
}
function validateDocument(value) {
  if (!object(value) || Object.keys(value).sort().join() !== 'catalog,context,library,profiles,speak') fail('INVALID_DOCUMENT','本地方案字段无效。',400);
  const c = value.context, s = value.speak;
  if (!object(c) || !id(c.device_id) || !id(c.profile_id) || !['macos','windows','unknown'].includes(c.platform)) fail('INVALID_CONTEXT','方案所属设备或系统无效。',400);
  if (!object(s) || !id(s.toolId) || typeof s.shortcut !== 'string' || s.shortcut.length > 120 || !['hold','toggle','single'].includes(s.mode) || typeof s.enabled !== 'boolean') fail('INVALID_SPEAK','Speak 设置无效。',400);
  if (!object(value.profiles) || !Object.hasOwn(value.profiles,c.profile_id) || Object.keys(value.profiles).length > 120) fail('INVALID_PROFILES','按键方案无效。',400);
  for (const [name,p] of Object.entries(value.profiles)) {
    if (!id(name) || !object(p) || typeof p.name !== 'string' || p.name.length > 120 || !object(p.keys) || Object.keys(p.keys).sort().join() !== 'k1,k2,k3') fail('INVALID_PROFILE','按键方案无效。',400);
    for (const k of Object.values(p.keys)) if (!object(k) || !id(k.action) || JSON.stringify(k).length > 8192) fail('INVALID_KEY','按键数据无效。',400);
  }
  if (!Array.isArray(value.catalog) || value.catalog.length > 80 || !Array.isArray(value.library)) fail('INVALID_SKILLS','Skill 清单无效。',400);
  const ids = new Set();
  for (const skill of value.catalog) {
    if (!object(skill) || !id(skill.id) || ids.has(skill.id) || typeof skill.name !== 'string' || skill.name.length > 100 || typeof skill.prompt !== 'string' || skill.prompt.length > 12000 || !['ready','needs-adaptation'].includes(skill.status)) fail('INVALID_SKILL','Skill 数据无效。',400);
    ids.add(skill.id);
  }
  if (new Set(value.library).size !== value.library.length || value.library.some(v => !ids.has(v))) fail('INVALID_LIBRARY','已添加 Skill 与目录不一致。',400);
  for (const p of Object.values(value.profiles)) for (const k of Object.values(p.keys)) if (k.action === 'skill' && !ids.has(k.skill?.id)) fail('UNKNOWN_SKILL','按键引用的 Skill 不存在。',400);
  // Reject prototype-bearing keys at every depth; Skill prompts remain inert text.
  const walk = v => { if (object(v) || Array.isArray(v)) for (const [k,x] of Object.entries(v)) { if (['__proto__','prototype','constructor'].includes(k)) fail('INVALID_DOCUMENT','配置字段无效。',400); walk(x); } };
  walk(value); return clone(value);
}

export class LocalConfig {
  constructor(directory) {
    this.file = path.join(directory,'local-config.json'); this.clients = new Map();
    safePath(this.file);
    if (existsSync(this.file)) {
      if (lstatSync(this.file).size > 8*1024*1024) fail('STORAGE_UNAVAILABLE','本地配置过大，原文件已保留。');
      this.state = JSON.parse(readFileSync(this.file,'utf8'));
      if (this.state.format !== 'micnow-local-config/1' || !Number.isSafeInteger(this.state.revision)) fail('STORAGE_UNAVAILABLE','本地配置无法读取，原文件已保留。');
      if (this.state.document) validateDocument(this.state.document);
    } else this.state = {format:'micnow-local-config/1', revision:0, document:null, history:[], last_result:null, updated_at:null, source:null};
  }
  view() {
    const s = this.state;
    const clients = [...this.clients.values()].filter(c => Date.now()-c.at < 5000);
    return {schema:'micnow-control/1', mode:'local-plan', simulation:false, hardware_verified:false, hardware_written:false,
      revision:s.revision, initialized:!!s.document, document:clone(s.document), preferences:{}, source:s.source, updated_at:s.updated_at,
      last_result:clone(s.last_result), can_undo:s.history.some(x => !x.undone),
      dashboard:{connected:clients.length>0, synchronized:clients.some(c=>c.revision===s.revision && !c.dirty), editing:clients.some(c=>c.editing||c.dirty)},
      capabilities:{read:true, shared_config:true, local_bind:true, local_undo:true, simulated_apply:false, real_device_apply:false, task_execute:false},
      task_state:{state:'unknown', reason:'这里只保存按键方案，不执行 Skill 或写入设备。'}};
  }
  commit(next) { writeJSON(this.file,next); this.state=next; }
  revision(data) { if (!Number.isSafeInteger(data.expected_revision) || data.expected_revision !== this.state.revision) fail('REVISION_CONFLICT','配置已变化，请重新读取后再操作。'); }
  idle() {
    if ([...this.clients.values()].some(c => Date.now()-c.at < 5000 && (c.editing || c.dirty))) fail('WEB_EDIT_IN_PROGRESS','看板正在编辑或同步，请完成当前编辑后再试；草稿未被覆盖。');
  }
  result(message, extra={}) { return {status:'saved-local', scope:'local-plan', hardware_written:false, message, ...extra}; }
  sync(data) {
    this.revision(data); const doc=validateDocument(data.document), old=this.state.document;
    if (old && (old.context.device_id!==doc.context.device_id || old.context.platform!==doc.context.platform)) fail('CONTEXT_CHANGED','此记录属于另一台设备或系统，未覆盖。');
    if (!equal(old,doc)) this.commit({...this.state,document:doc, revision:this.state.revision+1, source:'web',updated_at:new Date().toISOString()});
    return this.view();
  }
  presence(data) {
    if (!id(data.client_id) || !Number.isSafeInteger(data.revision) || typeof data.editing!=='boolean' || typeof data.dirty!=='boolean') fail('INVALID_PRESENCE','看板状态无效。',400);
    for (const [key,c] of this.clients) if (Date.now()-c.at > 10000) this.clients.delete(key);
    if(this.clients.size>32 && !this.clients.has(data.client_id)) fail('TOO_MANY_CLIENTS','本地页面过多。');
    this.clients.set(data.client_id,{revision:data.revision,editing:data.editing,dirty:data.dirty,at:Date.now()});
    return this.view();
  }
  bind(data) {
    this.revision(data); this.idle();
    const doc=clone(this.state.document);
    if (!doc) fail('OPEN_WEB_FIRST','请先打开 8775 看板，接入你已有的本地方案。');
    if (!['k2','k3'].includes(data.key)) fail('PROTECTED_KEY','本操作只改第二、第三键；Speak 和第一键保持不变。');
    const profile=data.profile_id || doc.context.profile_id;
    if (!id(profile) || !Object.hasOwn(doc.profiles,profile)) fail('UNKNOWN_PROFILE','找不到这个按键方案。');
    const skill=doc.catalog.find(s=>s.id===data.skill_id);
    if (!skill || !doc.library.includes(skill.id) || skill.status!=='ready') fail('SKILL_NOT_READY','请先添加并完成这个 Skill 的适配。');
    const before=clone(doc.profiles[profile].keys[data.key]);
    if (before.action==='skill' && before.skill?.id===skill.id && before.enabled!==false) return this.view();
    const after={action:'skill',type:'skill',shortcut:'',label:'',description:'',skill:{id:skill.id,targetAgent:'current'},defaultPolicy:'enabled',validation:'local-preview',risk:'low',note:'',platformNotes:{},reviewedShortcuts:{},enabled:true};
    doc.profiles[profile].keys[data.key]=after;
    const change={id:randomUUID(),profile,key:data.key,before,after:clone(after),undone:false};
    const result=this.result(`${doc.profiles[profile].name} · ${data.key.toUpperCase()} 已改为${skill.name}；Speak 保持不变。仅保存到本机，未写入设备。`,{change_id:change.id,profile_id:profile,key:data.key,before,after:clone(after),speak_unchanged:true});
    this.commit({...this.state,document:doc,revision:this.state.revision+1,source:'agent',updated_at:new Date().toISOString(),history:[...this.state.history,change].slice(-24),last_result:result});
    return this.view();
  }
  undo(data) {
    this.revision(data); this.idle();
    const next=clone(this.state), last=next.history.findLast(c=>!c.undone);
    if (!last) fail('NOTHING_TO_UNDO','没有可恢复的 Agent 按键调整。');
    const current=next.document.profiles[last.profile]?.keys[last.key];
    if (!equal(current,last.after)) fail('UNDO_CONFLICT','这个按键后来又有修改，未覆盖；请先核对当前设置。');
    next.document.profiles[last.profile].keys[last.key]=clone(last.before); last.undone=true;
    next.revision++; next.source='agent';next.updated_at=new Date().toISOString();
    next.last_result=this.result(`${next.document.profiles[last.profile].name} · ${last.key.toUpperCase()} 已恢复；Speak 和其他设置保持不变。仅保存到本机，未写入设备。`,{change_id:last.id,profile_id:last.profile,key:last.key,before:last.after,after:last.before,speak_unchanged:true,restored:true});
    this.commit(next);return this.view();
  }
}

export function createLocalConfig(directory) {
  const store=new LocalConfig(directory), token=randomBytes(32).toString('hex');
  function register(port, sessionFile) {
    const connectionFile=path.resolve(directory,'connection.json');
    writeJSON(connectionFile,{format:'micnow-lab-connection/0.4',url:`http://127.0.0.1:${port}`,token,mode:'local-plan'});
    writeJSON(sessionFile,{mode:'local-plan',simulation:false,hardware_written:false,connection_file:connectionFile,preview_url:`http://127.0.0.1:${port}/?lang=zh-CN#keys`,pid:process.pid});
  }
  async function handle(req,res,port) {
    const pathname=new URL(req.url,`http://127.0.0.1:${port}`).pathname;
    if (!pathname.startsWith('/api/control')) return false;
    const send=(status,value)=>{res.writeHead(status,{'Content-Type':'application/json; charset=utf-8','Cache-Control':'no-store','X-Content-Type-Options':'nosniff'});res.end(JSON.stringify(value));};
    try {
      const received=req.headers['x-micnow-token'];
      const agent=typeof received==='string' && received.length===token.length && timingSafeEqual(Buffer.from(received),Buffer.from(token));
      const web=req.headers.origin===`http://${req.headers.host}` && req.headers['x-micnow-local']==='1';
      if (req.headers['x-micnow-token'] && !agent) fail('UNAUTHORIZED','本地连接已失效，请重新连接。',403);
      if (req.method==='GET' && pathname==='/api/control') {send(200,{ok:true,control:store.view()});return true;}
      if (req.method!=='POST' || (!agent && !web) || !req.headers['content-type']?.startsWith('application/json')) fail('UNAUTHORIZED','请从本地看板或已连接的 Agent 操作。',403);
      let size=0;const chunks=[];
      for await (const chunk of req) {size+=chunk.length;if(size>524288)fail('TOO_LARGE','配置超过本地容量。',413);chunks.push(chunk);}
      const body=JSON.parse(Buffer.concat(chunks).toString('utf8'));
      if(!object(body))fail('INVALID_ARGUMENT','配置参数无效。',400);
      const action=pathname.slice('/api/control/'.length);
      if (!['sync','presence','bind','undo'].includes(action)) fail('LOCAL_PLAN_ONLY','当前仅支持本地按键配置与恢复；没有写入设备或执行任务。');
      if(['sync','presence'].includes(action) && !web) fail('WEB_ONLY','当前配置由看板同步；Agent 仅能调整第二、第三键。',403);
      if(['bind','undo'].includes(action) && !agent) fail('AGENT_ONLY','请通过当前 Agent 执行这项调整。',403);
      const contracts={sync:['expected_revision','document'],presence:['client_id','revision','editing','dirty'],bind:['expected_revision','key','skill_id','profile_id'],undo:['expected_revision']};
      if(Object.keys(body).some(k=>k!=='source'&&!contracts[action].includes(k)))fail('INVALID_ARGUMENT','含有未支持的修改字段，未作更改。',400);
      let control=store[action](body);
      if (['bind','undo'].includes(action)) {
        const revision=control.revision, until=Date.now()+2400;
        while(Date.now()<until && store.view().revision===revision && !store.view().dashboard.synchronized) await new Promise(r=>setTimeout(r,80));
        control=store.view();
      }
      send(200,{ok:true,control});
    } catch(e) {send(e.status||400,{ok:false,mode:'local-plan',hardware_written:false,error:{code:e.code||'LOCAL_CONFIG_ERROR',message:e.code?e.message:'本地操作未完成，原配置已保留。'}});}
    return true;
  }
  return {store,register,handle};
}
