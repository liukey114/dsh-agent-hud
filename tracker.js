/**
 * Agent HUD — live DSH activity tracker.
 *
 * Pure observer: listens to committed session events and process-local
 * assistant-stream frames, keeps a small per-session projection in memory, and
 * atomically writes the HUD's progress.json. It never blocks or mutates DSH
 * execution; every callback is wrapped in try/catch.
 */
import {
  closeSync, existsSync, mkdirSync, openSync, readFileSync, renameSync,
  statSync, unlinkSync, writeFileSync,
} from 'node:fs'
import path from 'node:path'

const MAX_LOGS = 200
const STREAM_TAIL = 220
const SUMMARY_MAX = 160

const TOOL_LABELS = {
  ops_bash: '运行命令',
  bash: '运行命令',
  shell: '运行命令',
  pwsh: '运行命令',
  read: '读取文件',
  read_file: '读取文件',
  ops_inspect_local_file: '读取文件',
  write: '写入文件',
  edit: '编辑文件',
  apply_patch: '应用修改',
  ops_grep: '搜索内容',
  grep: '搜索内容',
  ops_glob: '查找文件',
  glob: '查找文件',
  read_image: '查看图片',
  cua_run_code: '操作电脑',
  cua: '操作电脑',
  timeline_read: '查看任务时间线',
  timeline_tasks: '更新任务进度',
  timeline_tree: '整理任务树',
  timeline_pull: '检查剩余任务',
  plugin_manager: '管理插件',
  web_search: '搜索网页',
  web_fetch: '读取网页',
  skill: '加载技能',
  remember: '记录长期记忆',
  compress: '整理上下文',
  decompress: '回忆上下文',
  present: '交付文件',
  schedule_create: '创建定时任务',
  schedule_list: '查看定时任务',
  schedule_edit: '修改定时任务',
  ask_user_question: '等待你的选择',
  workflow: '编排子任务',
  subagent: '委派子任务',
  subagent_fork: '委派子任务',
}

function clamp(value, lo, hi) {
  return Math.max(lo, Math.min(hi, value))
}

function nowSeconds() {
  return Math.round(Date.now() / 1000)
}

function cleanText(value, max = 160) {
  if (value === null || value === undefined) return ''
  let text = String(value)
  // Drop ANSI colour codes, collapse whitespace; never expose raw binary blobs.
  text = text.replace(/\x1b\[[0-9;?]*[ -/]*[@-~]/g, '')
  text = text.replace(/[\u0000-\u0008\u000b-\u001f\u007f]/g, ' ')
  text = text.replace(/\s+/g, ' ').trim()
  if (text.length > max) text = text.slice(0, Math.max(1, max - 1)) + '…'
  return text
}

function tailText(value, max = STREAM_TAIL) {
  if (!value) return ''
  const text = String(value)
  return text.length > max ? text.slice(-max) : text
}

function formatTokens(n) {
  const value = Number(n) || 0
  if (value >= 1_000_000) return `${(value / 1_000_000).toFixed(1)}M`
  if (value >= 1_000) return `${(value / 1_000).toFixed(1)}k`
  return String(Math.round(value))
}

function timeLabel(ms = Date.now()) {
  const d = new Date(ms)
  const p = n => String(n).padStart(2, '0')
  return `${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`
}

function errorToString(error) {
  if (error === null || error === undefined) return '未知错误'
  if (typeof error === 'string') return cleanText(error, 240) || '未知错误'
  if (typeof error === 'object') {
    const message = error.message ?? error.error?.message ?? error.reason?.message ?? error.code
    if (message) return cleanText(message, 240)
    try { return cleanText(JSON.stringify(error), 240) } catch { return '未知错误' }
  }
  return cleanText(String(error), 240) || '未知错误'
}

function parseArgs(raw) {
  if (raw && typeof raw === 'object') return raw
  if (typeof raw !== 'string' || raw.trim() === '') return {}
  try {
    const parsed = JSON.parse(raw)
    return parsed && typeof parsed === 'object' ? parsed : {}
  } catch {
    return { raw }
  }
}

function pickArg(args, keys) {
  for (const key of keys) {
    const value = args ? args[key] : undefined
    if (typeof value === 'string' && value.trim()) return value
    if (typeof value === 'number' || typeof value === 'boolean') return String(value)
  }
  return ''
}

export function describeTool(name, rawArgs) {
  const tool = String(name || 'tool')
  const args = parseArgs(rawArgs)
  const label = TOOL_LABELS[tool] || tool
  let detail = ''
  if (tool === 'ops_bash' || tool === 'bash' || tool === 'shell' || tool === 'pwsh') {
    detail = pickArg(args, ['description', 'command', 'cmd', 'script', 'raw'])
  } else if (['read', 'read_file', 'ops_inspect_local_file', 'write', 'edit', 'ops_grep', 'grep', 'ops_glob', 'glob', 'read_image'].includes(tool)) {
    detail = pickArg(args, ['file_path', 'path', 'pattern', 'query', 'raw'])
    const query = pickArg(args, ['query', 'pattern', 'command'])
    if ((tool === 'ops_grep' || tool === 'grep' || tool === 'ops_glob' || tool === 'glob') && query) detail = query
  } else if (tool === 'apply_patch') {
    detail = pickArg(args, ['description', 'path', 'file_path'])
    if (!detail && typeof args.input === 'string') {
      const match = args.input.match(/\*\*\* (?:Update|Add|Delete) File: (.+)/)
      detail = match ? match[1] : ''
    }
  } else if (tool === 'cua_run_code' || tool === 'cua') {
    detail = pickArg(args, ['description', 'expression', 'script'])
  } else if (tool === 'plugin_manager' || tool === 'mg_style' || tool === 'shotcraft_search' || tool === 'diagram_apply') {
    detail = pickArg(args, ['action', 'name', 'slug', 'query', 'path'])
  } else if (tool === 'web_search' || tool === 'web_fetch' || tool === 'skill' || tool === 'remember') {
    detail = pickArg(args, ['query', 'url', 'name', 'text'])
  } else if (tool === 'timeline_read' || tool === 'timeline_tasks' || tool === 'timeline_pull' || tool === 'timeline_tree') {
    detail = pickArg(args, ['status', 'task', 'title', 'action'])
  } else if (tool === 'ask_user_question') {
    detail = pickArg(args, ['question', 'text'])
  } else {
    detail = pickArg(args, ['description', 'summary', 'title', 'file_path', 'path', 'command', 'query', 'name', 'raw'])
  }
  detail = cleanText(detail, 88)
  return { label, detail, summary: cleanText(`${label}${detail ? ' · ' + detail : ''}`, SUMMARY_MAX) }
}

function textFromContent(content) {
  if (typeof content === 'string') return content
  if (!Array.isArray(content)) return ''
  const parts = []
  for (const block of content) {
    if (!block || typeof block !== 'object') continue
    if (block.type === 'text' && typeof block.text === 'string') parts.push(block.text)
    else if (block.type === 'reasoning' && typeof block.text === 'string') parts.push(block.text)
  }
  return parts.join(' ')
}

function basenameOf(cwd) {
  if (!cwd) return ''
  const cleaned = String(cwd).replace(/[\\/]+$/, '')
  const parts = cleaned.split(/[\\/]/).filter(Boolean)
  return parts.length ? parts[parts.length - 1] : cleaned
}

function createState(id) {
  return {
    id: String(id || ''),
    cwd: '',
    project: '',
    provider: '',
    model: '',
    status: 'idle',
    summary: '等待 DSH 任务…',
    step: 0,
    totalSteps: 0,
    turn: 0,
    tokens: 0,
    inputTokens: 0,
    outputTokens: 0,
    cacheReadTokens: 0,
    cacheWriteTokens: 0,
    reasoningTokens: 0,
    turnStartedAt: 0,
    lastActivityAt: Date.now(),
    finishedAt: 0,
    running: false,
    error: '',
    logs: [],
    activeTools: new Map(),
    stream: { kind: '', text: '' },
    lastPublishedAt: 0,
  }
}

function addLog(st, text) {
  const line = `[${timeLabel()}] ${cleanText(text, 400)}`
  st.logs.push(line)
  if (st.logs.length > MAX_LOGS) st.logs.splice(0, st.logs.length - MAX_LOGS)
}

function addUsage(st, usage) {
  if (!usage || typeof usage !== 'object') return false
  const input = Number(usage.inputTokens) || 0
  const output = Number(usage.outputTokens) || 0
  const total = Number.isFinite(Number(usage.totalTokens)) && usage.totalTokens !== undefined
    ? Number(usage.totalTokens)
    : input + output
  if (input === 0 && output === 0 && total === 0) return false
  st.inputTokens += input
  st.outputTokens += output
  st.cacheReadTokens += Number(usage.cacheReadTokens) || 0
  st.cacheWriteTokens += Number(usage.cacheWriteTokens) || 0
  st.reasoningTokens += Number(usage.reasoningTokens) || 0
  st.tokens += total
  return true
}

export function createProgressTracker(options = {}) {
  const getProgressPath = options.progressPath
  const debug = typeof options.debug === 'function' ? options.debug : null
  const states = new Map()
  let timer = null
  let disposed = false
  let lastWrittenJson = ''
  let lastWriteAt = 0

  function logDebug(...parts) {
    if (!debug) return
    try { debug(...parts) } catch { /* never let diagnostics break tracking */ }
  }

  function noteSession(st, session) {
    if (!session || !st) return
    try {
      const header = session.header || {}
      if (header.cwd && header.cwd !== st.cwd) {
        st.cwd = String(header.cwd)
        st.project = basenameOf(st.cwd)
      }
      const ctxInfo = typeof session.requestContext === 'function' ? session.requestContext() : null
      if (ctxInfo) {
        if (ctxInfo.model) st.model = String(ctxInfo.model)
        if (ctxInfo.provider) st.provider = String(ctxInfo.provider)
      }
    } catch { /* header is optional */ }
  }

  function isChildSession(session) {
    const header = session?.header || {}
    if (header.origin === 'subagent' || header.origin === 'side') return true
    if (header.parentSession) return true
    return false
  }

  function applyEvent(st, session, event, live) {
    if (!event || typeof event !== 'object') return
    noteSession(st, session)
    const data = event.data || {}
    switch (event.type) {
      case 'turn/start': {
        st.turn = Number(data.turn) || st.turn + 1
        st.step = 0
        st.turnStartedAt = Date.now()
        st.finishedAt = 0
        st.running = true
        st.status = 'thinking'
        st.error = ''
        st.summary = '开始处理这一轮任务…'
        st.activeTools.clear()
        st.stream = { kind: '', text: '' }
        if (live) addLog(st, `第 ${st.turn} 轮任务开始`)
        break
      }
      case 'user/message': {
        if (live) {
          const text = cleanText(textFromContent(data.message?.content ?? data.content), 120)
          if (text) addLog(st, `收到消息：${text}`)
        }
        break
      }
      case 'step/start': {
        st.turn = Number(data.turn) || st.turn
        st.step = Number(data.step) || st.step + 1
        st.running = true
        st.status = 'thinking'
        st.error = ''
        st.summary = `思考中 · 第 ${st.turn} 轮 第 ${st.step} 步`
        st.stream = { kind: '', text: '' }
        if (live) addLog(st, `思考中：第 ${st.turn} 轮 · 第 ${st.step} 步`)
        break
      }
      case 'assistant/message': {
        const message = data.message || {}
        const source = message.source || {}
        if (source.model) st.model = String(source.model)
        if (source.provider) st.provider = String(source.provider)
        const used = addUsage(st, data.usage)
        const blocks = Array.isArray(message.content) ? message.content : []
        const toolCalls = blocks.filter(b => b && b.type === 'tool-call').length
        if (st.status !== 'error') {
          st.status = 'thinking'
          st.summary = toolCalls > 0
            ? `模型决定调用 ${toolCalls} 个工具…`
            : '模型回复完成 · 整理本轮结果…'
        }
        const text = cleanText(textFromContent(blocks), 120)
        if (live) {
          if (used) addLog(st, `模型回复：${toolCalls > 0 ? `请求 ${toolCalls} 个工具` : (text || '文字回复')} · 累计 ${formatTokens(st.tokens)} tokens`)
          else if (text) addLog(st, `模型回复：${text}`)
        }
        st.stream = { kind: '', text: '' }
        break
      }
      case 'tool/call': {
        st.turn = Number(data.turn) || st.turn
        st.step = Math.max(st.step, Number(data.step) || 0)
        const desc = describeTool(data.name, data.arguments)
        st.running = true
        st.status = 'running'
        st.error = ''
        st.summary = `正在运行：${desc.summary}`
        st.activeTools.set(String(data.callId || ''), {
          name: data.name,
          label: desc.label,
          summary: desc.summary,
          startedAt: Date.now(),
        })
        st.stream = { kind: '', text: '' }
        if (live) addLog(st, `调用工具：${desc.summary}`)
        break
      }
      case 'tool/result': {
        const message = data.message || {}
        const callId = String(message.toolCallId || data.callId || '')
        const call = callId ? st.activeTools.get(callId) : undefined
        if (callId) st.activeTools.delete(callId)
        const label = call?.label || '工具'
        const isError = !!data.error || !!message.isError
        if (isError) {
          const detail = errorToString(data.error || textFromContent(message.content) || '工具返回错误')
          st.status = 'error'
          st.error = `${label}：${detail}`
          st.summary = `工具失败：${label} · ${detail}`
          if (live) addLog(st, `出错：${label} · ${detail}`)
        } else {
          const elapsed = call ? Date.now() - call.startedAt : 0
          if (st.status !== 'error') {
            st.status = 'thinking'
            st.error = ''
            st.summary = `${label}完成 · 继续思考中…`
          }
          if (live) addLog(st, `完成：${label}${elapsed > 0 ? ` · 耗时 ${elapsed} ms` : ''}`)
        }
        break
      }
      case 'request/header': {
        const config = data.header?.config || {}
        if (config.model) st.model = String(config.model)
        if (config.provider) st.provider = String(config.provider)
        break
      }
      case 'request/context': {
        if (data.model) st.model = String(data.model)
        if (data.provider) st.provider = String(data.provider)
        break
      }
      case 'turn/end': {
        st.running = false
        st.finishedAt = Date.now()
        st.activeTools.clear()
        st.stream = { kind: '', text: '' }
        const reason = data.reason || {}
        const kind = reason.kind || 'completed'
        if (kind === 'completed') {
          st.status = 'done'
          st.error = ''
          st.summary = cleanText(`本轮完成 · ${st.step} 步 · ${formatTokens(st.tokens)} tokens`, SUMMARY_MAX)
          if (live) addLog(st, `本轮完成：共 ${st.step} 步，累计 ${formatTokens(st.tokens)} tokens`)
        } else if (kind === 'error') {
          const detail = errorToString(reason.error || '未知错误')
          st.status = 'error'
          st.error = detail
          st.summary = cleanText(`执行出错：${detail}`, SUMMARY_MAX)
          if (live) addLog(st, `执行出错：${detail}`)
        } else if (kind === 'aborted' || kind === 'interrupted') {
          st.status = 'done'
          st.error = ''
          st.summary = cleanText(`任务已中断 · ${st.step} 步`, SUMMARY_MAX)
          if (live) addLog(st, `任务已中断（${kind}）`)
        } else if (kind === 'max-tokens') {
          st.status = 'done'
          st.error = ''
          st.summary = '达到最大输出长度，本轮结束'
          if (live) addLog(st, '本轮因输出长度上限结束')
        } else {
          st.status = 'done'
          st.summary = cleanText(`本轮结束 · ${st.step} 步`, SUMMARY_MAX)
          if (live) addLog(st, `本轮结束（${kind}）`)
        }
        break
      }
      default:
        break
    }
    st.lastActivityAt = Date.now()
  }

  function pickCurrent() {
    const list = [...states.values()]
    if (list.length === 0) return null
    const running = list.filter(st => st.running || st.status === 'running' || st.status === 'thinking' || st.status === 'waiting_background')
    const pool = running.length > 0 ? running : list
    pool.sort((a, b) => (b.lastActivityAt || 0) - (a.lastActivityAt || 0))
    return pool[0]
  }

  function buildSnapshot() {
    const nowMs = Date.now()
    const st = pickCurrent()
    if (!st) {
      return {
        status: 'idle',
        summary: '等待 DSH 任务…',
        step: 0,
        total_steps: 0,
        project: '',
        model: '',
        elapsed_sec: 0,
        tokens: 0,
        cache_hit_pct: 0.0,
        cost: 0.0,
        background_tasks: 0,
        updated_at: nowSeconds(),
        error: '',
        logs: [],
      }
    }
    let elapsedSec = 0
    if (st.turnStartedAt > 0) {
      const end = st.running ? nowMs : (st.finishedAt || nowMs)
      elapsedSec = Math.max(0, Math.round((end - st.turnStartedAt) / 1000))
    }
    // DeepSeek usage reports uncached input, cache hits and (rarely) cache
    // writes separately. The hit rate is cache reads over all prompt tokens.
    const promptTokens = st.inputTokens + st.cacheReadTokens + st.cacheWriteTokens
    const cacheHit = promptTokens > 0
      ? Math.round(clamp((st.cacheReadTokens / promptTokens) * 100, 0, 100) * 10) / 10
      : 0.0
    const status = st.running && (st.status === 'done' || st.status === 'idle') ? 'thinking' : st.status
    return {
      status,
      summary: cleanText(st.summary || '等待 DSH 任务…', SUMMARY_MAX),
      step: Math.max(0, Number(st.step) || 0),
      total_steps: 0,
      project: st.project || '',
      model: st.model || '',
      elapsed_sec: elapsedSec,
      tokens: Math.round(st.tokens || 0),
      cache_hit_pct: cacheHit,
      cost: 0.0,
      background_tasks: st.activeTools ? st.activeTools.size : 0,
      updated_at: nowSeconds(),
      error: st.error || '',
      logs: st.logs.slice(-MAX_LOGS),
    }
  }

  function writeSnapshot(snapshot) {
    const file = getProgressPath()
    if (!file) return
    const dir = path.dirname(file)
    try { if (!existsSync(dir)) mkdirSync(dir, { recursive: true }) } catch { /* best effort */ }
    const text = JSON.stringify(snapshot, null, 2) + '\n'
    const tmp = `${file}.${process.pid}.tmp`
    let wrote = false
    try {
      writeFileSync(tmp, text, 'utf8')
      for (let attempt = 0; attempt < 4; attempt++) {
        try {
          renameSync(tmp, file)
          wrote = true
          break
        } catch {
          // Windows may briefly refuse replace while the HUD is reading.
          Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, 12)
        }
      }
    } catch (error) {
      logDebug('progress write failed', errorToString(error))
    } finally {
      if (!wrote) { try { unlinkSync(tmp) } catch { /* ignore */ } }
    }
    if (wrote) { lastWrittenJson = text; lastWriteAt = Date.now() }
  }

  function publish(force = false) {
    if (disposed) return
    try {
      const now = Date.now()
      if (!force && now - lastWriteAt < 60) return
      const snapshot = buildSnapshot()
      const text = JSON.stringify(snapshot, null, 2) + '\n'
      // The heartbeat timer rewrites even when unchanged (updated_at moves).
      writeSnapshot(snapshot)
    } catch (error) {
      logDebug('publish failed', errorToString(error))
    }
  }

  function schedulePublish() {
    if (disposed) return
    try {
      const st = pickCurrent()
      const now = Date.now()
      if (!st || now - st.lastPublishedAt < 320) return
      st.lastPublishedAt = now
      publish(true)
    } catch (error) {
      logDebug('schedulePublish failed', errorToString(error))
    }
  }

  function onSessionEvent(session, event) {
    if (disposed) return
    try {
      if (!session || !event || isChildSession(session)) return
      const id = String(session.id || '')
      if (!id) return
      let st = states.get(id)
      const first = !st
      if (first) {
        st = createState(id)
        states.set(id, st)
        try {
          const prior = typeof session.ownEvents === 'function' ? session.ownEvents() : []
          const currentSeq = typeof event.seq === 'number' ? event.seq : Infinity
          for (const old of prior || []) {
            if (!old || (typeof old.seq === 'number' && old.seq >= currentSeq)) continue
            try { applyEvent(st, session, old, false) } catch { /* ignore malformed history */ }
          }
        } catch (error) {
          logDebug('history replay failed', errorToString(error))
        }
      }
      applyEvent(st, session, event, true)
      // Coalesce bursts of session events into one write; token deltas, stream
      // chunks and bookkeeping events can arrive dozens of times per second.
      schedulePublish()
    } catch (error) {
      logDebug('onSessionEvent failed', errorToString(error))
    }
  }

  function onStream(payload) {
    if (disposed) return
    try {
      const agent = payload?.agent
      const frame = payload?.frame
      if (!agent || !frame) return
      const st = states.get(String(agent.id || ''))
      if (!st || !st.running) return
      if (frame.type === 'start') {
        st.stream = { kind: '', text: '' }
        return
      }
      if (frame.type === 'end') {
        st.stream = { kind: '', text: '' }
        return
      }
      if (frame.type !== 'chunk') return
      const chunk = frame.chunk
      if (!chunk || typeof chunk !== 'object') return
      if (chunk.type === 'reasoning-delta') {
        // Never mirror hidden reasoning onto the desktop. Show only the phase.
        st.lastActivityAt = Date.now()
        if (st.stream.kind !== 'reasoning') {
          st.stream.kind = 'reasoning'
          st.status = 'thinking'
          st.summary = '思考中 · 正在分析下一步…'
          schedulePublish()
        }
      } else if (chunk.type === 'text-delta') {
        // A draft reply can change mid-stream; wait for the committed message.
        st.lastActivityAt = Date.now()
        if (st.stream.kind !== 'text') {
          st.stream.kind = 'text'
          st.status = 'running'
          st.summary = '正在生成回复…'
          schedulePublish()
        }
      }
    } catch (error) {
      logDebug('onStream failed', errorToString(error))
    }
  }

  function onAgentStatus(payload) {
    if (disposed) return
    try {
      const agent = payload?.agent
      const status = payload?.status
      if (!agent) return
      const st = states.get(String(agent.id || ''))
      if (!st) return
      if (status === 'running') {
        st.running = true
      } else if (status === 'idle') {
        st.running = false
        if (st.status === 'running' || st.status === 'thinking' || st.status === 'waiting_background') {
          st.status = 'done'
          st.finishedAt = Date.now()
          st.summary = cleanText(`本轮结束 · ${st.step} 步 · ${formatTokens(st.tokens)} tokens`, SUMMARY_MAX)
          addLog(st, '代理已空闲')
        }
      }
      st.lastActivityAt = Date.now()
      publish(true)
    } catch (error) {
      logDebug('onAgentStatus failed', errorToString(error))
    }
  }

  function onAgentError(payload) {
    if (disposed) return
    try {
      const agent = payload?.agent
      if (!agent) return
      let st = states.get(String(agent.id || ''))
      if (!st) {
        st = createState(agent.id)
        states.set(String(agent.id), st)
      }
      const detail = errorToString(payload?.error)
      st.status = 'error'
      st.running = false
      st.finishedAt = Date.now()
      st.error = detail
      st.summary = cleanText(`执行出错：${detail}`, SUMMARY_MAX)
      addLog(st, `代理报错：${detail}`)
      st.lastActivityAt = Date.now()
      publish(true)
    } catch (error) {
      logDebug('onAgentError failed', errorToString(error))
    }
  }

  function start() {
    if (disposed || timer) return
    // Overwrite any leftover demo/simulated snapshot immediately.
    publish(true)
    timer = setInterval(() => {
      try { publish(true) } catch { /* publish already guards */ }
    }, 1000)
    if (typeof timer.unref === 'function') timer.unref()
  }

  function dispose() {
    if (disposed) return
    try {
      const idle = {
        status: 'idle',
        summary: 'DSH 已关闭 · 等待下次启动',
        step: 0,
        total_steps: 0,
        project: '',
        model: '',
        elapsed_sec: 0,
        tokens: 0,
        cache_hit_pct: 0,
        cost: 0,
        background_tasks: 0,
        updated_at: nowSeconds(),
        error: '',
        logs: [],
      }
      writeSnapshot(idle)
    } catch { /* best effort */ }
    disposed = true
    if (timer) { clearInterval(timer); timer = null }
    states.clear()
  }

  return {
    start,
    dispose,
    publish,
    onSessionEvent,
    onStream,
    onAgentStatus,
    onAgentError,
    // exposed for automated tests
    _states: states,
    _buildSnapshot: buildSnapshot,
  }
}

export default { createProgressTracker, describeTool }
