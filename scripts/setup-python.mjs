import { execFileSync, spawnSync } from 'node:child_process'
import { existsSync } from 'node:fs'

const windows = process.platform === 'win32'
const python = windows ? '.venv/Scripts/python.exe' : '.venv/bin/python'
const check = 'import sys; sys.exit(sys.version_info < (3, 11))'

function supported([command, ...args]) {
  return spawnSync(command, [...args, '-c', check], { stdio: 'ignore' }).status === 0
}

if (!existsSync(python)) {
  const candidates = windows ? [['py', '-3'], ['python']] : [['python3'], ['python']]
  const interpreter = candidates.find(supported)
  if (!interpreter) {
    console.error('Install Python 3.11+ with venv support, then rerun npm install.')
    process.exit(1)
  }
  const [command, ...args] = interpreter
  execFileSync(command, [...args, '-m', 'venv', '.venv'], { stdio: 'inherit' })
} else if (!supported([python])) {
  console.error('Recreate .venv with Python 3.11+ and rerun npm install.')
  process.exit(1)
}

execFileSync(python, ['-m', 'pip', '--require-virtualenv', 'install', '-r', 'requirements.txt'], {
  stdio: 'inherit',
})
