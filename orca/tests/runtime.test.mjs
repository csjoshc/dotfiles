import assert from 'node:assert/strict'
import { mkdtemp, readFile, rm, writeFile } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { after, before, test } from 'node:test'
import { createCli } from '../plugin/runtime.mjs'

let root
let entrypoint

before(async () => {
  root = await mkdtemp(join(tmpdir(), 'orca-plugin-runtime-'))
  entrypoint = join(root, 'cli.mjs')
  await writeFile(entrypoint, `
import { appendFileSync } from 'node:fs'
const args = process.argv.slice(2)
const mode = args[0]
if (mode === 'failure') {
  console.log(JSON.stringify({ ok: false, error: { code: 'not_found', message: 'No matching terminal' } }))
  process.exitCode = 1
} else if (mode === 'invalid') {
  console.log('not a CLI response')
} else if (mode === 'private-error') {
  console.log(JSON.stringify({ ok: false, error: { code: 'invalid_request', message: 'synthetic-private-argv' } }))
} else if (mode === 'timeout') {
  appendFileSync(args[1], 'attempt\\n')
  setTimeout(() => {}, 10000)
} else {
  console.log(JSON.stringify({ ok: true, result: {
    args,
    profile: process.env.ORCA_USER_DATA_PATH,
    nodeOptions: process.env.NODE_OPTIONS ?? null,
    environment: process.env.ORCA_ENVIRONMENT ?? null,
    pairing: process.env.ORCA_PAIRING_CODE ?? null,
    alternateProfile: process.env.ORCA_DEV_USER_DATA_PATH ?? null,
    caller: process.env.ORCA_TERMINAL_HANDLE ?? null,
    needsAppRoot: process.env.ORCA_APP_EXECUTABLE_NEEDS_APP_ROOT ?? null
  } }))
}
`)
})

after(async () => {
  await rm(root, { recursive: true, force: true })
})

test('runs the selected executable and profile without interpreting shell text or ambient routing', async () => {
  const cli = createCli({
    executable: process.execPath,
    entrypoint,
    userDataPath: join(root, 'profile with spaces'),
    environment: {
      ...process.env,
      NODE_OPTIONS: '--not-a-node-option',
      ORCA_ENVIRONMENT: 'unrelated-host',
      ORCA_PAIRING_CODE: 'fixture-only',
      ORCA_DEV_USER_DATA_PATH: '/unrelated-profile',
      ORCA_TERMINAL_HANDLE: 'unrelated-terminal'
    }
  })
  assert.deepEqual(await cli(['terminal', 'send', '--text', '$(exit 9); a b']), {
    args: ['terminal', 'send', '--text', '$(exit 9); a b', '--json'],
    profile: join(root, 'profile with spaces'),
    nodeOptions: null,
    environment: null,
    pairing: null,
    alternateProfile: null,
    caller: null,
    needsAppRoot: null
  })
})

test('source executable flags come from explicit runtime identity, not inherited routing', async () => {
  const cli = createCli({
    executable: process.execPath, entrypoint, userDataPath: root, packaged: false,
    environment: { ...process.env, ORCA_APP_EXECUTABLE_NEEDS_APP_ROOT: 'wrong' }
  })
  assert.equal((await cli(['status'])).needsAppRoot, '1')
})

test('rejects native failures and malformed responses rather than treating output as success', async () => {
  const cli = createCli({ executable: process.execPath, entrypoint, userDataPath: root })
  await assert.rejects(cli(['failure']), { code: 'not_found', message: 'No matching terminal' })
  await assert.rejects(cli(['invalid']), /invalid JSON response/)
  await assert.rejects(cli(['private-error']), {
    code: 'invalid_request',
    message: 'Orca CLI refused the operation; inspect the selected target before retrying'
  })
  assert.throws(() => createCli({ executable: 'orca', entrypoint, userDataPath: root }), /absolute/)
})

test('times out an uncertain mutation without retrying it', async () => {
  const marker = join(root, 'attempts')
  const cli = createCli({
    executable: process.execPath,
    entrypoint,
    userDataPath: root,
    timeoutMs: 250
  })
  await assert.rejects(cli(['timeout', marker]), /did not complete/)
  assert.equal(await readFile(marker, 'utf8'), 'attempt\n')
})
