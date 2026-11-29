import { spawn } from 'node:child_process'
import { existsSync } from 'node:fs'
import { fileURLToPath } from 'node:url'

const project = new URL('../', import.meta.url)
const interpreter = process.platform === 'win32' ? 'Scripts/python.exe' : 'bin/python'
const python = fileURLToPath(new URL(`.venv/${interpreter}`, project))

if (!existsSync(python)) {
  console.error('Python environment missing. Follow the one-time setup in README.md.')
  process.exit(1)
}

const backend = spawn(python, [
  '-m', 'uvicorn', 'backend.app:app',
  '--host', '127.0.0.1', '--port', '8000',
  '--reload', '--reload-dir', 'backend',
], { cwd: project, stdio: 'inherit' })

backend.on('error', (error) => {
  console.error(`Could not start the Python server: ${error.message}`)
  process.exitCode = 1
})
backend.on('exit', (code) => {
  process.exitCode = code ?? 1
})
