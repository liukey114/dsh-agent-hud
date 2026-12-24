// Projects the child-agent panel from real DSH log layout:
// <workspace>/session-<uuid>/session.v4.jsonl.zstd (parent)
// <workspace>/<childId>/session.v4.jsonl.zstd       (child)
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import zlib from 'node:zlib'
import { spawnSync } from 'node:child_process'
import { fileURLToPath } from 'node:url'

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const helper = path.join(root, 'dsh_snapshot.mjs')
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'hud-subagent-test-'))
const now = Date.now()
const mainDir = path.join(tmp, 'session-11111111-2222-3333-4444-555555555555')
fs.mkdirSync(mainDir, { recursive: true })

function writeLog(dir, events) {
  fs.mkdirSync(dir, { recursive: true })
  const raw = events.map((e) => JSON.stringify(e)).join('\n')
  fs.writeFileSync(path.join(dir, 'session.v4.jsonl.zstd'), zlib.zstdCompressSync(Buffer.from(raw, 'utf8')))
}

const parent = [
  { type: 'turn/start', time: now - 3000, seq: 1, data: {} },
  { type: 'user/message', time: now - 2900, seq: 2, data: { role: 'user', content: [{ type: 'text', text: '帮我看看子任务' }] } },
  { type: 'subagent/catalog', time: now - 2000, seq: 3, data: { childId: 'old-child', name: 'old', label: '上一轮的子任务', childCreatedAt: now - 600000 } },
  { type: 'subagent/catalog', time: now - 1800, seq: 4, data: { childId: 'child-b', name: 'done-worker', label: '检查数据源', childCreatedAt: now - 1800 } },
  { type: 'subagent/catalog', time: now - 1700, seq: 5, data: { childId: 'child-a', name: 'sleep-worker', label: '等待后台跑完', childCreatedAt: now - 1700 } },
  { type: 'subagent/catalog', time: now - 1600, seq: 6, data: { childId: 'child-c', name: 'think-worker', label: '思考下一步', childCreatedAt: now - 1600 } },
  {
    type: 'agent/inbox/spliced', time: now - 500, seq: 7,
    data: { inserted: [{ source: { kind: 'subagent-settled', senderSessionId: 'child-b', stopReason: 'completed' } }] },
  },
]
writeLog(mainDir, parent)
writeLog(path.join(tmp, 'old-child'), [
  { type: 'turn/start', time: now - 600000, seq: 1, data: {} },
  { type: 'turn/end', time: now - 599000, seq: 2, data: { reason: { kind: 'completed' } } },
])
writeLog(path.join(tmp, 'child-b'), [
  { type: 'turn/start', time: now - 1750, seq: 1, data: {} },
  { type: 'step/start', time: now - 1700, seq: 2, data: { step: 1 } },
  { type: 'tool/call', time: now - 1600, seq: 3, data: { name: 'read', arguments: '{}', callId: 'c-b' } },
  { type: 'turn/end', time: now - 1000, seq: 4, data: { reason: { kind: 'completed' } } },
])
writeLog(path.join(tmp, 'child-a'), [
  { type: 'turn/start', time: now - 1650, seq: 1, data: {} },
  { type: 'step/start', time: now - 1600, seq: 2, data: { step: 2 } },
  { type: 'tool/call', time: now - 1500, seq: 3, data: { name: 'pwsh', arguments: JSON.stringify({ command: 'Start-Sleep -Seconds 25', description: '等待 25 秒' }), callId: 'c-a' } },
])
writeLog(path.join(tmp, 'child-c'), [
  { type: 'turn/start', time: now - 1550, seq: 1, data: {} },
  { type: 'step/start', time: now - 1500, seq: 2, data: { step: 1 } },
])

let failed = 0
function assert(cond, message) { if (!cond) throw new Error(message) }
try {
  const mainFile = path.join(mainDir, 'session.v4.jsonl.zstd')
  const res = spawnSync(process.execPath, [helper, mainFile], { encoding: 'utf8' })
  if (res.status !== 0) throw new Error(`helper failed: ${res.stderr}`)
  const snap = JSON.parse(res.stdout)
  assert(Array.isArray(snap.subagents), 'subagents missing')
  assert(snap.subagents.length === 3, `expected 3 current-turn children, got ${snap.subagents.length}: ${JSON.stringify(snap.subagents.map((s) => s.id))}`)
  assert(!snap.subagents.some((s) => s.id === 'old-child'), 'old-turn child leaked')
  const byId = Object.fromEntries(snap.subagents.map((s) => [s.id, s]))
  assert(byId['child-a'].status === 'running', `child-a status ${byId['child-a'].status}`)
  assert(byId['child-a'].summary === '正在等待子任务跑完，保持进度同步', `child-a summary ${byId['child-a'].summary}`)
  assert(byId['child-a'].name === 'sleep-worker' && byId['child-a'].label === '等待后台跑完', 'name/label mismatch')
  assert(byId['child-a'].steps === 2, `steps ${byId['child-a'].steps}`)
  assert(byId['child-b'].status === 'done', `child-b status ${byId['child-b'].status}`)
  assert(byId['child-b'].summary === '已完成：检查数据源', `child-b summary ${byId['child-b'].summary}`)
  assert(byId['child-c'].status === 'thinking' && byId['child-c'].summary === '正在思考下一步', `child-c ${JSON.stringify(byId['child-c'])}`)
  // Child ids can be nested under their own dir, never as siblings of the main folder.
  const sub = fs.readdirSync(mainDir)
  assert(!sub.some((f) => f.startsWith('session-') && f !== path.basename(mainDir)), 'sanity: unexpected nested main folder')
  console.log('ok - subagent catalog projects running/done/thinking with intent summaries')
} catch (error) {
  failed += 1
  console.error(`not ok - ${error.message}`)
} finally {
  fs.rmSync(tmp, { recursive: true, force: true })
}
if (failed) process.exit(1)
console.log('PASS subagents projection')
