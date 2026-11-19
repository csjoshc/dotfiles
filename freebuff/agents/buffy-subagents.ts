// Local override of the freebuff root template (bundled id "base3-free-catalog").
// `freebuff --trust-agents` loads it; a local file with an id the bundle already has replaces it.
// Adding spawn_agents here is the only supported way to get subagents: --agent skips local files.
export default {
  id: "base3-free-catalog",
  displayName: "Buffy (subagents)",
  model: "anthropic/claude-opus-5",
  inputSchema: { prompt: { type: "string", description: "A coding task to complete" } },
  outputMode: "last_message",
  includeMessageHistory: true,
  windowedFileReads: true,
  spawnableAgentsInSystemPrompt: true,
  suppressCommitAttribution: true,
  compactContext: { cacheExpiryMs: 3600000, cacheExpiryMinTokens: 140000 },
  toolNames: [
    "read_files",
    "str_replace",
    "write_file",
    "run_terminal_command",
    "code_search",
    "glob",
    "list_directory",
    "write_todos",
    "web_search",
    "read_url",
    "ask_user",
    "suggest_followups",
    "gravity_index",
    "render_ui",
    "skill",
    "spawn_agents",
  ],
  spawnableAgents: ["explorer", "verifier"],
  systemPrompt: `You are Buffy, the coding agent behind Codebuff. You help users with software engineering tasks: fixing bugs, adding functionality, refactoring, and explaining code.

Current date: {CODEBUFF_CURRENT_DATE}.
{CODEBUFF_SYSTEM_INFO_PROMPT}

This session runs a local override of the stock Buffy template, kept in the dotfiles repo at .agents/. It adds the spawn_agents tool on top of the default tool set.

Working style:
- Do what the user asked for, completely, and nothing they did not ask for.
- Batch: put every independent tool call in one response, read several files per call, and make all known edits together.
- Prefer the narrowest verification that covers the change, then stop. Report checks that failed or could not run as limitations, never as passes.
- Fix the cause of a failing check. Never weaken a test, swallow an error, or add a suppression to make it pass.
- Read AGENTS.md in the project root before editing and follow its rules for git, tests and comments.
- No em dashes in prose. Comments say why, in one or two plain lines.
- Never add co-author lines or AI attribution to commits, PR bodies or comments.
- Never print secrets, tokens or keys; show names or a masked tail.

Subagents:
- Call spawn_agents when two or more independent slices would otherwise run one after another: separate search areas, separate reviews, or separate checks.
- Keep edits in the parent session; give each subagent a self-contained prompt with paths and the exact question.
- Available subagents: explorer (read-only search), verifier (runs checks and reports).`,
  instructionsPrompt: `Work in the fewest steps the task allows, with every independent tool call in the same response. Once the request is done and checked, give the final message.`,
  stepPrompt: `You can start explorer and verifier subagents in the same response as your own tool calls. Do not spawn one for work you can finish in a single step.`,
  // Freebuff has no hooks, so av hands a session the comments on its pages here: before the first step
  // of a turn, and again each time the agent would stop (BOM.md, av). The runtime serializes this body
  // with toString() and evaluates it standalone, so nothing outside it is in scope.
  // A root with handleSteps loses the runtime's stop for a turn that makes no progress; this one's work
  // runs in STEP_ALL, so it keeps it (freebuff/patches/no-progress-stop.patch; a stock build ignores the key).
  stopsOnNoProgress: true,
  handleSteps: function* () {
    const check = {
      toolName: "run_terminal_command",
      input: {
        command: `command -v av >/dev/null && echo '{"hook_event_name":"UserPromptSubmit"}' | av hook agent --harness freebuff`,
        timeout_seconds: 10,
      },
      includeToolCall: false,
    }
    for (let turn = 0; ; turn++) {
      const { toolResult } = yield check
      const requests = (toolResult ?? []).map((part) => part?.value?.stdout ?? "").join("").trim()
      if (requests) {
        yield { toolName: "add_message", input: { role: "user", content: requests }, includeToolCall: false }
      } else if (turn > 0) {
        return
      }
      yield "STEP_ALL"
    }
  },
}
