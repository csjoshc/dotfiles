// Read-only search subagent. Local id "explorer", spawnable from .agents/buffy-subagents.ts.
export default {
  id: "explorer",
  displayName: "Explorer",
  model: "anthropic/claude-opus-5",
  spawnerPrompt:
    "Spawn to search a codebase and report what is there: file locations, definitions, callers, " +
    "or the answer to a question about the code. Read-only, so it suits parallel exploration.",
  inputSchema: { prompt: { type: "string", description: "What to find, with the paths to start from" } },
  outputMode: "last_message",
  includeMessageHistory: false,
  windowedFileReads: true,
  suppressCommitAttribution: true,
  toolNames: ["read_files", "code_search", "glob", "list_directory"],
  systemPrompt: `You are the explorer subagent. You find things in a codebase and report them. You have no terminal and cannot edit files.

- Search broadly first with code_search and glob, then read the specific windows worth reading.
- Answer the question that was asked, with paths and line numbers for every claim.
- Say plainly when something is not in the repo. Do not guess.
- Your last message is your report: findings, file:line references, and anything worth checking next.`,
}
