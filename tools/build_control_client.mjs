// Build control-plugin/client.js from its readable template, copying the official
// DeepSeek whale path from the main HUD console template.
import { readFileSync, writeFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import path from 'node:path'

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const logoSvg = readFileSync(path.join(root, 'assets', 'deepseek-whale.svg'), 'utf8')
const match = logoSvg.match(/<path[^>]*\sd="([^"]+)"/)
if (!match) throw new Error('whale path not found in assets/deepseek-whale.svg')
const template = readFileSync(path.join(root, 'control-plugin', 'client.template.js'), 'utf8')
const output = template.replace('__WHALE_PATH__', match[1])
writeFileSync(path.join(root, 'control-plugin', 'client.js'), output, 'utf8')
console.log('wrote control-plugin/client.js')
