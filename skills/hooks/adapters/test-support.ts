// Shared by the OMP and OpenCode adapter tests: gate stubs, the gate's own pytest corpus, and
// the real gate's verdict, so each adapter's prefilter is checked against what the gate blocks.
import { spawnSync } from "node:child_process"
import { chmodSync, copyFileSync, mkdirSync, mkdtempSync, readFileSync, writeFileSync } from "node:fs"
import { tmpdir } from "node:os"
import { basename, join } from "node:path"
import { pathToFileURL } from "node:url"

const HOOKS = join(import.meta.dir, "..")
const REPO = join(HOOKS, "..", "..")
export const GATE = join(HOOKS, "merge-gate.py")

export const ALLOW = "import sys\nsys.stdin.read()\n"
export const DENY = "import sys\nsys.stdin.read()\nprint('BLOCKED [merge-gate]: gh pr merge.', file=sys.stderr)\nsys.exit(2)\n"
export const SLOW = "import sys, time\nsys.stdin.read()\ntime.sleep(0.4)\n"
export const HANG = "import time\ntime.sleep(30)\n"

/** Imports an adapter from its checkout layout with a stub hook. The caller removes root. */
export async function loadAdapter(adapter: string, name: string, gate: string, script = "merge-gate.py", directory = "skills/hooks") {
  const root = mkdtempSync(join(tmpdir(), `${script.replace(/\.py$/, "")}-${name}-`))
  const holder = join(root, "skills", "hooks", "adapters", name)
  mkdirSync(holder, { recursive: true })
  const copy = join(holder, basename(adapter))
  copyFileSync(adapter, copy)
  const hookDir = join(root, directory)
  mkdirSync(hookDir, { recursive: true })
  const target = join(hookDir, script)
  writeFileSync(target, gate)
  chmodSync(target, 0o755)
  return { module: (await import(pathToFileURL(copy).href)).default, root }
}

// Every shell command test_merge_gate.py sends, read through pytest's own collection, so a case
// added there is checked here with no edit.
const COLLECT = `
import json, sys, pytest

class Corpus:
    commands = []

    def pytest_collection_finish(self, session):
        for item in session.items:
            params = getattr(getattr(item, "callspec", None), "params", {})
            if isinstance(params.get("cmd"), str):
                self.commands.append(params["cmd"])
            elif {"gh", "blocked", "allowed"} <= params.keys():
                self.commands.extend(f"{params['gh']} {params[key]}" for key in ("blocked", "allowed"))

corpus = Corpus()
code = pytest.main(["--collect-only", "-q", "-p", "no:cacheprovider", "--import-mode=importlib",
                    sys.argv[2]], plugins=[corpus])
json.dump(corpus.commands, open(sys.argv[1], "w"))
sys.exit(code)
`

/** Shell commands from the gate's corpus; `{repo}` placeholders point at `repo`. */
export function corpusCommands(repo: string): string[] {
  const out = join(mkdtempSync(join(tmpdir(), "merge-gate-corpus-")), "corpus.json")
  const run = spawnSync("uv", ["run", "-q", "--", "python", "-B", "-c", COLLECT, out,
    join(HOOKS, "test_merge_gate.py")], { cwd: REPO, encoding: "utf8" })
  if (run.status !== 0) throw new Error(`corpus collection failed: ${run.error ?? run.stdout + run.stderr}`)
  const commands: string[] = JSON.parse(readFileSync(out, "utf8"))
  // Match the Python filter's sanity floor for reading the corpus.
  if (commands.length <= 100) throw new Error(`gate corpus collection returned only ${commands.length} commands`)
  return commands.map((cmd) => cmd.replaceAll("{repo}", repo))
}

/** The gate's MCP tool names (MCP_KNOWN), read from the gate itself. */
export function gatedMcpNames(): string[] {
  const read = "import importlib.util, json, sys\n"
    + "spec = importlib.util.spec_from_file_location('gate', sys.argv[1])\n"
    + "gate = importlib.util.module_from_spec(spec); spec.loader.exec_module(gate)\n"
    + "print(json.dumps(sorted(gate.MCP_KNOWN)))\n"
  return JSON.parse(spawnSync("python3", ["-c", read, GATE], { encoding: "utf8" }).stdout)
}

/** A hook stub that saves its stdin to `record`, then prints a PostToolUse context of "X". */
export function recordingHook(record: string): string {
  return "import json, sys\n"
    + `open(${JSON.stringify(record)}, 'w').write(sys.stdin.read())\n`
    + "print(json.dumps({'hookSpecificOutput': {'hookEventName': 'PostToolUse', 'additionalContext': 'X'}}))\n"
}

/** A primary checkout on main with a linked worktree on feat, the gate's strictest context. */
export function primaryCheckout(root: string): string {
  const repo = join(root, "repo")
  const git = (...args: string[]) => {
    const run = spawnSync("git", ["-c", "user.name=t", "-c", "user.email=t@t", ...args], { encoding: "utf8" })
    if (run.status !== 0) throw new Error(run.stderr)
  }
  git("init", "-q", "--template=", "-b", "main", repo)  // no template: the guard hooks refuse main
  git("-C", repo, "commit", "-q", "--allow-empty", "-m", "base")
  git("-C", repo, "worktree", "add", "-q", "-b", "feat", ".worktrees/feat")
  return repo
}

/** The real gate's exit status for a shell command run from `cwd`. */
export function gateStatus(command: string, cwd: string): number | null {
  const payload = JSON.stringify({ tool_name: "Bash", tool_input: { command }, cwd })
  return spawnSync("python3", [GATE], { input: payload, cwd: "/", encoding: "utf8" }).status
}

/** Runs `check` on every item, a few at a time: each gated call starts a Python process. */
export async function inBatches<T>(items: T[], check: (item: T) => Promise<void>): Promise<void> {
  for (let i = 0; i < items.length; i += 16) await Promise.all(items.slice(i, i + 16).map(check))
}
