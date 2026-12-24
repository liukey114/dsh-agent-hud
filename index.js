/**
 * Agent HUD — host half.
 *
 * Owns the config file shared with agent_hud.py, starts the floating window as a
 * detached process when the DSH client loads, and exposes a tiny same-origin API
 * for the sidebar console. The HUD outlives DSH: closing the app/disabling this
 * plugin does not stop it.
 */
import { spawn, spawnSync } from 'node:child_process'
import {
  appendFileSync, closeSync, existsSync, mkdirSync, openSync, readFileSync, renameSync,
  statSync, unlinkSync, writeFileSync,
} from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { createProgressTracker } from './tracker.js'

export const name = 'agent-hud'
export const inject = ['webServer']

const ROOT = path.dirname(fileURLToPath(import.meta.url))
const HUD_SCRIPT = path.join(ROOT, 'agent_hud.py')
const APP_DATA = process.env.APPDATA || path.join(os.homedir(), 'AppData', 'Roaming')
const STATE_DIR = path.join(APP_DATA, 'AgentHUD')
const CONFIG_PATH = path.join(STATE_DIR, 'config.json')
const PID_PATH = path.join(STATE_DIR, 'hud.pid')
const LOG_PATH = path.join(STATE_DIR, 'hud.log')
const TRACKER_LOG_PATH = path.join(STATE_DIR, 'tracker.log')
const API_BASE = '/api/agent-hud'
const LOG_LINE_CHOICES = [50, 100, 200, 400, 600, 1000]

const DEFAULT_THEME = {
  preset: 'amber',
  running: { head: '#FFF0C4', tail: '#E8A33D', fps: 15, period: 4.6, trail: 0.62, width: 3.0, alpha: 0.95 },
  waiting: { head: '#ECC26E', tail: '#B48948', fps: 10, period: 9.0, trail: 0.40, width: 2.4, alpha: 0.72 },
  error: { head: '#FF8A80', tail: '#FFB054', fps: 15, period: 2.4, trail: 0.55, width: 3.2, alpha: 1.0 },
}

const FLOW_LIMITS = {
  running: { fps: [8, 24], period: [0.8, 8.0], trail: [0.06, 0.85], width: [1.4, 5.0], alpha: [0.30, 1.0] },
  waiting: { fps: [6, 20], period: [2.0, 15.0], trail: [0.06, 0.85], width: [1.2, 4.5], alpha: [0.30, 1.0] },
  error: { fps: [8, 24], period: [0.6, 5.0], trail: [0.08, 0.85], width: [1.4, 5.0], alpha: [0.40, 1.0] },
}

function defaultConfig() {
  return {
    progress_path: '',
    opacity: 1.0,
    log_lines: 200,
    summary_mode: 'local',
    flash: {
      enabled: false,
      api_key: '',
      base_url: 'https://api.deepseek.com',
      model: 'deepseek-chat',
      timeout_sec: 10.0,
      min_interval_sec: 8.0,
      max_chars: 1200,
    },
    window: { x: null, y: null, collapsed: false },
    popup: { width: 640, height: 380 },
    theme: JSON.parse(JSON.stringify(DEFAULT_THEME)),
  }
}

function isObject(value) {
  return value !== null && typeof value === 'object' && !Array.isArray(value)
}

function clamp(value, lo, hi) {
  return Math.max(lo, Math.min(hi, value))
}

function clampNumber(value, lo, hi, fallback) {
  const n = typeof value === 'number' ? value : Number(value)
  return Number.isFinite(n) ? clamp(n, lo, hi) : fallback
}

function normalizeHex(value, fallback) {
  if (typeof value !== 'string') return fallback
  const s = value.trim()
  return /^#[0-9a-fA-F]{6}$/.test(s) ? s.toUpperCase() : fallback
}

function normalizeTheme(raw) {
  const out = JSON.parse(JSON.stringify(DEFAULT_THEME))
  if (!isObject(raw)) return out
  if (typeof raw.preset === 'string') out.preset = raw.preset.slice(0, 32)
  for (const [mode, limits] of Object.entries(FLOW_LIMITS)) {
    const src = raw[mode]
    if (!isObject(src)) continue
    out[mode].head = normalizeHex(src.head, out[mode].head)
    out[mode].tail = normalizeHex(src.tail, out[mode].tail)
    for (const [key, [lo, hi]] of Object.entries(limits)) {
      const v = clampNumber(src[key], lo, hi, out[mode][key])
      out[mode][key] = key === 'fps' ? Math.round(v) : Math.round(v * 1000) / 1000
    }
  }
  return out
}

function normalizeConfig(raw) {
  const base = defaultConfig()
  const r = isObject(raw) ? raw : {}
  const flash = { ...base.flash, ...(isObject(r.flash) ? r.flash : {}) }
  const win = { ...base.window, ...(isObject(r.window) ? r.window : {}) }
  const popup = { ...base.popup, ...(isObject(r.popup) ? r.popup : {}) }
  const logLines = Number(r.log_lines)
  return {
    ...base,
    ...r,
    opacity: clampNumber(r.opacity, 0.6, 1.0, base.opacity),
    log_lines: LOG_LINE_CHOICES.includes(logLines) ? logLines : base.log_lines,
    summary_mode: r.summary_mode === 'flash' ? 'flash' : 'local',
    flash,
    window: win,
    popup,
    theme: normalizeTheme(r.theme),
  }
}

function ensureStateDir() {
  mkdirSync(STATE_DIR, { recursive: true })
}

function readRawConfig() {
  try {
    if (!existsSync(CONFIG_PATH)) return {}
    const parsed = JSON.parse(readFileSync(CONFIG_PATH, 'utf8'))
    return isObject(parsed) ? parsed : {}
  } catch {
    return {}
  }
}

function readConfig() {
  let raw = readRawConfig()
  if (!isObject(raw) || Object.keys(raw).length === 0) return defaultConfig()
  return normalizeConfig(raw)
}

function writeConfig(config) {
  ensureStateDir()
  const tmp = `${CONFIG_PATH}.${process.pid}.${Date.now()}.tmp`
  writeFileSync(tmp, JSON.stringify(config, null, 2) + '\n', 'utf8')
  let lastError
  for (let attempt = 0; attempt < 4; attempt++) {
    try {
      renameSync(tmp, CONFIG_PATH)
      return
    } catch (error) {
      lastError = error
      // Windows can briefly refuse a replace while the HUD is reading the file.
      Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, 15)
    }
  }
  try { unlinkSync(tmp) } catch { /* best effort */ }
  throw lastError
}

function ensureConfigFile() {
  ensureStateDir()
  if (!existsSync(CONFIG_PATH)) writeConfig(defaultConfig())
}

function applyPatch(patch) {
  const current = readRawConfig()
  const nextRaw = { ...current }
  if ('opacity' in patch) nextRaw.opacity = clampNumber(patch.opacity, 0.6, 1.0, readConfig().opacity)
  if ('log_lines' in patch) {
    const n = Number(patch.log_lines)
    if (LOG_LINE_CHOICES.includes(n)) nextRaw.log_lines = n
  }
  if ('summary_mode' in patch) nextRaw.summary_mode = patch.summary_mode === 'flash' ? 'flash' : 'local'
  if (isObject(patch.theme)) {
    const currentTheme = normalizeTheme(current.theme)
    const incoming = patch.theme
    const mergedTheme = {
      ...currentTheme,
      ...incoming,
      running: { ...currentTheme.running, ...(isObject(incoming.running) ? incoming.running : {}) },
      waiting: { ...currentTheme.waiting, ...(isObject(incoming.waiting) ? incoming.waiting : {}) },
      error: { ...currentTheme.error, ...(isObject(incoming.error) ? incoming.error : {}) },
    }
    nextRaw.theme = normalizeTheme(mergedTheme)
  }
  if (isObject(patch.flash)) {
    nextRaw.flash = { ...(isObject(current.flash) ? current.flash : {}), ...patch.flash }
  }
  const next = normalizeConfig(nextRaw)
  writeConfig(next)
  return next
}

function publicConfig(cfg) {
  return {
    opacity: cfg.opacity,
    log_lines: cfg.log_lines,
    summary_mode: cfg.summary_mode,
    progress_path: cfg.progress_path || '',
    theme: cfg.theme,
    flash: {
      enabled: !!cfg.flash.enabled,
      has_key: typeof cfg.flash.api_key === 'string' && cfg.flash.api_key.length > 0,
      model: cfg.flash.model,
    },
  }
}

// ───────────────────────────── process management ─────────────────────────────
let pythonCache = ''
let lastLaunch = { pid: 0, at: 0, error: '' }

function findPython() {
  if (pythonCache && existsSync(pythonCache)) return pythonCache
  const env = process.env.AGENT_HUD_PYTHON
  const home = os.homedir()
  const local = process.env.LOCALAPPDATA || path.join(home, 'AppData', 'Local')
  const candidates = [
    env,
    path.join(home, '.dsh', 'dsh-runtimes', 'dsh-primary-runtime', 'dependencies', 'python', 'python.exe'),
    path.join(local, 'Programs', 'DeepSeek Harness', 'resources', 'runtime', 'python', 'python.exe'),
    path.join(local, 'Programs', 'Python', 'Python313', 'python.exe'),
    path.join(local, 'Programs', 'Python', 'Python312', 'python.exe'),
    path.join(local, 'Programs', 'Python', 'Python311', 'python.exe'),
    path.join(local, 'Programs', 'Python', 'Python310', 'python.exe'),
    path.join(home, 'AppData', 'Local', 'Programs', 'Python', 'Python313', 'python.exe'),
    path.join(home, 'AppData', 'Local', 'Programs', 'Python', 'Python312', 'python.exe'),
    path.join(home, 'AppData', 'Local', 'Programs', 'Python', 'Python311', 'python.exe'),
  ].filter(Boolean)
  for (const candidate of candidates) {
    if (existsSync(candidate)) { pythonCache = candidate; return candidate }
  }
  // Fall back to whatever `python` / `py` resolves to on PATH.
  for (const cmd of ['python', 'py']) {
    try {
      const found = spawnSync('where', [cmd], { encoding: 'utf8', timeout: 2500, windowsHide: true })
      const lines = String(found.stdout || '').split(/\r?\n/).map(s => s.trim()).filter(Boolean)
      for (const line of lines) {
        if (existsSync(line) && !/WindowsApps[\\/]python\.exe$/i.test(line)) { pythonCache = line; return line }
      }
    } catch { /* keep looking */ }
  }
  pythonCache = 'python'
  return pythonCache
}

function pidAlive(pid) {
  if (!Number.isInteger(pid) || pid <= 0) return false
  try {
    process.kill(pid, 0)
    return true
  } catch (error) {
    return error && error.code === 'EPERM'
  }
}

function readPidFile() {
  try {
    const pid = Number.parseInt(readFileSync(PID_PATH, 'utf8').trim(), 10)
    return Number.isInteger(pid) && pid > 0 ? pid : 0
  } catch {
    return 0
  }
}

function runtimeInfo() {
  const filePid = readPidFile()
  if (pidAlive(filePid)) return { running: true, pid: filePid, source: 'pidfile' }
  // A just-spawned HUD writes its pid file asynchronously; bridge that gap so a
  // quick second click cannot launch a duplicate instance.
  if (lastLaunch.pid && Date.now() - lastLaunch.at < 6000 && pidAlive(lastLaunch.pid)) {
    return { running: true, pid: lastLaunch.pid, source: 'pending', error: lastLaunch.error || '' }
  }
  return { running: false, pid: null, source: 'none', error: lastLaunch.error || '' }
}

function startHud(reason) {
  const info = runtimeInfo()
  if (info.running) return { ...info, already: true, reason }
  if (!existsSync(HUD_SCRIPT)) throw new Error(`agent_hud.py not found next to the plugin: ${HUD_SCRIPT}`)
  const python = findPython()
  ensureStateDir()
  ensureConfigFile()
  let fd = 0
  try { fd = openSync(LOG_PATH, 'a') } catch { fd = 0 }
  let child
  try {
    // -u keeps hud.log useful even when the child's stdout is a file on Windows.
    child = spawn(python, ['-u', HUD_SCRIPT, '--config', CONFIG_PATH], {
      cwd: ROOT,
      detached: true,
      stdio: ['ignore', fd || 'ignore', fd || 'ignore'],
      windowsHide: true,
      env: { ...process.env, PYTHONUNBUFFERED: '1', PYTHONIOENCODING: 'utf-8' },
    })
  } finally {
    if (fd) { try { closeSync(fd) } catch { /* ignore */ } }
  }
  lastLaunch = { pid: child.pid || 0, at: Date.now(), error: '' }
  child.on('error', error => { lastLaunch.error = String(error && error.message ? error.message : error) })
  child.unref()
  return { running: true, pid: child.pid || null, source: 'spawned', already: false, reason }
}

function stopHud() {
  const pids = new Set()
  const filePid = readPidFile()
  if (pidAlive(filePid)) pids.add(filePid)
  if (lastLaunch.pid && pidAlive(lastLaunch.pid)) pids.add(lastLaunch.pid)
  // A previous test/probe launch may have used another config directory, so
  // its pid never reached our pid file. Sweep every HUD parent process before
  // a restart: two windows would each re-assert WS_EX_TOPMOST and fight.
  if (process.platform === 'win32') {
    const sweep = [
      "$ErrorActionPreference='SilentlyContinue'",
      "Get-CimInstance Win32_Process -Filter \"Name like 'python%'\" |",
      "Where-Object { $_.CommandLine -like '*agent_hud.py*' -and $_.CommandLine -notlike '*--flow-worker*' } |",
      'ForEach-Object { Stop-Process -Id $_.ProcessId -Force }',
    ].join(' ')
    try {
      spawnSync('powershell.exe', ['-NoProfile', '-NonInteractive', '-Command', sweep], {
        windowsHide: true,
        timeout: 6000,
      })
    } catch { /* best effort; pid-file kill below still runs */ }
  }
  for (const id of pids) {
    try { process.kill(id) } catch { /* already gone */ }
  }
  for (let i = 0; i < 20 && pids.size > 0; i++) {
    let anyAlive = false
    for (const id of pids) if (pidAlive(id)) anyAlive = true
    if (!anyAlive) break
    Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, 50)
  }
  lastLaunch = { pid: 0, at: 0, error: '' }
  const alive = [...pids].filter(pidAlive)
  return { running: false, stopping: alive.length > 0, pid: alive[0] || null }
}

function sleep(ms) {
  return new Promise(resolve => setTimeout(resolve, ms))
}

function trackerLog(...parts) {
  try {
    ensureStateDir()
    // Keep diagnostics tiny: a bounded rolling trace, never raw message bodies.
    if (existsSync(TRACKER_LOG_PATH) && statSync(TRACKER_LOG_PATH).size > 384 * 1024) {
      writeFileSync(TRACKER_LOG_PATH, '', 'utf8')
    }
    const line = `[${new Date().toISOString()}] ${parts.map(part => typeof part === 'string' ? part : String(part)).join(' ')}\n`
    appendFileSync(TRACKER_LOG_PATH, line, 'utf8')
  } catch { /* diagnostics must never disturb the HUD or DSH */ }
}

// ───────────────────────────── state helpers ─────────────────────────────
function progressFile(cfg) {
  return cfg.progress_path || path.join(STATE_DIR, 'progress.json')
}

function readProgress(cfg) {
  try {
    const parsed = JSON.parse(readFileSync(progressFile(cfg), 'utf8'))
    if (!isObject(parsed)) return null
    return {
      status: String(parsed.status || ''),
      summary: String(parsed.summary || ''),
      step: Number(parsed.step) || 0,
      total_steps: Number(parsed.total_steps) || 0,
      project: String(parsed.project || ''),
      model: String(parsed.model || ''),
      background_tasks: Number(parsed.background_tasks) || 0,
      updated_at: Number(parsed.updated_at) || 0,
    }
  } catch {
    return null
  }
}

function revision() {
  try { return String(statSync(CONFIG_PATH).mtimeMs) } catch { return '0' }
}

function buildState() {
  const cfg = readConfig()
  return {
    ok: true,
    rev: revision(),
    config: publicConfig(cfg),
    defaults: {
      opacity: 1.0,
      log_lines: 200,
      summary_mode: 'local',
      theme: JSON.parse(JSON.stringify(DEFAULT_THEME)),
    },
    limits: FLOW_LIMITS,
    log_line_choices: LOG_LINE_CHOICES,
    runtime: runtimeInfo(),
    progress: readProgress(cfg),
  }
}

function sendJson(res, status, body) {
  const text = JSON.stringify(body)
  res.writeHead(status, {
    'Content-Type': 'application/json; charset=utf-8',
    'Content-Length': Buffer.byteLength(text),
    'Cache-Control': 'no-store',
    'X-Content-Type-Options': 'nosniff',
  })
  res.end(text)
}

function readJsonBody(req, limit = 32 * 1024) {
  return new Promise((resolve, reject) => {
    const chunks = []
    let size = 0
    req.on('data', chunk => {
      size += chunk.length
      if (size > limit) {
        reject(new Error('请求体过大'))
        req.destroy()
        return
      }
      chunks.push(chunk)
    })
    req.on('end', () => {
      if (chunks.length === 0) { resolve({}); return }
      try {
        const parsed = JSON.parse(Buffer.concat(chunks).toString('utf8'))
        if (!isObject(parsed)) throw new Error('需要一个 JSON 对象')
        resolve(parsed)
      } catch (error) { reject(new Error('请求体不是有效的 JSON：' + error.message)) }
    })
    req.on('error', reject)
  })
}

async function handleRequest(req, res) {
  const url = new URL(req.url || '/', 'http://agent-hud.local')
  let sub = url.pathname
  if (sub.startsWith(API_BASE)) sub = sub.slice(API_BASE.length) || '/'
  const method = (req.method || 'GET').toUpperCase()
  try {
    if (method === 'GET' && (sub === '/state' || sub === '/')) {
      sendJson(res, 200, buildState())
      return
    }
    if (method === 'POST' && sub === '/config') {
      const body = await readJsonBody(req)
      const patch = {}
      for (const key of ['opacity', 'log_lines', 'summary_mode', 'theme', 'flash']) {
        if (key in body) patch[key] = body[key]
      }
      applyPatch(patch)
      sendJson(res, 200, buildState())
      return
    }
    if (method === 'POST' && sub === '/action') {
      const body = await readJsonBody(req)
      const action = String(body.action || '')
      if (action === 'start') startHud('console')
      else if (action === 'stop') stopHud()
      else if (action === 'restart') {
        stopHud()
        await sleep(380)
        startHud('console-restart')
      } else {
        sendJson(res, 400, { ok: false, error: '未知操作' })
        return
      }
      await sleep(650)
      sendJson(res, 200, buildState())
      return
    }
    if (method === 'GET' && sub === '/health') {
      sendJson(res, 200, { ok: true })
      return
    }
    sendJson(res, 404, { ok: false, error: 'not found' })
  } catch (error) {
    sendJson(res, 400, { ok: false, error: String(error && error.message ? error.message : error) })
  }
}

/**
 * Called by Cordis when the plugin starts. The background startup is delayed a
 * little so it never competes with DSH's first paint.
 */
export function apply(ctx) {
  ctx.effect(() => {
    ensureStateDir()
    ensureConfigFile()
    let disposed = false

    const removeRoute = ctx.webServer.register({
      name: 'agent-hud',
      kind: 'prefix',
      path: API_BASE,
      auth: 'required',
      handler: handleRequest,
    })

    // Live task tracking: observe the host's own session events; never wrap or
    // modify tool execution. The tracker atomically writes progress.json.
    const tracker = createProgressTracker({
      progressPath: () => progressFile(readConfig()),
      debug: (...parts) => trackerLog(...parts),
    })
    const stopListeners = []
    const listen = (eventName, listener) => {
      try {
        const off = ctx.on(eventName, (...args) => {
          try { listener(...args) } catch (error) {
            trackerLog('listener failed', eventName, String(error && error.message ? error.message : error))
          }
        })
        if (typeof off === 'function') stopListeners.push(off)
      } catch (error) {
        trackerLog('subscribe failed', eventName, String(error && error.message ? error.message : error))
      }
    }
    listen('session/event', (session, event) => tracker.onSessionEvent(session, event))
    listen('agent/assistant-stream', payload => tracker.onStream(payload))
    listen('agent/status', payload => tracker.onAgentStatus(payload))
    listen('agent/error', payload => tracker.onAgentError(payload))
    tracker.start()
    trackerLog('tracker started')

    const timer = setTimeout(() => {
      if (disposed) return
      try { startHud('auto') } catch (error) {
        lastLaunch.error = String(error && error.message ? error.message : error)
        console.warn('[agent-hud] auto start failed:', lastLaunch.error)
      }
    }, 1200)

    return () => {
      disposed = true
      clearTimeout(timer)
      if (typeof removeRoute === 'function') removeRoute()
      for (const off of stopListeners) {
        try { off() } catch { /* listener already removed */ }
      }
      try { tracker.dispose() } catch { /* best effort */ }
      trackerLog('tracker stopped')
      // Intentionally leave the detached HUD running: it is a desktop companion,
      // not a child view of this page. `stop` is only triggered from the console.
    }
  })
}

export default { name, inject, apply }
