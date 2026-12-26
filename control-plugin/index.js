/**
 * DSH Agent HUD control — minimal host half.
 *
 * Only exposes a same-origin status/start API for the sidebar control card.
 * It does not subscribe to any DSH session/agent/model event, does not import
 * the old tracker, and does not auto-start anything on page load.
 */
import { spawn } from 'node:child_process'
import { existsSync, readFileSync } from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

export const name = 'agent-hud-control'
export const inject = ['webServer']

const API_BASE = '/api/agent-hud-control'
const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const LAUNCHER = path.join(ROOT, 'start_hud.vbs')
const APP_DATA = process.env.APPDATA || path.join(os.homedir(), 'AppData', 'Roaming')
const STATE_DIR = path.join(APP_DATA, 'AgentHUD')
const HUD_PID = path.join(STATE_DIR, 'hud.pid')
const WATCH_PID = path.join(STATE_DIR, 'watch.pid')
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms))

function pidFrom(file) {
  try {
    const pid = Number.parseInt(readFileSync(file, 'utf8').trim(), 10)
    return Number.isInteger(pid) && pid > 0 ? pid : 0
  } catch {
    return 0
  }
}

function alive(pid) {
  if (!Number.isInteger(pid) || pid <= 0) return false
  try {
    process.kill(pid, 0)
    return true
  } catch (error) {
    return error && error.code === 'EPERM'
  }
}

function runtime() {
  const hudPid = pidFrom(HUD_PID)
  const watchPid = pidFrom(WATCH_PID)
  return {
    hud: { running: alive(hudPid), pid: alive(hudPid) ? hudPid : 0 },
    watcher: { running: alive(watchPid), pid: alive(watchPid) ? watchPid : 0 },
    launcherAvailable: existsSync(LAUNCHER),
  }
}

function sendJson(res, status, value) {
  const body = JSON.stringify(value)
  res.writeHead(status, {
    'Content-Type': 'application/json; charset=utf-8',
    'Cache-Control': 'no-store',
    'Content-Length': Buffer.byteLength(body),
  })
  res.end(body)
}

async function handle(req, res) {
  const url = new URL(req.url || '/', 'http://agent-hud-control.local')
  let sub = url.pathname
  if (sub.startsWith(API_BASE)) sub = sub.slice(API_BASE.length) || '/'
  const method = (req.method || 'GET').toUpperCase()
  try {
    if (method === 'GET' && (sub === '/status' || sub === '/')) {
      sendJson(res, 200, { ok: true, ...runtime() })
      return
    }
    if (method === 'POST' && sub === '/start') {
      const before = runtime()
      if (!before.launcherAvailable) {
        sendJson(res, 500, { ok: false, error: '找不到启动脚本 start_hud.vbs', ...before })
        return
      }
      if (!before.hud.running) {
        const wscript = path.join(process.env.WINDIR || 'C:\\Windows', 'System32', 'wscript.exe')
        const child = spawn(existsSync(wscript) ? wscript : 'wscript.exe', [LAUNCHER], {
          cwd: ROOT,
          detached: true,
          stdio: 'ignore',
          windowsHide: true,
        })
        child.unref()
      }
      // The Python/Tk window needs a moment to create its pid file. Poll briefly
      // so the card can switch straight to "running" without a second click.
      const deadline = Date.now() + 5000
      let state = runtime()
      while (!state.hud.running && Date.now() < deadline) {
        await sleep(180)
        state = runtime()
      }
      if (state.hud.running) await sleep(180)
      sendJson(res, 200, { ok: true, ...runtime(), started: state.hud.running })
      return
    }
    sendJson(res, 404, { ok: false, error: 'not found' })
  } catch (error) {
    sendJson(res, 500, { ok: false, error: String(error && error.message ? error.message : error) })
  }
}

export function apply(ctx) {
  ctx.effect(() => {
    const remove = ctx.webServer.register({
      name: 'agent-hud-control',
      kind: 'prefix',
      path: API_BASE,
      auth: 'required',
      handler: handle,
    })
    return () => {
      if (typeof remove === 'function') remove()
    }
  })
}

export default { name, inject, apply }
