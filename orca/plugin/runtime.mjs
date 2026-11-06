import { execFile } from 'node:child_process'
import { isAbsolute } from 'node:path'
import { promisify } from 'node:util'

const execute = promisify(execFile)

export function createCli({
  executable,
  entrypoint,
  userDataPath,
  packaged = true,
  environment = process.env,
  timeoutMs = 30000,
  signal
}) {
  if (![executable, entrypoint, userDataPath].every(value => typeof value === 'string' && isAbsolute(value))) {
    throw new Error('Orca CLI requires absolute executable, entrypoint and profile paths')
  }
  const env = Object.fromEntries(Object.entries(environment).filter(([key]) =>
    !key.startsWith('ORCA_') && key !== 'NODE_OPTIONS' && key !== 'NODE_REPL_EXTERNAL_MODULE'
  ))
  env.ELECTRON_RUN_AS_NODE = '1'
  env.ORCA_USER_DATA_PATH = userDataPath
  env.ORCA_APP_EXECUTABLE = executable
  if (!packaged) env.ORCA_APP_EXECUTABLE_NEEDS_APP_ROOT = '1'
  return async argv => {
    if (!Array.isArray(argv) || argv.some(value => typeof value !== 'string' || value.includes('\0'))) {
      throw new Error('Orca CLI arguments must be strings without null bytes')
    }
    let stdout
    let failed = false
    try {
      const result = await execute(executable, [entrypoint, ...argv, '--json'], {
        env,
        signal,
        timeout: timeoutMs,
        maxBuffer: 8 * 1024 * 1024,
        encoding: 'utf8',
        windowsHide: true
      })
      stdout = result.stdout
    } catch (error) {
      if (error.killed || error.name === 'AbortError' || !error.stdout) {
        throw new Error('Orca CLI did not complete; inspect the target before retrying a mutation')
      }
      stdout = error.stdout
      failed = true
    }
    let response
    try {
      response = JSON.parse(stdout)
    } catch {
      throw new Error('Orca CLI returned an invalid JSON response')
    }
    if (response?.ok !== true || failed || !Object.hasOwn(response, 'result')) {
      const code = typeof response?.error?.code === 'string' && /^[a-z_]{1,64}$/.test(response.error.code)
        ? response.error.code : 'cli_failed'
      const message = code === 'not_found' ? 'No matching terminal'
        : 'Orca CLI refused the operation; inspect the selected target before retrying'
      throw Object.assign(new Error(message), { code })
    }
    return response.result
  }
}
