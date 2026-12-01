// What a merge's answer comes to in the dialog's few lines, from the sentences the server said.
import { mergedSummary } from "./ConfirmDialog.jsx";

const pull = { repo: "csjoshc/dotfiles", number: 7, base: "main" };

describe("mergedSummary", () => {
  it("warns of a worktree nothing was removed of, and says no removal", () => {
    // runs.teardown's answer when it stops before it removes anything.
    const said = "Merged pull request #7. Its agent was stopped. Nothing was removed: /w is, or is reached through, a symbolic link. The branch task/x was deleted on origin.";

    expect(mergedSummary(pull, said)).toEqual([
      { line: "Pull request csjoshc/dotfiles #7 merged into main.", warns: false },
      { line: "Nothing was removed: /w is, or is reached through, a symbolic link.", warns: true },
    ]);
  });

  it("warns of a branch nothing was deleted of on origin", () => {
    const said = "Merged pull request #7. Its agent was stopped. The worktree at /w was removed and its branch task/x deleted. Nothing was deleted on origin: the branch task/x is gone.";

    expect(mergedSummary(pull, said)).toEqual([
      { line: "Pull request csjoshc/dotfiles #7 merged into main.", warns: false },
      { line: "Nothing was deleted on origin: the branch task/x is gone.", warns: true },
    ]);
  });
});
