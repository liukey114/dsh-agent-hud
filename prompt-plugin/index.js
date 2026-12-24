/**
 * Agent HUD prompt companion (host-only).
 *
 * Adds ONE constant system-prompt section telling the model how to report its
 * own current-step intent to the local Agent HUD. No routes, no session hooks,
 * no client bundle, no network calls. The section text is a constant for the
 * lifetime of the plugin so prompt assembly stays cache-friendly.
 */
import { existsSync } from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

export const name = 'agent-hud-prompt'

const HERE = path.dirname(fileURLToPath(import.meta.url))
const HELPER = path.resolve(HERE, '..', 'hud_intent.py')

function findPython() {
  const candidates = [
    process.env.AGENT_HUD_PYTHON,
    process.env.DSH_PYTHON,
    path.join(os.homedir(), '.dsh', 'dsh-runtimes', 'dsh-primary-runtime', 'dependencies', 'python', 'python.exe'),
  ].filter(Boolean)
  for (const candidate of candidates) {
    try {
      if (existsSync(candidate)) return candidate
    } catch { /* ignore */ }
  }
  return 'python'
}

function buildPrompt() {
  const python = findPython()
  const command = `"${python}" "${HELPER}" "一句你自己的话"`
  return [
    '## Agent HUD：当前步骤自报',
    '本会话连接了桌面悬浮窗 Agent HUD。用户会瞥一眼这里，看你此刻到底在推进什么。',
    '开始需要工具的多步任务时，以及明显切换阶段后，先运行一次下面的本地命令，用你自己的话报告当前意图：',
    command,
    '要求：一句话，尽量用用户使用的语言（默认中文），像跟同事汇报进展一样具体、自然，说清楚现在为了什么在做什么。例如「检查登录失败的原因，正在对比最近的报错日志」「把导出的表格按日期重排，再核对合计」。不要用「正在处理当前任务」「处理本轮任务中」这类空泛句式，也不要只复述工具名或命令本身，除非那正是用户关心的内容。措辞由你按现场判断，不要套固定模板。',
    '纯闲聊、简单问答、或不需要工具的一两句话回复，不必调用。同一阶段写一次即可，不用每次调用工具都写；它只是写入本地一个 JSON 文件，不联网，也不会改变任务结果。',
  ].join('\n')
}

const SECTION_TEXT = buildPrompt()

export function apply(ctx) {
  ctx.inject(['systemPrompt'], (scope) => {
    scope.effect(
      () => scope.systemPrompt.section({
        name: 'agent-hud:step-intent',
        order: 180,
        text: SECTION_TEXT,
        interpolate: false,
      }),
      'agent-hud: constant step-intent reporting instruction',
    )
  })
}

export default apply
