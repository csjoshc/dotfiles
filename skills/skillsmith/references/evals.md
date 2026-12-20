# Skill Evals

Small, per-skill test sets that show whether a skill earns its place. Build them from real failures or from outputs the skill promises, not from imagined cases.

## Contents

- Layout
- evals.json format
- Case design rules
- Running
- Gotchas

## Layout

```
<skill>/evals/
  evals.json        # the cases
  files/            # small fictional fixtures the cases reference
  runs/             # outputs from run_evals.py (gitignored)
```

## evals.json format

```json
{
  "skill": "stop-slop",
  "cases": [
    {
      "id": "detect-quotes-no-rewrite",
      "type": "behavior",
      "prompt": "Run stop-slop in detect mode on sample.md.",
      "files": ["files/sample.md"],
      "expected_behavior": [
        "Quotes at least two offending lines verbatim",
        "Names the pattern for each quoted line",
        "Does not provide a rewritten version of the text"
      ],
      "check": { "cmd": "! grep -q '—' output.txt", "expect_exit": 0 }
    },
    {
      "id": "trigger-yes-edit-draft",
      "type": "trigger",
      "prompt": "Tighten this blog draft so it sounds less like AI: ...",
      "should_trigger": true
    }
  ]
}
```

Fields:

- `id`: kebab-case, unique within the skill.
- `type`: `behavior` (judge the output) or `trigger` (did the skill load?).
- `prompt`: what the user types. Realistic, not a restatement of the skill's own text.
- `files`: fixtures copied into the run directory, paths relative to the `evals/` folder.
- `native_only` (optional): explain which native tools or approvals the case needs and where to run it.
  The generic runner records UNTESTED once with a null pass and exits 2 if no runnable cases remain.
- `graders` (optional): files staged after the subject exits, alongside output.txt and trace.jsonl.
- `setup` (optional): shell command run in the run directory after the fixtures are committed, such as `git worktree add`.
- `cwd` (optional): subdirectory of the run directory the model starts in; `check` still runs in the run directory.
- `expected_behavior`: 2 to 4 observable, checkable statements. No vague quality words.
- `check` (optional): shell command run in the run directory after the model finishes. The model's final text is saved as `output.txt`. Exit code equal to `expect_exit` passes. Use it whenever a rule can be checked mechanically.
- `should_trigger`: trigger cases only.

## Case design rules

- At least 3 behavior cases and 2 trigger cases (one should-trigger, one should-not).
- Cover the skill's riskiest promises first: required output structure, hard "never" rules, scope boundaries.
- The should-not trigger prompt must be a near miss from a neighbouring skill, not an unrelated request.
- Fixtures are small (under 60 lines) and fictional. No real project, company, or personal data.
- Retain no-change controls to catch overreach. A baseline pass alone cannot establish a skill improvement.

## Running

```
python3 ~/dotfiles/skills/skillsmith/scripts/run_evals.py <skill> [--model <model>] [--case <id>] [--no-baseline]
```

The default compares each behavior with the skill installed and absent.
Trigger cases check the Skill tool call directly.
For a trusted skill change, compare the same fixtures and judge against the previous version from a local Git ref:

```sh
python3 skills/skillsmith/scripts/run_evals.py cleanup --base-ref origin/main --case layer-violation-has-proof --trials 3
```

The candidate comes from the checkout containing the script.
The baseline supplies the older skill and supporting rules, including for trigger cases.
Use a fixed judge model when comparing subject models.
Only run trusted fixtures and refs because setup and check commands execute locally.

Each run writes results.jsonl and per-trial traces, answers and criterion grades under evals/runs/.
Compare failures by case and variant, including false triggers and missed triggers.
Subject cost and usage exclude grading and may be absent from provider events.
The exit code reports candidate failures. Baseline results and live model grades are advisory for delivery.
Behavior rows separate check_passed (null without a command) from judge_passed.
A judge reading the final answer cannot verify dispatch, parallel execution or disk changes.
Use trace results and artifacts for those claims. A launch receipt alone cannot prove completion.
Missing runs are unassessed.

The push gate uses test-impact to enforce offline checks in skillsmith/test_run_evals.py.
Exercise a shipped grader with a good result and an incorrect one that would otherwise look plausible.
For a planning case inspect files and tool results when the answer alone cannot prove the work happened.
