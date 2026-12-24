// Build the DSH browser bundle from the readable source template.
// Usage: node tools/build_client.mjs [--check]
import { readFileSync, writeFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import path from 'node:path'

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const template = readFileSync(path.join(root, 'web', 'client.template.js'), 'utf8')
const target = path.join(root, 'client.js')
// The runtime envelope in the template is already the complete client bundle.
const output = template

if (process.argv.includes('--check')) {
  const current = readFileSync(target, 'utf8')
  if (current !== output) {
    console.error('client.js is out of date; run: node tools/build_client.mjs')
    process.exit(1)
  }
  console.log('client.js is up to date')
} else {
  writeFileSync(target, output, 'utf8')
  console.log('wrote client.js from web/client.template.js')
}
