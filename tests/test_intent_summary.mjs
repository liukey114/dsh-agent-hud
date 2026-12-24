// Verifies that HUD's top-line summary describes the thing being worked on,
// not the raw tool operation. Synthetic session events are zstd-compressed into
// a temp file and fed through the real snapshot helper.
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import zlib from 'node:zlib'
import { spawnSync } from 'node:child_process'
import { fileURLToPath } from 'node:url'

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const helper = path.join(root, 'dsh_snapshot.mjs')
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'hud-intent-test-'))
const now = Date.now()

function run(events) {
  const file = path.join(tmp, `session-${Math.random().toString(36).slice(2)}.jsonl.zstd`)
  const raw = events.map((e) => JSON.stringify(e)).join('\n')
  fs.writeFileSync(file, zlib.zstdCompressSync(Buffer.from(raw, 'utf8')))
  const res = spawnSync(process.execPath, [helper, file], { encoding: 'utf8' })
  if (res.status !== 0) throw new Error(`snapshot failed (${res.status}): ${res.stderr}`)
  return JSON.parse(res.stdout)
}

const turnStart = { type: 'turn/start', time: now - 5000, seq: 1, data: {} }
const userMsg = {
  type: 'user/message', time: now - 4900, seq: 2,
  data: { role: 'user', content: [{ type: 'text', text: '帮我修一下设置页' }] },
}
const toolCall = (name, args, seq = 3) => ({
  type: 'tool/call', time: now - 4000, seq,
  data: { name, arguments: JSON.stringify(args), callId: `call-${seq}`, step: 1, turn: 1 },
})
const treeEvent = (tasks) => ({
  type: 'plugin:timeline/tree', time: now - 3500, seq: 4,
  data: { tree: { id: 'tree-test', title: '把设置页修好', tasks } },
})

function assert(condition, message) {
  if (!condition) throw new Error(message)
}

const cases = [
  {
    name: 'screenshot command falls back to purpose, not tool name',
    events: [turnStart, userMsg, toolCall('pwsh', { command: 'python qa/capture_desktop.py --full --out x.png' })],
    check: (s) => assert(s.summary === '正在检查界面的实际显示效果', `got: ${s.summary}`),
  },
  {
    name: 'code edit falls back to the feature being changed',
    events: [turnStart, userMsg, toolCall('apply_patch', {
      input: '*** Begin Patch\n*** Update File: agent_hud.py\n+def normalize_hex_color(value):\n+    # 颜色 slider\n*** End Patch',
    })],
    check: (s) => assert(s.summary.includes('颜色') && s.summary.includes('滑杆'), `got: ${s.summary}`),
  },
  {
    name: 'in-progress timeline task overrides raw tool operation',
    events: [
      turnStart, userMsg, treeEvent([
        { id: 'a', title: '重做任务摘要表达', status: 'active' },
        { id: 'b', title: '验证真实任务中的摘要效果', status: 'pending' },
      ]),
      toolCall('read_image', { file_path: 'qa/shot.png' }),
    ],
    check: (s) => {
      assert(s.summary === '正在重做任务摘要表达', `got: ${s.summary}`)
      assert(s.tree && s.tree.tasks.length === 2, 'tree should be projected')
    },
  },
  {
    name: 'first unfinished task is used when none is marked active',
    events: [
      turnStart, userMsg, treeEvent([
        { id: 'a', title: '已经完成的事情', status: 'done' },
        { id: 'b', title: '补齐摘要的兜底规则', status: 'pending' },
      ]),
      toolCall('pwsh', { command: 'python -m unittest discover -s tests' }),
    ],
    check: (s) => assert(s.summary === '正在补齐摘要的兜底规则', `got: ${s.summary}`),
  },
  {
    name: 'finished plan falls back to purpose wording',
    events: [
      turnStart, userMsg, treeEvent([{ id: 'a', title: '已经完成的事情', status: 'done' }]),
      toolCall('ops_grep', { pattern: 'summary' }),
    ],
    check: (s) => {
      assert(s.summary === '正在代码里查找相关实现', `got: ${s.summary}`)
      assert(!s.summary.includes('ops_grep'), 'raw tool name leaked')
    },
  },
  {
    name: 'waiting for model recovery never hides the current task',
    events: [
      turnStart, userMsg, treeEvent([{ id: 'a', title: '修复断线重连提示', status: 'pending' }]),
      { type: 'session-log-deepseek/delivery-accepted', time: now - 1000, seq: 9, data: {} },
    ],
    check: (s) => {
      assert(s.status === 'thinking', `got status: ${s.status}`)
      assert(s.summary.includes('修复断线重连提示'), `got: ${s.summary}`)
    },
  },
]

let failed = 0
try {
  for (const c of cases) {
    try {
      c.check(run(c.events))
      console.log(`ok - ${c.name}`)
    } catch (error) {
      failed += 1
      console.error(`not ok - ${c.name}: ${error.message}`)
    }
  }
} finally {
  fs.rmSync(tmp, { recursive: true, force: true })
}
if (failed) process.exit(1)
console.log(`PASS intent summary (${cases.length} cases)`)
