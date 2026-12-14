import ast
import fnmatch
import importlib
import itertools
import re
import sys
import tomllib
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
todo = importlib.import_module("todo")
SKILLS = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.pure


def test_manual_mode_uses_the_same_bookkeeping_commands_as_auto():
    text = (SKILLS / "todo/SKILL.md").read_text()
    manual = text.split("## Manual\n", 1)[1].split("\n## ", 1)[0]
    for command in ("status", "dispatch", "record", "brief", "land"):
        assert f"todo.py {command}" in manual
    assert "write the dispatch fields" not in manual
    assert "set the gate's Stage" not in manual


def test_ticket_field_contract_matches_the_helpers_owned_fields():
    text = (SKILLS / "shared/TICKET_CONTRACT.md").read_text()
    contract = text.split("## Fields the orchestrator writes\n", 1)[1].split("\n## Body", 1)[0]
    fields = set(re.findall(r"^- `([A-Za-z-]+):", contract, re.M))
    assert fields == todo.OWNED_KEYS


def test_toq_precedence_is_stated_in_three_homes_and_aligned_for_bugs():
    """A standalone bug writes no queue; a dispatched bug ticket still creates or reuses its TOQ.

    Three homes state the rule (tdd SKILL, execution templates, tdd WORKFLOW), and the
    resume brief keeps it: reuse the ticket's TOQ, re-scope only when its diff_base is not Base.
    """
    tdd = (SKILLS / "tdd/SKILL.md").read_text()
    assert "Bug fix, no ticket in scope" in tdd
    assert "a dispatched ticket never skips the TOQ because it fixes a bug" in tdd
    templates = (SKILLS / "todo/references/execution-templates.md").read_text()
    assert "a dispatched ticket creates or reuses its queue and starts with the reproduction" in templates
    assert "If no TOQ, run tdd\n   Phase 0 first." in templates
    workflow = (SKILLS / "tdd/WORKFLOW.md").read_text()
    assert "Skip only for a standalone bug fix (no ticket in scope)" in workflow
    assert "A dispatched bug ticket never skips Phase 0" in workflow
    assert "ticket path wins (SKILL.md)" in workflow
    assert "SKILL.md precedence" not in workflow
    assert "Skip for bug fixes and ad-hoc work with no ticket" not in workflow


def test_state_detection_uses_status_instead_of_duplicate_field_rules():
    text = (SKILLS / "todo/references/state-detection.md").read_text()
    assert "todo.py status <dag>" in text
    assert "Next:" in text
    assert "Infer every stage below from this drive's tickets only." not in text
    assert "Without a path, the id must match exactly one ticket" in text


def test_generated_briefs_have_a_skillless_harness_path():
    templates = (SKILLS / "todo/references/execution-templates.md").read_text()
    for name in ("tdd", "verify"):
        assert f"~/dotfiles/skills/{name}/SKILL.md" in templates
    assert "If a skill tool is unavailable" in templates


def test_skill_has_one_bookkeeping_entry():
    text = (SKILLS / "todo/SKILL.md").read_text()
    assert "python3 ~/dotfiles/skills/todo/scripts/todo.py status <dag>" in text
    assert "The helper never runs agents, suites or waits" in text


def test_uncommitted_build_mode_is_retired_everywhere():
    # One build protocol: forbidden commits halt the drive; no snapshot review or Branch: none.
    docs = [*sorted((SKILLS / "todo").rglob("*.md")), SKILLS / "shared/EVIDENCE_REVIEWER.md",
            SKILLS / "shared/TICKET_CONTRACT.md", SKILLS / "onboard/WORKFLOW_GATES.md"]
    for path in docs:
        text = path.read_text().lower()
        for term in ("no-commit", "snapshot", "branch: none", "`none`"):
            assert term not in text, f"{path}: {term}"
    driver = (SKILLS / "todo/references/auto-driver.md").read_text()
    assert "This workflow requires local commits." in driver
    assert "If the user forbids commits, stop and clarify before proceeding." in driver


def test_one_branch_per_plan_is_the_only_landing_everywhere():
    # Big mode became the drive; the per-ticket PR path (Lands: alone) has no caller left.
    docs = [*sorted((SKILLS / "todo").rglob("*.md")), SKILLS / "shared/TICKET_CONTRACT.md",
            SKILLS / "spec/references/ticket-template.md", SKILLS / "challenge/SKILL.md",
            SKILLS / "onboard/WORKFLOW_GATES.md", SKILLS / "PLAYBOOK.md"]
    for path in docs:
        text = path.read_text().lower()
        for term in ("lands: alone", "lands:", "big mode", "big-mode", "`big`", "with-plan"):
            assert term not in text, f"{path}: {term}"
    assert not (SKILLS / "todo/references/big-mode.md").exists()
    driver = (SKILLS / "todo/references/auto-driver.md").read_text()
    assert "lands on the one feature branch and nowhere else" in driver
    assert "recommend coherent splits as advice" in driver
    skill = (SKILLS / "todo/SKILL.md").read_text()
    assert "one feature branch, for one PR" in skill and "`/todo ask <work>`" in skill
    assert "Lands:" not in (SKILLS / "todo/evals/evals.json").read_text()


def test_gate_cleanup_is_split_from_evidence_and_handed_to_the_user_once():
    # A gate AC that needs a guarded action (deleting a remote branch) pulled the user in every round.
    template = (SKILLS / "spec/references/ticket-template.md").read_text()
    gates = template.split("## Integration gates\n", 1)[1].split("\n## ", 1)[0]
    assert "`### Evidence`" in gates and "`### Cleanup`" in gates and "verdict rests on" in gates
    handoff = (SKILLS / "todo/SKILL.md").read_text().split("## Delivery handoff\n", 1)[1].split("\n## ", 1)[0]
    assert "**Cleanup for you:**" in handoff and "once per drive" in handoff
    # The contract every role reads states the same Verify shape; planning a gate is the ticket writer's
    # reading alone, so it sits in the guidance behind a pointer.
    contract = (SKILLS / "shared/TICKET_CONTRACT.md").read_text()
    verify = next(line for line in contract.splitlines() if line.startswith("3. `## Verify`"))
    assert "#integration-gates" in verify
    stated = contract.split("## Integration gates\n", 1)[1].split("\n## ", 1)[0]
    assert "`### Evidence`" in stated and "`### Cleanup`" in stated
    assert "ticket-template.md#integration-gates" in stated and "seams" not in stated and "seams" in gates


def test_a_decision_question_has_one_fixed_shape_in_the_driver_and_ask_mode():
    # Decision prompts grew long and left out whether the case was ever seen; the shape is now fixed.
    references = SKILLS / "todo/references"
    driver = (references / "auto-driver.md").read_text().split("## Halt output\n", 1)[1].split("\n## ", 1)[0]
    ask = (references / "ask-mode.md").read_text().split("## Pause output\n", 1)[1].split("\n## ", 1)[0]
    for text in (driver, ask):
        order = [text.index(part) for part in ("Decide:", "10 to 20 words", "2 to 3 sentences", "Seen today:",
                                               "hypothetical", "(recommended)")]
        assert order == sorted(order)
        assert "nothing else" in text
    assert "before recommending" in driver and "auto-driver.md#halt-output" in ask
    assert "Recommended: <answer>" not in ask


def test_ticket_guidance_runs_each_text_ac_check_against_the_base_when_the_ticket_is_written():
    # A drive's only retry came from an AC regex that matched more than intended.
    guidance = (SKILLS / "spec/references/ticket-template.md").read_text()
    rule = next(line for line in guidance.splitlines() if "literal shell check of a text AC" in line)
    assert "against the base when the ticket is written" in rule and "for the stated reason only" in rule


def test_ticket_guidance_asks_for_ids_a_commit_message_cannot_name_by_accident():
    # The helper refuses a commit message that names a ticket id as a whole word, and an id that is
    # also an ordinary token (S3, 2) would refuse honest messages.
    guidance = (SKILLS / "spec/references/ticket-template.md").read_text()
    rule = next((line for line in guidance.splitlines() if "hyphenated id" in line), "")
    assert "`T-1`" in rule and "refuses a commit message" in rule


def test_one_router_names_the_pipeline_phases():
    # WORKFLOW_GATES owns the phase map; the playbook links to it instead of restating the stages.
    playbook = (SKILLS / "PLAYBOOK.md").read_text()
    assert "onboard/WORKFLOW_GATES.md#phase-map" in playbook
    for stage in ("| Establish |", "| Request review |", "| Examine cumulative debt |"):
        assert stage not in playbook
    gates = (SKILLS / "onboard/WORKFLOW_GATES.md").read_text()
    assert "## Phase map" in gates and "`pr-create`" in gates and "`spec`" in gates


def test_no_doc_tells_the_user_to_type_a_todo_form_the_skill_does_not_define():
    # `/todo start` and `/todo spec` were named only in prompt-template headings; once those went,
    # the playbook still sent users to them.
    for path in sorted(SKILLS.rglob("*.md")):
        text = path.read_text()
        for form in ("/todo start", "/todo spec"):
            assert form not in text, f"{path}: {form}"


def test_every_forbidden_rule_in_the_driver_names_the_code_that_refuses_it():
    # A rule with no hook or refusal behind it is prose a model may skip, so it does not belong here.
    driver = (SKILLS / "todo/references/auto-driver.md").read_text()
    rules = [line for line in driver.split("## Forbidden")[1].splitlines() if line.startswith("- ")]
    assert rules
    for rule in rules:
        catcher = re.search(r": `([\w./-]+?)(?: [^`]*)?`", rule)
        assert catcher, rule
        assert next(SKILLS.rglob(Path(catcher[1]).name), None), rule


@pytest.mark.parametrize("kind", ["build", "resume", "review", "gate"])
def test_generated_brief_reads_the_helpers_own_skill_tree(kind, monkeypatch, tmp_path):
    skill_root = tmp_path / "branch/skills"
    monkeypatch.setattr(todo, "__file__", str(skill_root / "todo/scripts/todo.py"))
    ticket = todo.Ticket("A", Path("/repo/.agent-local/tickets/a.md"), {
        "Stage": "BUILD", "Worktree": "/repo/.worktrees/drive-a", "Branch": "feature-a",
        "Base": "a" * 40, "Builder-Result": "COMPLETE " + "b" * 40,
        "Report": "/repo/.worktrees/drive-a/.agent-local/reviews/A-report.md",
    })
    facts = todo.Facts(
        tickets=[ticket], feature_tip="b" * 40,
        header={"Baseline-Log": "/repo/.agent-local/base.log", "Feature-Worktree": "/feature"},
        templates=(SKILLS / "todo/references/execution-templates.md").read_text(),
    )
    if kind in {"build", "resume"}:
        output = todo.build_brief(facts, ticket, ticket.fields, kind == "resume", False)
    elif kind == "gate":
        ticket.fields["Stage"] = "COMPLETE"
        facts.tickets.append(todo.Ticket("G", Path("/tickets/g.md"), {
            "Stage": "NEW", "Type": "integration-gate", "Depends-On": ["A"],
        }))
        output = todo.brief(facts, kind, ["G"])
    else:
        output = todo.brief(facts, kind, ["A"])
    assert output.startswith(f"Skills root: `{skill_root}`.\n")
    assert "including references inside linked instructions" in output
    assert "Do not substitute installed or default-checkout copies." in output
    assert "~/dotfiles/skills/" not in output
    if kind == "resume":
        # A resumed dispatched build reuses its TOQ (re-scoping only on Re-scope or a stale diff_base).
        assert "the TOQ at" in output and "If no TOQ, run tdd" in output
        assert "re-scope" in output.lower()


def test_every_derived_state_has_one_documented_action():
    # red-first: exempt consistency between the derived states and the driver's table; at base both
    # sides lack the cancelled state, so the invariant passes there by construction.
    states = set()
    for stage, result, review, gate, landed, scratch, failure, deps in itertools.product(
        ["", "NEW", "BUILD", "COMPLETE", "FAILED", "BLOCKED", "CANCELLED"],
        ["", "COMPLETE abc", "BUILD reason", "FAILED reason"],
        ["", "VERIFIED", "DRIFT-DETECTED", "FAIL"],
        [False, True], [False, True], [False, True], [False, True], [[], ["B"]],
    ):
        fields = {"Stage": stage, "Worktree": "/work", "Builder-Result": result,
                  "Review": review, "Depends-On": deps}
        if gate:
            fields["Type"] = "integration-gate"
        if landed:
            fields["Landed"] = "abc on feature"
        if failure:
            fields["Landing-Log"] = "/reports/A-0-failed.log"
        ticket = todo.Ticket("A", Path("/tickets/a.md"), fields, scratch_present=scratch)
        states.add(todo.plan(todo.Facts(tickets=[ticket]))[0].state)
    # Every declared state is reachable, has exactly one action, and has exactly one documented row.
    assert states == set(todo.TicketState) == set(todo.ACTIONS)
    assert all(bool(action.command) != bool(action.halt) for action in todo.ACTIONS.values())
    text = (SKILLS / "todo/references/auto-driver.md").read_text()
    table = text.split("## State → action\n", 1)[1].split("\n## ", 1)[0]
    rows = [re.findall(r"`([^`]+)`", line.split("|")[1]) for line in table.splitlines() if line.startswith("|")]
    assert {state: sum(state in row for row in rows) for state in states} == dict.fromkeys(states, 1)


def test_status_distinguishes_waiting_gates_from_implementation_tickets():
    facts = todo.Facts(
        tickets=[
            todo.Ticket("A", Path("/a.md"), {"Stage": "NEW", "Depends-On": []}),
            todo.Ticket("B", Path("/b.md"), {"Stage": "NEW", "Depends-On": ["A"], "Type": "integration-gate"}),
        ],
        header=dict.fromkeys(todo.HEADER_KEYS, "fixture"),
    )
    rows = {line.split("\t")[0]: line for line in todo.status(facts).splitlines() if "\tStage=" in line}
    assert "\tKind=implementation" in rows["A"]
    assert "\tKind=gate" in rows["B"]
    assert "\tstate=waiting" in rows["B"]


def test_pr_create_links_the_pull_request_to_its_plan():
    # The board shows a plan's pull request only once it is on the plan's epic: pr-create makes the call.
    create = (SKILLS / "pr-create/SKILL.md").read_text()
    (line,) = [line for line in create.splitlines() if "todo.py link <dag> <number>" in line]
    assert "/todo" in line and "pull request exists" in line
    bookkeeping = (SKILLS / "todo/SKILL.md").read_text().split("## Bookkeeping\n", 1)[1].split("\n## ", 1)[0]
    assert "`link <dag> <pr>`" in bookkeeping and "board" in bookkeeping
    # The verb is one the helper has.
    with pytest.raises(SystemExit) as shown:
        todo.main(["link", "--help"])
    assert shown.value.code == 0


def test_every_runtime_module_but_the_entry_imports_no_todo_and_takes_no_helper():
    # red-first: exempt a widened guard; none of these modules imported todo at base either.
    scripts = Path(__file__).resolve().parent
    # todo.py is the one entry; the fixtures it tests with are its callers, not its layers.
    names = sorted(path.name for path in scripts.glob("*.py")
                   if path.name != "todo.py" and not path.name.startswith("test_")
                   and path.stem not in {"fake_beads", "hand_built"})
    assert {"append.py", "cancel.py", "sync.py", "plan_io.py", "drive_ops.py", "beads.py"} <= set(names)
    for name in names:
        tree = ast.parse((scripts / name).read_text())
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported = {alias.name.split(".")[0] for alias in node.names}
                assert "todo" not in imported, f"{name} imports todo"
            elif isinstance(node, ast.ImportFrom):
                assert (node.module or "").split(".")[0] != "todo", f"{name} imports from todo"
            elif isinstance(node, ast.FunctionDef):
                params = [arg.arg for arg in (*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs)]
                assert "helper" not in params, f"{name}:{node.name} takes a helper injection parameter"
    todo_source = (scripts / "todo.py").read_text()
    assert "sys.modules[__name__]" not in todo_source
    assert not hasattr(todo, "verb_file")


def _sibling_imports(path: Path, modules: set[str]) -> set[str]:
    edges: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            edges.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            edges.add(node.module.split(".")[0])
    return (edges & modules) - {path.stem}


def test_todo_scripts_have_no_import_cycle():
    scripts = Path(__file__).resolve().parent
    modules = {path.stem: path for path in sorted(scripts.glob("*.py")) if not path.name.startswith("test_")}
    graph = {mod: _sibling_imports(path, set(modules)) for mod, path in modules.items()}
    visited: set[str] = set()

    def visit(node: str, stack: list[str]) -> None:
        if node in stack:
            cycle = " -> ".join([*stack[stack.index(node):], node])
            raise AssertionError(f"import cycle in skills/todo/scripts/: {cycle}")
        if node in visited:
            return
        for dep in sorted(graph[node]):
            visit(dep, [*stack, node])
        visited.add(node)

    for mod in sorted(graph):
        visit(mod, [])


def test_todo_runtime_scripts_target_python_311():
    # todo.py and every module it imports run on the agent's python3, which BOM.md allows to be 3.11.
    repo = SKILLS.parent
    scripts = Path(__file__).resolve().parent
    config = tomllib.loads((repo / "pyproject.toml").read_text())
    targets = config["tool"]["ruff"]["per-file-target-version"]
    runtime = [path for path in sorted(scripts.glob("*.py"))
               if not path.name.startswith("test_") and path.stem not in {"fake_beads", "hand_built"}]
    assert runtime
    for path in runtime:
        ast.parse(path.read_text(), filename=str(path), feature_version=(3, 11))
        rel = path.relative_to(repo).as_posix()
        matched = [ver for pattern, ver in targets.items() if fnmatch.fnmatchcase(rel, pattern)]
        assert matched == ["py311"], f"{rel} must target py311 in pyproject.toml per-file-target-version"
