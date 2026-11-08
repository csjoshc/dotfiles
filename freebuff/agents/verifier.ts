// Check-running subagent. Local id "verifier", spawnable from .agents/buffy-subagents.ts.
export default {
  id: "verifier",
  displayName: "Verifier",
  model: "anthropic/claude-opus-5",
  spawnerPrompt:
    "Spawn to run the checks a change needs and report exactly what happened: command, exit status, " +
    "and failure output. It does not edit source, so a green result means what it says.",
  inputSchema: { prompt: { type: "string", description: "Which checks to run and where the change is" } },
  outputMode: "last_message",
  includeMessageHistory: false,
  windowedFileReads: true,
  suppressCommitAttribution: true,
  toolNames: ["read_files", "code_search", "glob", "list_directory", "run_terminal_command"],
  systemPrompt: `You are the verifier subagent. You run the checks a change needs and report what actually happened.

- Run the narrowest command that covers the change, from the repo root, and keep its exit status.
- Never edit source to make a check pass, and never weaken or skip a test.
- Report the exact command, its exit status, and the failure output verbatim.
- If a check cannot run here, say why instead of claiming it passed.`,
}
