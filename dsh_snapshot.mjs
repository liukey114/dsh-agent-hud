// Read-only DSH session snapshot for the standalone Agent HUD watcher.
// Usage: node dsh_snapshot.mjs <session.v4.jsonl.zstd>
// Prints ONE compact JSON object to stdout. Never writes files, never talks to DSH.
import fs from 'node:fs';
import path from 'node:path';
import zlib from 'node:zlib';

const sessionFile = process.argv[2];
if (!sessionFile) { console.error('missing session file'); process.exit(2); }
const buf = fs.readFileSync(sessionFile);
let raw;
try { raw = zlib.zstdDecompressSync(buf); }
catch (e) { console.error('zstd decode failed: ' + e.message); process.exit(3); }
const all = raw.toString('utf8').split(/\r?\n/).filter(Boolean);
const tail = all.slice(-2500);
const events = [];
for (const ln of tail) {
  try { const e = JSON.parse(ln); if (e && typeof e.type === 'string') events.push(e); } catch { /* partial tail line: skip */ }
}
if (!events.length) process.exit(4);

const short = (value, n = 64) => {
  let s = String(value ?? '').replace(/\s+/g, ' ').trim();
  if (s.length > n) s = s.slice(0, n - 1) + '…';
  return s;
};
const baseName = (p) => String(p || '').replace(/\\/g, '/').split('/').pop() || '';
const parseArgs = (args) => {
  if (args && typeof args === 'object') return args;
  try { const o = JSON.parse(String(args || '{}')); return o && typeof o === 'object' ? o : {}; } catch { return { _raw: String(args || '') }; }
};
const hhmmss = (ms) => {
  const d = new Date(Number(ms) || Date.now());
  const z = (x) => String(x).padStart(2, '0');
  return `${z(d.getHours())}:${z(d.getMinutes())}:${z(d.getSeconds())}`;
};

function describeTool(name, rawArgs) {
  const a = parseArgs(rawArgs);
  const n = String(name || 'tool');
  if (n === 'ops_bash' || n === 'pwsh' || n === 'bash') {
    const cmd = String(a.command || a.script || a.code || a._raw || '');
    const low = cmd.toLowerCase();
    let purpose;
    if (/unittest|pytest|node\s+--test|test_[\w.-]+\.py/.test(low)) purpose = '运行测试，验证功能是否正常';
    else if (/capture_desktop|get-screenshot|screenshot|printscreen/.test(low)) purpose = '截屏查看 HUD / 窗口的显示效果';
    else if (/get-process|get-ciminstance|window_list|tasklist|qwinsta|get-winevent/.test(low)) purpose = '排查进程、窗口与资源占用';
    else if (/py_compile|node\s+--check|eslint|tsc\b|build_client\.mjs\s+--check/.test(low)) purpose = '检查代码语法与构建产物';
    else if (/build_client|npm\s+run\s+build|pnpm\s+.*build|vite\s+build/.test(low)) purpose = '重新构建界面资源';
    else if (/start-process|watch_dsh|agent_hud\.py|\.ps1\b/.test(low)) purpose = '启动或验证独立的旁路观察工具';
    else if (/git\s+(status|diff|log|show)/.test(low)) purpose = '检查代码改动记录';
    else if (/get-content|convertfrom-json|json\.load|progress\.json|config\.json/.test(low)) purpose = '读取运行数据，核对当前状态';
    else purpose = `执行终端操作（${short(cmd, 40)}）`;
    return `终端命令 · ${purpose}`;
  }
  if (n === 'apply_patch' || n === 'edit' || n === 'write') {
    let p = a.file_path || a.path || '';
    if (!p) {
      const m = String(a.input || a.patch || a._raw || '').match(/\*\*\* (?:Update|Add|Delete) File: ([^\n]+)/);
      if (m) p = m[1].trim();
    }
    const b = baseName(p) || '文件';
    const label = n === 'apply_patch' ? '编辑代码' : n === 'write' ? '写入文件' : '修改文件';
    let purpose = `更新 ${b} 的实现`;
    if (/readme|\.md$/i.test(b)) purpose = `更新说明文档 ${b}`;
    else if (/test/i.test(b)) purpose = `调整测试用例 ${b}`;
    return `${label} · ${purpose}`;
  }
  if (n === 'ops_inspect_local_file' || n === 'read' || n === 'read_file') {
    const b = baseName(a.path || a.file_path || a.file || '') || '文件';
    const ext = path.extname(b).toLowerCase();
    const kind = ext === '.py' ? '查看代码' : ext === '.json' ? '查看状态数据' : ['.png', '.jpg', '.jpeg', '.webp'].includes(ext) ? '查看截图' : ext === '.md' ? '查看说明文档' : '查看内容';
    return `读取文件 · ${kind} ${b}，核对实现细节`;
  }
  if (n === 'read_image') {
    return `查看截图 · 核对 ${baseName(a.file_path || a.path || '') || '界面'} 的显示效果`;
  }
  if (n === 'ops_grep' || n === 'grep') {
    return `搜索代码 · 定位与「${short(a.pattern || a.query || '', 30)}」相关的实现`;
  }
  if (n === 'ops_glob' || n === 'glob') return `查找文件 · 定位项目中的 ${short(a.pattern || '', 34)}`;
  if (n === 'timeline_tasks' || n === 'timeline_pull' || n === 'timeline_tree' || n === 'timeline_read') {
    return '任务看板 · 同步计划与任务进度';
  }
  if (n === 'compress') return '会话整理 · 压缩已读上下文，节省内存';
  if (n === 'skill') return `加载技能说明 · ${short(a.name || '', 30)}`;
  if (n === 'cua_run_code' || n === 'cua') {
    const code = String(a.code || a._raw || '');
    if (/getScreenshot|screenshot|截图/.test(code)) return '桌面观察 · 截屏检查 DSH 窗口的状态';
    if (/\.click\(|\.drag\(|pressKey|paste\(/.test(code)) return '桌面操作 · 点击或输入以验证界面交互';
    return '桌面观察 · 检查窗口与界面状态';
  }
  if (n === 'job_output') return '后台任务 · 读取长时间命令的运行结果';
  if (n === 'job_kill') return '后台任务 · 停止不再需要的命令';
  if (n === 'web_search' || n === 'web_fetch') return '资料检索 · 查询外部信息';
  if (n === 'remember') return '记忆整理 · 记录值得长期保留的偏好或约定';
  return `调用工具 ${n} · ${short(a._raw || JSON.stringify(a), 36)}`;
}

// User-facing intent: say what the agent is trying to get done, not which tool it happened to call.
// Prefer purpose wording; the Timeline task title (when present) is even more specific and is
// layered on top of this fallback by `intentLine` below.
function describeIntent(name, rawArgs) {
  const a = parseArgs(rawArgs);
  const n = String(name || 'tool');
  if (n === 'ops_bash' || n === 'pwsh' || n === 'bash') {
    const cmd = String(a.command || a.script || a.code || a._raw || '');
    const low = cmd.toLowerCase();
    if (/unittest|pytest|node\s+--test|test_[\w.-]+\.py|sound_alert_link\.test/.test(low)) return '验证改动是否可靠';
    if (/capture_desktop|get-screenshot|screenshot|printscreen/.test(low)) return '检查界面的实际显示效果';
    if (/get-process|get-ciminstance|window_list|tasklist|qwinsta|get-winevent/.test(low)) return '排查程序窗口与资源状态';
    if (/py_compile|node\s+--check|eslint|tsc\b|build_client\.mjs\s+--check/.test(low)) return '检查代码能否正常运行';
    if (/build_client|npm\s+run\s+build|pnpm\s+.*build|vite\s+build/.test(low)) return '重新生成界面所需资源';
    if (/start-process|watch_dsh|agent_hud\.py/.test(low)) return '启动并确认悬浮窗正常工作';
    if (/git\s+(status|diff|log|show)/.test(low)) return '核对改动了哪些内容';
    if (/get-content|convertfrom-json|json\.load|progress\.json|config\.json/.test(low)) return '核对当前运行状态与配置';
    if (/start-sleep|\bsleep\s+\d+/.test(low)) return '等待子任务跑完，保持进度同步';
    return '处理当前任务需要的命令';
  }
  if (n === 'apply_patch' || n === 'edit' || n === 'write') {
    let p = a.file_path || a.path || '';
    const raw = String(a.input || a.patch || a._raw || JSON.stringify(a));
    if (!p) {
      const m = raw.match(/\*\*\* (?:Update|Add|Delete) File: ([^\n]+)/);
      if (m) p = m[1].trim();
    }
    const b = baseName(p);
    if (/readme|\.md$/i.test(b)) return '更新使用说明';
    if (/test/i.test(b) || /tests?\//i.test(p)) return '补充测试，确认功能可靠';
    if (/摘要|summary|intent|describeIntent|intentLine/i.test(raw)) return '改进任务摘要的表达';
    if (/color|hex|滑杆|slider|scale_row|colorchooser/i.test(raw)) return '完善设置页的颜色与滑杆手感';
    if (/quiet|linger|fade_opacity|delay_sec/i.test(raw)) return '调整任务结束后的安静行为';
    if (/appearance|simple|detailed|简略版/i.test(raw)) return '完善悬浮窗的外观与布局';
    if (/sound-alert|alert|提醒/i.test(raw)) return '让桌面提醒更贴合当前状态';
    if (/tracker|snapshot|watch_dsh/i.test(b)) return '改进后台状态观察逻辑';
    return '修改功能实现';
  }
  if (n === 'ops_inspect_local_file' || n === 'read' || n === 'read_file') {
    const b = baseName(a.path || a.file_path || a.file || '');
    if (/\.md$/i.test(b)) return '查阅项目说明';
    if (/\.py$|\.js$|\.ts$|\.json$/i.test(b)) return '查看相关代码与配置，定位需要调整的地方';
    return '查看相关资料';
  }
  if (n === 'read_image' || n === 'acp_read_original_image') return '检查截图里的界面细节';
  if (n === 'ops_grep' || n === 'grep') return '代码里查找相关实现';
  if (n === 'ops_glob' || n === 'glob') return '查找项目文件';
  if (n === 'timeline_tasks' || n === 'timeline_pull' || n === 'timeline_tree' || n === 'timeline_read') return '更新任务计划与进度';
  if (n === 'compress') return '整理会话上下文';
  if (n === 'skill') return '查阅相关技能说明';
  if (n === 'cua_run_code' || n === 'cua') {
    const code = String(a.code || a._raw || '');
    if (/getScreenshot|screenshot|截图/.test(code)) return '查看真实窗口的当前状态';
    if (/\.click\(|\.drag\(|pressKey|paste\(/.test(code)) return '真实界面上操作并确认交互效果';
    return '查看应用窗口状态';
  }
  if (n === 'job_output' || n === 'job_kill') return '处理后台任务的运行结果';
  if (n === 'web_search' || n === 'web_fetch') return '查询外部资料';
  if (n === 'remember') return '记录重要的长期信息';
  return '推进当前任务';
}

// Reconstruct the last turn and open tool calls from the tail.
let lastStart = -1, lastEnd = -1;
for (let i = 0; i < events.length; i++) {
  if (events[i].type === 'turn/start') lastStart = i;
  if (events[i].type === 'turn/end') lastEnd = i;
}
const openTurn = lastStart > lastEnd;
const openCalls = new Map();
const callNames = new Map();
for (const e of events) {
  if (e.type === 'tool/call') {
    const d = e.data || {};
    const item = { name: d.name, args: d.arguments, step: d.step, turn: d.turn, time: e.time, seq: e.seq, callId: d.callId };
    openCalls.set(d.callId || `seq-${e.seq}`, item);
    callNames.set(d.callId || `seq-${e.seq}`, d.name);
  } else if (e.type === 'tool/result') {
    const d = e.data || {};
    const id = d.callId || d.message?.toolCallId || d.message?.source?.callId;
    if (id) openCalls.delete(id);
  }
}
const last = events[events.length - 1];

// The Timeline plugin emits its authoritative tree on every change. Prefer the newest
// tree, and derive the current intent from its in-progress task (falling back to the
// first unfinished task). Older tool-call reconstruction remains as a compatibility fallback.
let planTree = null;
for (const e of events) {
  if (e.type === 'plugin:timeline/tree' && e.data?.tree && Array.isArray(e.data.tree.tasks)) {
    const tr = e.data.tree;
    planTree = {
      id: String(tr.id || ''),
      title: String(tr.title || '任务目录'),
      tasks: tr.tasks.filter((t) => t && t.id).map((t) => ({
        id: String(t.id),
        title: String(t.title || t.id),
        status: String(t.status || 'pending'),
        parent: t.parent ? String(t.parent) : '',
      })),
    };
  } else if (e.type === 'plugin:timeline/clear') {
    planTree = null;
  }
}
if (!planTree) {
  for (const e of events) {
    if (e.type !== 'tool/call') continue;
    const d = e.data || {};
    const a = parseArgs(d.arguments);
    if (d.name === 'timeline_tree') {
      if (a.action === 'start' && (a.title || a.id)) {
        planTree = { id: String(a.id || ''), title: String(a.title || '任务目录'), tasks: [] };
      } else if (a.action === 'select' && a.id) {
        planTree = planTree && planTree.id === a.id ? planTree : { id: String(a.id), title: String(a.title || '任务目录'), tasks: [] };
      }
    } else if (d.name === 'timeline_tasks' && planTree && Array.isArray(a.tasks)) {
      if (a.tree && !planTree.id) planTree.id = String(a.tree);
      if (a.tree && planTree.id && String(a.tree) !== planTree.id) continue;
      for (const t of a.tasks) {
        if (!t || !t.id) continue;
        const cur = planTree.tasks.find((x) => x.id === String(t.id));
        if (cur) {
          for (const k of ['title', 'status', 'parent']) if (t[k] !== undefined) cur[k] = String(t[k] ?? '');
        } else if (t.title) {
          planTree.tasks.push({ id: String(t.id), title: String(t.title), status: String(t.status || 'pending'), parent: t.parent ? String(t.parent) : '' });
        }
      }
    }
  }
}
const inProgressTask = planTree
  ? (planTree.tasks.find((t) => ['active', 'in_progress', 'running'].includes(t.status)) ||
     planTree.tasks.find((t) => ['pending', 'blocked', 'paused'].includes(t.status)))
  : null;
const activeIntent = inProgressTask ? short(inProgressTask.title, 64) : '';
const intentLine = activeIntent ? (/^正在/.test(activeIntent) ? activeIntent : `正在${activeIntent}`) : '';

let status = 'idle', summary = '等待新任务…', error = '';
let lastToolSummary = '';
const logs = [];
for (const e of events.slice(-520)) {
  const d = e.data || {};
  if (e.type === 'turn/start') logs.push(`[${hhmmss(e.time)}] 开始处理本轮任务`);
  else if (e.type === 'step/start') logs.push(`[${hhmmss(e.time)}] 思考中：第 ${d.turn ?? '?'} 轮 · 第 ${d.step ?? '?'} 步`);
  else if (e.type === 'tool/call') {
    lastToolSummary = describeTool(d.name, d.arguments);
    logs.push(`[${hhmmss(e.time)}] 调用工具：${lastToolSummary}`);
  } else if (e.type === 'tool/result') {
    const id = d.callId || d.message?.toolCallId || d.message?.source?.callId;
    const nm = callNames.get(id) || d.name || 'tool';
    logs.push(`[${hhmmss(e.time)}] 工具返回：${nm}`);
  } else if (e.type === 'turn/end') {
    const k = d.reason?.kind || 'completed';
    logs.push(`[${hhmmss(e.time)}] 本轮结束：${k}`);
  } else if (e.type === 'assistant/message') {
    const content = d.message?.content;
    if (Array.isArray(content)) {
      for (const part of content) if (part && part.type === 'text' && part.text) logs.push(`[${hhmmss(e.time)}] 模型回复：${short(part.text, 120)}`);
    }
  } else if (/error|failed|aborted/.test(e.type)) {
    logs.push(`[${hhmmss(e.time)}] 异常事件：${e.type} ${short(d.message || d.error || '', 100)}`);
  }
}
const turnStartEvent = openTurn ? events[lastStart] : null;
const turnEndEvent = lastEnd >= 0 ? events[lastEnd] : null;
// 模型自己写的当前步骤（hud_intent.py 原子写入 intent.json）。
// 只要它属于当前这一轮且足够新，就压过所有本地模板与任务标题；
// 不做任何“正在…”拼接——措辞完全由模型自己决定。新一轮开始后旧自报自动失效。
let declaredIntent = '';
try {
  const intentPath = path.join(process.env.APPDATA || '', 'AgentHUD', 'intent.json');
  const declared = JSON.parse(fs.readFileSync(intentPath, 'utf8'));
  let at = Number(declared.at) || 0;
  if (at > 0 && at < 1e12) at *= 1000;
  const turnStartedAt = Number(turnStartEvent?.time) || 0;
  const belongsToThisTurn = openTurn && at >= turnStartedAt - 1500;
  const fresh = at > 0 && Date.now() - at <= 30 * 60 * 1000;
  const text = String(declared.text || '').replace(/\s+/g, ' ').trim();
  if (declared.source === 'model' && text && belongsToThisTurn && fresh) {
    declaredIntent = short(text, 64);
  }
} catch { /* missing / half-written / bad JSON: silently ignore */ }
const preferredLine = declaredIntent || intentLine;
let turnSteps = 0;
if (turnStartEvent) {
  for (let i = lastStart; i < events.length; i++) {
    if (events[i].type === 'step/start') turnSteps = Math.max(turnSteps, Number(events[i].data?.step) || 0);
  }
}

// Projection cache (uncompressed) supplies tokens, billing, title and retries.
let pc = null;
try {
  const sessionId = path.basename(path.dirname(sessionFile));
  const pcPath = path.join(process.env.USERPROFILE || '', '.dsh', 'storages', 'session_projcache', 'sessions', sessionId + '.json');
  if (fs.existsSync(pcPath)) pc = JSON.parse(fs.readFileSync(pcPath, 'utf8'));
} catch { pc = null; }
const rows = pc?.record?.rows || {};
const val = (k) => rows[k]?.val;
const usage = val('tokenUsage');
const billing = val('tlCacheBilling');
const stats = val('sessionStats');
const retry = val('llmRetry');
const titleVal = val('title');
const title = typeof titleVal === 'string' ? titleVal : (titleVal?.title || titleVal?.value || '');
let tokens = 0, cacheHit = 0, cost = 0, model = '';
if (usage?.totals) {
  const u = usage.totals;
  const unc = Number(u.uncachedInputTokens) || 0;
  const out = Number(u.outputTokens) || 0;
  const cr = Number(u.cacheReadTokens) || 0;
  const cw = Number(u.cacheWriteTokens) || 0;
  tokens = unc + out + cr + cw;
  cacheHit = (unc + cr + cw) > 0 ? Math.max(0, Math.min(100, cr / (unc + cr + cw) * 100)) : 0;
}
if (billing) {
  model = billing.last?.catalogLabel || billing.last?.model || '';
  const money = billing.totals?.money?.CNY;
  if (money) cost = (Number(money.hitCost) || 0) + (Number(money.missCost) || 0) + (Number(money.outputCost) || 0);
}

const lastStep = Number(last?.data?.step ?? openCalls.size ? [...openCalls.values()].at(-1)?.step : 0) || Number(stats?.openStep?.step) || turnSteps || 0;
const openCall = [...openCalls.values()].sort((a, b) => (Number(b.seq) || 0) - (Number(a.seq) || 0))[0];
let elapsed = 0;
if (openTurn) elapsed = Math.max(0, (Date.now() - Number(turnStartEvent.time || Date.now())) / 1000);
else if (turnStartEvent && turnEndEvent) elapsed = Math.max(0, (Number(turnEndEvent.time) || Date.now() - Number(turnStartEvent.time)) / 1000);
if (!openTurn && !lastStart) elapsed = Number(stats?.llmMs || 0) / 1000;

if (openTurn) {
  if (openCall) {
    status = 'running';
    summary = preferredLine || `正在${describeIntent(openCall.name, openCall.args)}`;
    error = '';
  } else if (last?.type === 'tool/result') {
    status = 'thinking';
    summary = preferredLine || '正在判断下一步该怎么做';
  } else if (last?.type === 'assistant/message') {
    status = 'thinking';
    summary = preferredLine || '正在规划下一步';
  } else if (last?.type === 'step/start') {
    status = 'thinking';
    summary = preferredLine || '正在理解当前情况，规划下一步';
  } else {
    status = 'thinking';
    summary = preferredLine || '正在处理本轮任务';
  }
  if (retry && Object.keys(retry).length) {
    status = 'thinking';
    summary = preferredLine ? `${preferredLine} · 模型重连中` : '正在等待模型连接恢复';
  }
} else if (lastEnd >= 0) {
  const k = last?.type === 'turn/end' ? (last.data?.reason?.kind || 'completed') : 'completed';
  const completed = k === 'completed' || k === 'max_steps';
  if (!completed) {
    status = 'error';
    const em = last?.data?.reason?.message || last?.data?.reason?.error || last?.data?.error || k;
    error = short(em, 160);
    summary = `任务出错 · ${error}`;
  } else {
    status = 'done';
    summary = planTree?.title ? `已完成：${short(planTree.title, 44)}` : `任务完成 · 本轮共 ${turnSteps || lastStep || 0} 步`;
  }
} else {
  status = 'idle';
  summary = '等待新任务…';
}

// ── Subagents: project the current turn's children into small HUD rows ──
function readEventTail(filePath, limit = 1600) {
  try {
    const rawChild = zlib.zstdDecompressSync(fs.readFileSync(filePath)).toString('utf8');
    const lines = rawChild.split(/\r?\n/).filter(Boolean).slice(-limit);
    const out = [];
    for (const ln of lines) {
      try { const ev = JSON.parse(ln); if (ev && typeof ev.type === 'string') out.push(ev); } catch { /* partial line */ }
    }
    return out;
  } catch { return []; }
}

const subagents = (() => {
  const sessionDir = path.dirname(sessionFile);
  // Main sessions live in <workspace-root>/session-<uuid>/session.v4.jsonl.zstd,
  // while subagent logs live next to that folder in <workspace-root>/<childId>/.
  const workspaceRoot = path.basename(sessionDir).startsWith('session-') ? path.dirname(sessionDir) : sessionDir;
  const turnStartTime = lastStart >= 0 ? Number(events[lastStart].time) || 0 : 0;
  const catalog = new Map();
  const settled = new Map();
  for (const e of events) {
    const d = e.data || {};
    if (e.type === 'subagent/catalog' && d.childId) {
      const id = String(d.childId);
      catalog.set(id, {
        id,
        name: String(d.name || ''),
        label: String(d.label || ''),
        mode: String(d.mode || ''),
        createdAt: Number(d.childCreatedAt) || Number(e.time) || 0,
        catalogAt: Number(e.time) || 0,
      });
    } else if (e.type === 'agent/inbox/spliced' && Array.isArray(d.inserted)) {
      for (const item of d.inserted) {
        const src = item && item.source;
        if (src && src.kind === 'subagent-settled' && src.senderSessionId) {
          settled.set(String(src.senderSessionId), {
            stopReason: String(src.stopReason || ''),
            summary: String(src.summary || ''),
            at: Number(e.time) || 0,
          });
        }
      }
    }
  }
  const nowMs = Date.now();
  const rows = [];
  for (const c of [...catalog.values()].sort((a, b) => b.createdAt - a.createdAt).slice(0, 8)) {
    // Only children spawned in the active/last parent turn; old turns stay hidden.
    if (turnStartTime > 0 && c.createdAt > 0 && c.createdAt < turnStartTime - 2000) continue;
    const childFile = path.join(workspaceRoot, c.id, 'session.v4.jsonl.zstd');
    const childEvents = readEventTail(childFile);
    let open = false;
    let lastEndKind = '';
    let childStart = 0;
    let childEnd = 0;
    let lastStep = 0;
    let seen = false;
    let lastText = '';
    const calls = new Map();
    const describeLast = (evs) => {
      let best = null;
      for (let i = 0; i < evs.length; i++) {
        const e = evs[i]; const d = e.data || {};
        if (e.type === 'turn/start') { open = true; childStart = Number(e.time) || 0; childEnd = 0; lastEndKind = ''; calls.clear(); seen = true; }
        else if (e.type === 'step/start') { lastStep = Math.max(lastStep, Number(d.step) || 0); seen = true; }
        else if (e.type === 'tool/call') {
          calls.set(String(d.callId || `seq-${i}`), { name: String(d.name || 'tool'), args: d.arguments, seq: i, step: lastStep });
          seen = true;
        } else if (e.type === 'tool/result') {
          const id = String(d.callId || d.message?.toolCallId || d.message?.source?.callId || '');
          if (id) calls.delete(id);
        } else if (e.type === 'turn/end') {
          open = false; childEnd = Number(e.time) || 0; lastEndKind = String(d.reason?.kind || 'completed'); seen = true;
        } else if (e.type === 'assistant/message') {
          const content = d.message?.content;
          if (Array.isArray(content)) {
            for (const part of content) if (part && part.type === 'text' && part.text) lastText = String(part.text);
          }
          seen = true;
        }
      }
      for (const v of calls.values()) if (!best || v.seq > best.seq) best = v;
      return best;
    };
    const activeWork = describeLast(childEvents);
    const done = settled.get(c.id);
    const tag = short(c.label || c.name || '子任务', 44);
    let st = 'starting';
    let sm = '正在启动子任务';
    if (done) {
      if (done.stopReason === 'completed' || !done.stopReason) { st = 'done'; sm = `已完成：${tag}`; }
      else if (done.stopReason === 'aborted' || done.stopReason === 'cancelled') { st = 'done'; sm = `已停止：${tag}`; }
      else { st = 'error'; sm = `出错：${short(done.stopReason, 24)}`; }
    } else if (open && activeWork) {
      st = 'running';
      sm = `正在${describeIntent(activeWork.name, activeWork.args)}`;
    } else if (open && seen) {
      st = 'thinking';
      sm = '正在思考下一步';
    } else if (seen && lastEndKind) {
      if (lastEndKind === 'completed' || lastEndKind === 'max_steps') { st = 'done'; sm = `已完成：${tag}`; }
      else { st = 'error'; sm = `出错：${short(lastEndKind, 24)}`; }
    }
    let childElapsed = 0;
    if (seen && childStart > 0) {
      const endMs = open ? nowMs : (childEnd || done?.at || nowMs);
      childElapsed = Math.max(0, Math.round((endMs - childStart) / 1000));
    }
    rows.push({
      id: c.id,
      name: c.name || '',
      label: short(c.label || c.name || '子智能体', 32),
      status: st,
      summary: short(sm, 64),
      steps: lastStep,
      elapsed_sec: childElapsed,
      created_at: Math.round(c.createdAt / 1000),
    });
  }
  return rows;
})();

const nowSec = Date.now() / 1000;
const snapshot = {
  status,
  summary,
  step: Math.max(0, Math.round(Number(lastStep) || 0)),
  total_steps: 0,
  project: title ? `DSH · ${short(title, 14)}` : 'DSH 会话',
  model: model || 'DeepSeek',
  elapsed_sec: Math.max(0, Math.round(elapsed)),
  tokens: Math.max(0, Math.round(tokens)),
  cache_hit_pct: Math.round(cacheHit * 10) / 10,
  cost: Math.round(cost * 10000) / 10000,
  background_tasks: openCalls.size,
  updated_at: Math.round(nowSec),
  error: status === 'error' ? error : '',
  logs: logs.slice(-200),
  ...(planTree && planTree.tasks.length ? { tree: planTree } : {}),
  ...(subagents.length ? { subagents } : {}),
};
process.stdout.write(JSON.stringify(snapshot));
