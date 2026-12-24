/**
 * sound-alert 1.3.0 — 任务结束 / 需要你回答时：弹小窗 + 一直响铃，按「知道了」才停。
 *
 * 事件：
 *   agent/status → idle        本轮跑完
 *   tools/pre-execute          调 ask_user_question（等你回答）
 *
 * 弹窗由同目录 notify.ps1 负责（WinForms，置顶，单实例，按间隔反复播放 wav）。
 * 改界面/音色只需改 notify.ps1 或配置文件，不需要重启。
 *
 * 配置文件：<DSH_HOME 或 用户目录>\sound-alert.json
 *   { "done": "Alarm01.wav", "ask": "Alarm02.wav", "popup": true,
 *     "ringSeconds": 5, "throttleMs": 1200, "skipSubagents": true }
 */
import { spawn } from 'node:child_process'
import { appendFileSync, mkdirSync, readFileSync, renameSync, statSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'

const HERE = fileURLToPath(new URL('.', import.meta.url))
const ROOT = process.env.DSH_HOME || process.env.USERPROFILE || '.'
const LOG = join(ROOT, 'sound-alert.log')
const CFG_FILE = join(ROOT, 'sound-alert.json')
const PS = join(process.env.SystemRoot || 'C:\\Windows', 'System32', 'WindowsPowerShell', 'v1.0', 'powershell.exe')
const MEDIA = join(process.env.SystemRoot || 'C:\\Windows', 'Media')
const NOTIFY = join(HERE, 'notify.ps1')
const POPUPS = new Set()
// Agent HUD (D:\DSH\AgentHUD) watches this tiny state file. It is written only
// when a real reminder fires, so the desktop HUD can stay awake and echo the
// reminder without touching the DSH model connection or polling anything else.
const ALERT_DIR = join(process.env.APPDATA || join(ROOT, 'AppData', 'Roaming'), 'AgentHUD')
const ALERT_FILE = join(ALERT_DIR, 'alert.json')
let alertSeq = 0

const DEFAULTS = {
  done: 'done.wav',
  ask: 'ask.wav',
  popup: true,
  ringSeconds: 5,
  throttleMs: 1200,
  skipSubagents: true,
}

function logLine(text) {
  try {
    appendFileSync(LOG, new Date().toISOString() + ' ' + text + '\n')
  } catch {
    // 日志失败不影响播放
  }
}

function readConfig() {
  try {
    return { ...DEFAULTS, ...JSON.parse(readFileSync(CFG_FILE, 'utf8')) }
  } catch {
    return { ...DEFAULTS }
  }
}

function writeAlertState(payload) {
  try {
    mkdirSync(ALERT_DIR, { recursive: true })
    const tmp = ALERT_FILE + '.' + process.pid + '.' + (++alertSeq) + '.tmp'
    writeFileSync(tmp, JSON.stringify(payload), 'utf8')
    renameSync(tmp, ALERT_FILE)
  } catch (e) {
    logLine('alert state write error: ' + e.message)
  }
}

function readAlertState() {
  try {
    return JSON.parse(readFileSync(ALERT_FILE, 'utf8'))
  } catch {
    return null
  }
}

function clearAlertState(reason, id) {
  try {
    if (id) {
      const current = readAlertState()
      if (!current || current.id !== id || current.kind === 'clear') return
    }
    writeAlertState({ version: 1, kind: 'clear', reason: reason || 'done', at: Date.now() / 1000 })
  } catch (e) {
    logLine('alert state clear error: ' + e.message)
  }
}

/* 先找插件自带的两段音，再退回系统 Media 目录，都没有就用报警音兜底 */
function resolveWav(name) {
  const assets = join(HERE, 'assets')
  const fallback = join(assets, 'done.wav')
  if (!name) return fallback
  if (/^(?:[A-Za-z]:\\|\/)/.test(name)) {
    try {
      if (statSync(name).isFile()) return name
    } catch { /* 用兜底 */ }
    return fallback
  }
  const own = join(assets, name)
  try {
    if (statSync(own).isFile()) return own
  } catch { /* 继续找系统目录 */ }
  const sys = join(MEDIA, name)
  try {
    if (statSync(sys).isFile()) return sys
  } catch { /* 用兜底 */ }
  return fallback
}

function showPopup(title, message, wav, ringSeconds, tag, meta, alertId) {
  try {
    const child = spawn(PS, ['-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-WindowStyle', 'Hidden',
      '-File', NOTIFY, '-Title', title, '-Message', message, '-Sound', wav, '-Interval', String(ringSeconds),
      '-Kind', tag === 'ask' ? 'ask' : 'done', '-Meta', meta || ''], {
      windowsHide: true,
      stdio: ['ignore', 'pipe', 'pipe'],
    })
    POPUPS.add(child)
    let out = ''
    child.stdout.on('data', (d) => { out += d })
    child.on('error', (e) => logLine(tag + ' popup spawn error: ' + e.message))
    child.on('exit', (code) => {
      POPUPS.delete(child)
      logLine(`${tag} popup exit=${code}${out.trim() ? ' ' + out.trim() : ''}`)
      // 点了「知道了」/按 Esc/自动关闭：告诉 HUD 可以退出提醒态了。
      // 只清除自己那一张提醒，不误伤后来更新的一条。
      clearAlertState('ack', alertId)
    })
  } catch (e) {
    logLine(tag + ' popup throw: ' + e.message)
  }
}

function playWav(file, fallbackFrequency, tag) {
  const target = String(file || '').replace(/'/g, "''")
  const script = `try { (New-Object System.Media.SoundPlayer '${target}').PlaySync(); Write-Output 'PLAYED_WAV' } catch { try { [console]::Beep(${fallbackFrequency}, 260); Write-Output 'PLAYED_BEEP' } catch { Write-Output ('FAILED ' + $_.Exception.Message) } }`
  try {
    const child = spawn(PS, ['-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-WindowStyle', 'Hidden', '-Command', script], {
      windowsHide: true,
      stdio: ['ignore', 'pipe', 'pipe'],
    })
    let out = ''
    child.stdout.on('data', (d) => { out += d })
    child.on('error', (e) => logLine(tag + ' spawn error: ' + e.message))
    child.on('exit', (code) => logLine(`${tag} exit=${code} result=${out.trim() || '-'}`))
  } catch (e) {
    logLine(tag + ' throw: ' + e.message)
  }
}

export function apply(ctx, config = {}) {
  let lastAt = 0

  const once = (throttleMs) => {
    const now = Date.now()
    if (now - lastAt < throttleMs) return false
    lastAt = now
    return true
  }

  const isSubagent = (agent, skip) => {
    if (!skip) return false
    try {
      const header = agent?.session?.header
      if (!header) return false
      if (header.parentSession) return true
      return Number(header.delegationDepth || 0) > 0
    } catch {
      return false
    }
  }

  logLine('apply 1.3.1 notify=' + NOTIFY + ' config=' + JSON.stringify(config || {}))

  const clock = () => {
    const d = new Date()
    const pad = (n) => String(n).padStart(2, '0')
    return pad(d.getHours()) + ':' + pad(d.getMinutes())
  }

  /* 弹窗标题：优先用会话名，拿不到就用通用说法 */
  const pickTitle = (payload, fallback) => {
    try {
      const agent = payload?.agent || {}
      const header = agent.header || agent.session?.header || {}
      const raw = typeof header.title === 'string' ? header.title.trim() : ''
      return raw ? raw.slice(0, 36) : fallback
    } catch {
      return fallback
    }
  }

  const fire = (kind, title, message) => {
    const cfg = readConfig()
    const wav = resolveWav(kind === 'ask' ? cfg.ask : cfg.done)
    const alertId = Date.now().toString(36) + '-' + Math.random().toString(36).slice(2, 8)
    writeAlertState({
      version: 1, kind, id: alertId, title: String(title || '').slice(0, 80),
      message: String(message || '').slice(0, 120), at: Date.now() / 1000,
    })
    if (cfg.popup === false) {
      playWav(wav, kind === 'ask' ? 1318 : 880, kind)
      return
    }
    const ring = Number(cfg.ringSeconds) || 5
    showPopup(title, message, wav, ring, kind, 'DeepSeek Harness · ' + clock(), alertId)
  }

  const closePopups = () => {
    for (const child of POPUPS) {
      try { child.kill() } catch { }
    }
    POPUPS.clear()
  }

  ctx.on('agent/status', (payload) => {
    if (!payload) return
    if (payload.status === 'running') {
      // 用户又开始对话了，等于已经“回应”过，关掉还在响的窗口
      closePopups()
      clearAlertState('running')
      return
    }
    if (payload.status !== 'idle') return
    const cfg = readConfig()
    if (isSubagent(payload.agent, cfg.skipSubagents !== false)) {
      logLine('idle skipped (subagent)')
      return
    }
    if (!once(Number(cfg.throttleMs) || 1200)) return
    fire('done', pickTitle(payload, '这一轮跑完了'), '跑完了，回来看一眼吧')
  })

  ctx.on('tools/pre-execute', async (exec, next) => {
    if (exec?.name === 'ask_user_question') {
      const cfg = readConfig()
      if (once(Number(cfg.throttleMs) || 1200)) {
        fire('ask', '有个问题在等你', '它在等你回答，回来看一眼吧')
      }
    }
    return next()
  })
}
