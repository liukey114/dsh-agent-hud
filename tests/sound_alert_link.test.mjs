// Contract test: the DSH sound-alert bundle writes Agent HUD's alert.json.
// Runs the real bundle in an isolated temporary HOME/APPDATA with popup disabled.
import { mkdtempSync, mkdirSync, readFileSync, writeFileSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { pathToFileURL } from 'node:url'

const root = mkdtempSync(join(tmpdir(), 'hud-sound-alert-test-'))
const appdata = join(root, 'appdata')
mkdirSync(appdata, { recursive: true })
process.env.USERPROFILE = root
process.env.DSH_HOME = root
process.env.APPDATA = appdata
writeFileSync(join(root, 'sound-alert.json'), JSON.stringify({ popup: false, throttleMs: 5 }), 'utf8')

// Use the repository's bundled integration copy so the test is portable.
const pluginPath = new URL('../integrations/sound-alert.index.js', import.meta.url)
const { apply } = await import(pluginPath.href + '?t=' + Date.now())
const handlers = {}
apply({ on(name, fn) { handlers[name] = fn } }, {})
const alertPath = join(appdata, 'AgentHUD', 'alert.json')
const wait = (ms) => new Promise((r) => setTimeout(r, ms))
const readAlert = () => JSON.parse(readFileSync(alertPath, 'utf8'))

try {
  handlers['agent/status']({ status: 'idle', agent: { header: { title: '测试任务' } } })
  await wait(120)
  let a = readAlert()
  if (a.kind !== 'done' || !a.id || a.title !== '测试任务') throw new Error('done alert not written: ' + JSON.stringify(a))
  const doneId = a.id

  handlers['agent/status']({ status: 'running', agent: {} })
  await wait(80)
  a = readAlert()
  if (a.kind !== 'clear') throw new Error('running did not clear alert: ' + JSON.stringify(a))

  await wait(20)
  await handlers['tools/pre-execute']({ name: 'ask_user_question' }, async () => {})
  await wait(120)
  a = readAlert()
  if (a.kind !== 'ask' || !a.id || a.id === doneId) throw new Error('ask alert not written: ' + JSON.stringify(a))

  // A subagent idle must not clobber the pending ask reminder.
  const before = readAlert().id
  await wait(20)
  handlers['agent/status']({ status: 'idle', agent: { header: { title: '子任务' }, session: { header: { parentSession: 'x' } } } })
  await wait(80)
  if (readAlert().id !== before) throw new Error('subagent idle overwrote the ask alert')
  console.log('PASS sound-alert <-> AgentHUD alert.json contract')
} finally {
  await wait(200)
  try { rmSync(root, { recursive: true, force: true }) } catch {}
}
