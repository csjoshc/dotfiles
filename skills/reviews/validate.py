#!/usr/bin/env python3
"""Reviews pre-post validator.

Mechanically checks a review transcript (from `pr-review` or `cleanup`)
against the fenced-block contracts in SCHEMAS.md. Exits non-zero if any
check fails. Run this before posting to GitHub or finalizing a cleanup
report.

Usage:
    python3 validate.py --transcript <path>
    python3 validate.py --transcript <path> --skill cleanup
    python3 validate.py --transcript <path> --skill pr-review
    python3 validate.py --transcript <path> --skill pr-review --local
    python3 validate.py --transcript <round-2 path> --skill pr-review --prior <round-1 path>
    python3 validate.py --transcript <evidence-reviewer message> --skill evidence-review

Stdlib-only. REVIEW-FINDINGS, REVIEW-LEDGER and REVIEW-FIXED bodies are JSON.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

# ── Check registry ───────────────────────────────────────────────────────────

_CHECKS: list[Callable[["Transcript"], list[str]]] = []


def check(fn: Callable[["Transcript"], list[str]]) -> Callable[["Transcript"], list[str]]:
    _CHECKS.append(fn)
    return fn


# ── Constants ────────────────────────────────────────────────────────────────

_ALLOWED_SEVERITIES = {"LOW", "MEDIUM", "HIGH", "CRITICAL"}
_ALLOWED_STATUSES = {"VALIDATED", "DISMISSED", "DEFERRED"}
_ALLOWED_SOURCES = {"tool-flagged", "lens-derived", "rubric-derived", "user-confirmed"}
_ALLOWED_PHASE_0_STATUSES = {"OPEN", "RESOLVED", "OVERRIDDEN"}
_ALLOWED_CONFIDENCES = {"LOW", "MEDIUM", "HIGH"}

_ALLOWED_DISPOSITIONS = {"FIX", "ESCALATE", "DEFER"}
_MAX_ROUNDS = 3
_SHA_RE = re.compile(r"[0-9a-f]{7,40}")
_INSTANCE_RE = re.compile(r"\S+:\d+(?:-\d+)?")

_REQUIRED_LEDGER_KEYS = {
    "phase", "findings_total", "validated", "dismissed",
    "deferred", "critical", "confidence", "plan_present",
}


# ── Data model ───────────────────────────────────────────────────────────────

@dataclass
class Finding:
    fields: dict[str, Any] = field(default_factory=dict)


@dataclass
class Transcript:
    text: str
    skill: str  # "pr-review" | "cleanup"
    phase_0_rows: list[dict[str, str]] = field(default_factory=list)
    findings: list[Finding] = field(default_factory=list)
    ledger: dict[str, Any] | None = None
    gate_lines: list[str] = field(default_factory=list)
    fixed_blocks: list[Any] = field(default_factory=list)  # parsed REVIEW-FIXED blocks, unvalidated
    local: bool = False  # pr-review with nothing posted: a local diff or a read-only remote review
    fragment: bool = False  # True when validating an arch-violations catalog
                            # file or other document containing REVIEW-FINDINGS
                            # few-shots but no full transcript envelope.
    repo: Path | None = None  # repo root for on-disk proof verification
    prior: dict[str, Any] | None = None  # previous round's ledger ({} when it had none)
    parse_errors: list[str] = field(default_factory=list)


# ── Parsing ──────────────────────────────────────────────────────────────────

_PHASE_0_RE = re.compile(r"```REVIEW-PHASE-0\s*\n(.*?)\n```", flags=re.DOTALL)
_FINDINGS_RE = re.compile(r"```REVIEW-FINDINGS\s*\n(.*?)\n```", flags=re.DOTALL)
_LEDGER_RE = re.compile(r"```REVIEW-LEDGER\s*\n(.*?)\n```", flags=re.DOTALL)
_FIXED_RE = re.compile(r"```REVIEW-FIXED\s*\n(.*?)\n```", flags=re.DOTALL)
_GATE_RE = re.compile(
    r"^REVIEW-GATE:.+Proceeding:\s*(yes|no)\.?\s*$",
    flags=re.MULTILINE | re.IGNORECASE,
)


def parse_phase_0_table(block: str) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    lines = [l.strip() for l in block.splitlines() if l.strip().startswith("|")]
    if len(lines) < 2:
        return rows
    header = [c.strip() for c in lines[0].strip("|").split("|")]
    for raw in lines[1:]:
        if set(raw.replace("|", "").strip()) <= set("-: "):
            continue
        cells = [c.strip() for c in raw.strip("|").split("|")]
        if len(cells) != len(header):
            # Dropped in silence, a HIGH row with a cell too many or too few would block no gate.
            raise ValueError(f"row has {len(cells)} cells, the header {len(header)}: {raw}")
        rows.append(dict(zip(header, cells, strict=True)))
    return rows


def parse_findings_block(block: str) -> list[Finding]:
    parsed = json.loads(block)
    if not isinstance(parsed, list) or not all(isinstance(item, dict) for item in parsed):
        raise ValueError("expected a JSON array of objects")
    return [Finding(fields=item) for item in parsed]


def parse_transcript(
    text: str, skill: str, fragment: bool = False, local: bool = False,
    repo: Path | None = None,
) -> Transcript:
    t = Transcript(text=text, skill=skill, fragment=fragment, local=local, repo=repo)

    for i, m in enumerate(_PHASE_0_RE.finditer(text), 1):
        try:
            t.phase_0_rows.extend(parse_phase_0_table(m.group(1)))
        except ValueError as exc:
            t.parse_errors.append(f"REVIEW-PHASE-0 block {i}: {exc}")

    for i, m in enumerate(_FINDINGS_RE.finditer(text), 1):
        try:
            t.findings.extend(parse_findings_block(m.group(1)))
        except ValueError as exc:
            t.parse_errors.append(f"REVIEW-FINDINGS block {i}: {exc}")

    ledger_m = _LEDGER_RE.search(text)
    if ledger_m:
        try:
            parsed = json.loads(ledger_m.group(1))
            if not isinstance(parsed, dict) or not isinstance(parsed.get("ledger"), dict):
                raise ValueError('expected a JSON object containing a "ledger" object')
            t.ledger = parsed["ledger"]
        except ValueError as exc:
            t.parse_errors.append(f"REVIEW-LEDGER: {exc}")

    for m in _GATE_RE.finditer(text):
        t.gate_lines.append(m.group(0))

    for i, m in enumerate(_FIXED_RE.finditer(text), 1):
        try:
            t.fixed_blocks.append(json.loads(m.group(1)))
        except json.JSONDecodeError as exc:
            t.parse_errors.append(f"REVIEW-FIXED block {i}: {exc}")

    return t


# ── Checks ───────────────────────────────────────────────────────────────────

@check
def machine_blocks_parse(t: Transcript) -> list[str]:
    return t.parse_errors


@check
def required_blocks_present(t: Transcript) -> list[str]:
    if t.fragment:
        # Catalog / few-shot files contain REVIEW-FINDINGS but not ledger
        # or phase-0 blocks by design.
        if not _FINDINGS_RE.search(t.text):
            return ["fragment missing REVIEW-FINDINGS block"]
        return []
    errors = []
    if t.skill == "cleanup" and not _PHASE_0_RE.search(t.text):
        errors.append("cleanup transcript missing REVIEW-PHASE-0 block")
    if not _FINDINGS_RE.search(t.text):
        errors.append("transcript missing REVIEW-FINDINGS block")
    if not _LEDGER_RE.search(t.text):
        errors.append("transcript missing REVIEW-LEDGER block")
    return errors


@check
def gate_lines_present(t: Transcript) -> list[str]:
    if t.fragment:
        return []
    errors = []
    if not t.gate_lines:
        errors.append("no REVIEW-GATE audit lines found")
        return errors

    required_gates = {"phase-1", "report"}
    if t.skill == "cleanup":
        required_gates.add("phase-0")
    if t.skill == "pr-review" and not t.local:
        required_gates.add("post")

    gate_text = "\n".join(t.gate_lines).lower()
    for needle in required_gates:
        if needle not in gate_text:
            errors.append(f"missing REVIEW-GATE referencing '{needle}'")
    return errors


@check
def phase_0_resolved_before_proceeding(t: Transcript) -> list[str]:
    if t.skill != "cleanup":
        return []
    errors: list[str] = []
    # LOW/MEDIUM rows are reported as data; only HIGH/CRITICAL must be closed first.
    open_rows = [
        r for r in t.phase_0_rows
        if (r.get("status") or "").upper() == "OPEN"
        and (r.get("severity") or "").upper() in {"HIGH", "CRITICAL"}
    ]
    if not open_rows:
        return errors
    for gate in t.gate_lines:
        lower = gate.lower()
        if "phase-0" in lower and "proceeding: yes" in lower:
            errors.append(
                f"Phase 0 → Phase 1 gate marked 'Proceeding: yes' with "
                f"{len(open_rows)} OPEN HIGH/CRITICAL row(s) in REVIEW-PHASE-0"
            )
            break
    return errors


@check
def phase_0_row_shape(t: Transcript) -> list[str]:
    if t.skill != "cleanup" or not t.phase_0_rows:
        return []
    errors = []
    required = {"tool", "rule", "file", "line", "severity", "status"}
    for i, row in enumerate(t.phase_0_rows, 1):
        missing = required - {k.lower() for k in row.keys()}
        if missing:
            errors.append(
                f"REVIEW-PHASE-0 row {i}: missing columns {sorted(missing)}"
            )
            continue
        sev = (row.get("severity") or "").upper()
        if sev not in _ALLOWED_SEVERITIES:
            errors.append(
                f"REVIEW-PHASE-0 row {i}: severity '{sev}' "
                f"not in {sorted(_ALLOWED_SEVERITIES)}"
            )
        st = (row.get("status") or "").upper()
        if st not in _ALLOWED_PHASE_0_STATUSES:
            errors.append(
                f"REVIEW-PHASE-0 row {i}: status '{st}' "
                f"not in {sorted(_ALLOWED_PHASE_0_STATUSES)}"
            )
    return errors


@check
def findings_shape(t: Transcript) -> list[str]:
    errors = []
    required = {
        "id", "category", "file", "line", "severity",
        "source", "status", "evidence", "suggested_fix",
    }
    for f in t.findings:
        fid = f.fields.get("id", "<?>")
        missing = required - set(f.fields.keys())
        if missing:
            errors.append(f"finding {fid}: missing fields {sorted(missing)}")
            continue
        sev = str(f.fields.get("severity", "")).upper()
        if sev not in _ALLOWED_SEVERITIES:
            errors.append(
                f"finding {fid}: severity '{sev}' not in {sorted(_ALLOWED_SEVERITIES)}"
            )
        st = str(f.fields.get("status", "")).upper()
        if st not in _ALLOWED_STATUSES:
            errors.append(
                f"finding {fid}: status '{st}' not in {sorted(_ALLOWED_STATUSES)}"
            )
        src = str(f.fields.get("source", ""))
        if src not in _ALLOWED_SOURCES:
            errors.append(
                f"finding {fid}: source '{src}' not in {sorted(_ALLOWED_SOURCES)}"
            )
        inst = f.fields.get("instances")
        if inst is not None and not (
            isinstance(inst, list) and inst
            and all(isinstance(i, str) and _INSTANCE_RE.fullmatch(i) for i in inst)
        ):
            errors.append(
                f"finding {fid}: instances must be a non-empty array of "
                f"\"path:line\" or \"path:start-end\" strings"
            )
        disp = f.fields.get("disposition")
        if disp is not None and disp not in _ALLOWED_DISPOSITIONS:
            errors.append(f"finding {fid}: disposition '{disp}' not in {sorted(_ALLOWED_DISPOSITIONS)}")
    return errors


@check
def validated_findings_set_blocking(t: Transcript) -> list[str]:
    """Only blocking findings start another pr-review round, so an omitted field would
    silently let a real defect skip re-review."""
    if t.skill != "pr-review" or t.fragment:
        return []
    return [
        f"finding {f.fields.get('id', '<?>')}: VALIDATED pr-review finding needs `blocking: yes|no`"
        for f in t.findings
        if str(f.fields.get("status", "")).upper() == "VALIDATED"
        and f.fields.get("blocking") not in {"yes", "no"}
    ]


def _needs_proof(f: Finding) -> bool:
    """A VALIDATED finding that is CRITICAL, or Layer at HIGH or CRITICAL."""
    sev = str(f.fields.get("severity", "")).upper()
    return str(f.fields.get("status", "")).upper() == "VALIDATED" and (
        sev == "CRITICAL" or (f.fields.get("category") == "Layer" and sev == "HIGH"))


@check
def structural_findings_have_proof(t: Transcript) -> list[str]:
    """Proof is required for any finding where the architectural claim
    benefits from reproducible evidence:

    - severity == CRITICAL (any category) — original rule
    - category == Architectural Drift (any severity) — enforced elsewhere too
    - category == Layer with severity in {HIGH, CRITICAL} — added because
      ARCH-DEP-UP / ARCH-DEP-CYCLE / ARCH-DEP-LEAK / ARCH-DEP-IO-IN-PURE /
      ARCH-BND-EAGER-INIT findings are exactly the kind that benefit from
      a `madge --circular` / `importlinter` / grep excerpt in `proof:`.

    See SCHEMAS.md "Proof requirement (structural findings)"."""
    errors = []
    for f in t.findings:
        if not _needs_proof(f):
            continue
        proof = f.fields.get("proof")
        if not proof or not str(proof).strip():
            fid = f.fields.get("id", "<?>")
            sev = str(f.fields.get("severity", "")).upper()
            if sev == "CRITICAL":
                reason = "CRITICAL+VALIDATED (severity rule)"
            else:
                reason = f"Layer+{sev}+VALIDATED (Layer-HIGH rule)"
            errors.append(
                f"finding {fid}: {reason} without `proof:` field "
                f"(required by SCHEMAS.md 'Proof requirement (structural findings)')"
            )
    return errors


@check
def proof_targets_exist(t: Transcript) -> list[str]:
    """On-disk existence check for structural findings' proof targets.

    SCHEMAS.md requires `proof:` for CRITICAL findings and Layer HIGH+;
    presence alone proved nothing: a fabricated path passes a presence-only
    gate. When `--repo` is given, every path-shaped token in the proof must
    exist under the repo root, and a `path::NAME` token must name something
    present inside that file. Proofs that cite no on-disk artifact (CI URLs,
    log excerpts) cannot be verified offline; they earn a stderr note, never
    an error, so a legitimate CI-link proof still passes.
    """
    if t.fragment or t.repo is None:
        return []
    errors: list[str] = []
    notes: list[str] = []
    _PATH_TOKEN = re.compile(
        r"(?<![\w./\\-])"                       # not the tail of a longer token
        r"[A-Za-z0-9_][A-Za-z0-9_./\\@-]*\.[A-Za-z]{1,6}"  # name.ext with / or \ separators
        r"(?:::?\d+|::[\w-]+)?"          # optional :NNN line or ::name tail
    )
    _EXTS = {"py", "sh", "lua", "ts", "tsx", "js", "mjs", "md", "toml"}
    _TOKEN_TAIL = ".,;:'\"()[]{}`"
    for f in t.findings:
        if not _needs_proof(f):
            continue
        fid = f.fields.get("id", "<?>")
        proof = str(f.fields.get("proof", ""))
        if not proof.strip():
            continue  # presence-only rule already flags the empty case
        checked = 0
        for token in _PATH_TOKEN.findall(proof):
            token = token.strip(_TOKEN_TAIL).strip()
            path_part = token.split("::", 1)[0].split(":", 1)[0]
            if not path_part or not path_part.lower().endswith(tuple(_EXTS)):
                continue
            cand = Path(path_part.replace("\\", "/"))
            target = cand if cand.is_absolute() else t.repo / cand
            if not target.exists():
                errors.append(
                    f"finding {fid}: proof cites '{path_part}' "
                    f"but it does not exist under {t.repo}"
                )
                continue
            checked += 1
            after_sep = token.split("::", 1)[1] if "::" in token else None
            if after_sep:
                # Encoding is explicit: Windows default encoding is cp1252.
                content = target.read_text(encoding="utf-8", errors="replace")
                if after_sep not in content:
                    errors.append(
                        f"finding {fid}: proof cites '{token}' "
                        f"but '{after_sep}' does not appear in {path_part}"
                    )
        if checked == 0 and not errors:
            notes.append(
                f"finding {fid}: proof cites no on-disk artifact; "
                f"URLs and log excerpts are not verified offline"
            )
    if notes:
        for n in notes:
            print(f"  [note] {n}")
    return errors


@check
def architectural_drift_has_plan_reference(t: Transcript) -> list[str]:
    """Every VALIDATED `Architectural Drift` finding must either cite the
    linked plan in `proof:` or explicitly say `no-plan-available`. This
    enforces the feedback loop to /challenge: drift findings must trace
    back to a plan that was (or wasn't) available."""
    errors = []
    for f in t.findings:
        cat = str(f.fields.get("category", ""))
        st = str(f.fields.get("status", "")).upper()
        if cat != "Architectural Drift" or st != "VALIDATED":
            continue
        fid = f.fields.get("id", "<?>")
        proof = str(f.fields.get("proof", "")).strip().lower()
        decidable = str(f.fields.get("decidable_at", "")).strip().lower()
        if decidable not in {"design", "diff", "both"}:
            errors.append(
                f"finding {fid}: Architectural Drift requires "
                f"`decidable_at: design|diff|both` (SCHEMAS.md)"
            )
        if not proof:
            errors.append(
                f"finding {fid}: Architectural Drift requires `proof:` "
                f"(plan path/excerpt or 'no-plan-available')"
            )
        elif (
            "no-plan-available" not in proof
            and "plan" not in proof
            and "prd" not in proof
            and "architecture-decisions" not in proof
            and "challenge" not in proof
        ):
            errors.append(
                f"finding {fid}: Architectural Drift `proof:` must reference "
                f"the linked plan (plan path, PRD excerpt, "
                f"ARCHITECTURE-DECISIONS block) or say `no-plan-available`"
            )
    return errors


@check
def confidence_ceiling_respects_plan_present(t: Transcript) -> list[str]:
    """If `plan_present: false`, ledger confidence may not be HIGH. A
    review without a linked plan cannot fully assess architectural
    drift, so we cap confidence at MEDIUM (SCHEMAS.md)."""
    if t.ledger is None:
        return []
    plan_present = t.ledger.get("plan_present")
    conf = str(t.ledger.get("confidence", "")).upper()
    if plan_present is False and conf == "HIGH":
        return [
            "REVIEW-LEDGER: confidence='HIGH' requires plan_present=true "
            "(SCHEMAS.md — architectural drift unassessable without a plan)"
        ]
    return []


@check
def ledger_shape(t: Transcript) -> list[str]:
    if t.fragment:
        return []
    errors = []
    if t.ledger is None:
        errors.append("REVIEW-LEDGER: missing or unparseable")
        return errors
    missing = _REQUIRED_LEDGER_KEYS - set(t.ledger.keys())
    if missing:
        errors.append(f"REVIEW-LEDGER: missing keys {sorted(missing)}")
        return errors
    conf = str(t.ledger.get("confidence", "")).upper()
    if conf not in _ALLOWED_CONFIDENCES:
        errors.append(
            f"REVIEW-LEDGER: confidence '{conf}' not in {sorted(_ALLOWED_CONFIDENCES)}"
        )
    return errors


@check
def review_round_within_cap(t: Transcript) -> list[str]:
    """pr-review converges in at most three rounds; the ledger carries the counter
    and the head each round reviewed, so the next round can diff from it."""
    if t.skill != "pr-review" or t.fragment or t.ledger is None:
        return []
    errors = []
    rnd = t.ledger.get("round")
    # bool is an int subclass; `true` must not pass as round 1.
    if not isinstance(rnd, int) or isinstance(rnd, bool) or not 1 <= rnd <= _MAX_ROUNDS:
        errors.append(
            f"REVIEW-LEDGER.round={rnd!r}: must be an integer from 1 to {_MAX_ROUNDS}; "
            f"past round {_MAX_ROUNDS}, escalate instead of reviewing again"
        )
    sha = t.ledger.get("reviewed_sha")
    if not isinstance(sha, str) or not _SHA_RE.fullmatch(sha):
        errors.append(f"REVIEW-LEDGER.reviewed_sha={sha!r}: must be the 7-40 hex commit this round reviewed")
    if t.prior is None:
        return errors
    if not t.prior:
        return errors + ["--prior: the previous round's transcript has no REVIEW-LEDGER"]
    prev_round, prev_sha = t.prior.get("round"), t.prior.get("reviewed_sha")
    if (not isinstance(prev_round, int) or isinstance(prev_round, bool)
            or not isinstance(prev_sha, str) or not _SHA_RE.fullmatch(prev_sha)):
        return errors + [f"--prior: the previous ledger has no valid round/reviewed_sha "
                         f"({prev_round!r}, {prev_sha!r})"]
    if rnd != prev_round + 1:
        errors.append(f"REVIEW-LEDGER.round={rnd!r} but the previous round was {prev_round}")
    # Either side may be abbreviated, so a prefix match is the same commit.
    if isinstance(sha, str) and (sha.startswith(prev_sha) or prev_sha.startswith(sha)):
        errors.append(f"REVIEW-LEDGER.reviewed_sha={sha!r} is the head the previous round already reviewed")
    return errors


@check
def ledger_counts_match_findings(t: Transcript) -> list[str]:
    if t.ledger is None:
        return []
    errors = []
    total = t.ledger.get("findings_total")
    if isinstance(total, int) and total != len(t.findings):
        errors.append(
            f"REVIEW-LEDGER.findings_total={total} but parsed {len(t.findings)} findings"
        )

    by_status = {"VALIDATED": 0, "DISMISSED": 0, "DEFERRED": 0}
    critical_validated = 0
    for f in t.findings:
        st = str(f.fields.get("status", "")).upper()
        if st in by_status:
            by_status[st] += 1
        if st == "VALIDATED" and str(f.fields.get("severity", "")).upper() == "CRITICAL":
            critical_validated += 1

    for key, expected in (
        ("validated", by_status["VALIDATED"]),
        ("dismissed", by_status["DISMISSED"]),
        ("deferred", by_status["DEFERRED"]),
        ("critical", critical_validated),
    ):
        val = t.ledger.get(key)
        if isinstance(val, int) and val != expected:
            errors.append(
                f"REVIEW-LEDGER.{key}={val} but parsed {expected} from findings"
            )
    return errors


@check
def fixed_findings_resolve(t: Transcript) -> list[str]:
    """A fix closes a finding only if it names a VALIDATED row and says how the fix was verified."""
    errors: list[str] = []
    statuses = {str(f.fields.get("id", "")): str(f.fields.get("status", "")).upper() for f in t.findings}
    seen: set[str] = set()
    for block in t.fixed_blocks:
        if not isinstance(block, list) or not all(isinstance(row, dict) for row in block):
            errors.append("REVIEW-FIXED: not a list of rows with `id` and `verification`")
            continue
        for row in block:
            fid = str(row.get("id", "") or "<no id>")
            if fid in seen:
                errors.append(f"REVIEW-FIXED: {fid} listed twice")
            seen.add(fid)
            if fid not in statuses:
                errors.append(f"REVIEW-FIXED: {fid} has no REVIEW-FINDINGS row")
            elif statuses[fid] != "VALIDATED":
                errors.append(f"REVIEW-FIXED: {fid} is {statuses[fid]}; only a VALIDATED finding is fixed")
            if not str(row.get("verification", "") or "").strip():
                errors.append(f"REVIEW-FIXED: {fid} missing verification")
    return errors


# ── Evidence review (shared/EVIDENCE_REVIEWER.md output contract) ────────────

_VERDICT_LINE_RE = re.compile(r"^# VERDICT ([A-Za-z0-9_-]+): (VERIFIED|DRIFT-DETECTED|EVIDENCE-INSUFFICIENT)$", re.MULTILINE)
_REVIEW_HEADING_RE = re.compile(r"^# Evidence Review\s*[-:\u2013\u2014]+\s*(\S+)\s*$", re.MULTILINE)
_AC_VERDICTS = {"PASS", "PASS-via-skip", "FAIL", "NO-EVIDENCE"}
# A PASS must quote the log's `state=` line or an exit status, not just say it passed. The brief asks
# for "an exit status", so those words count, as `exit 0` and a log's `.exit` do.
_PASS_QUOTE_RE = re.compile(r"state=\S|\bexit(?:ed)?\b(?:\s+with)?(?:\s+(?:status|code))?\W{0,3}\d|\.exit\b")


def evidence_verdicts(text: str) -> dict[str, str]:
    return {m[1]: m[2] for m in _VERDICT_LINE_RE.finditer(text)}


def _ac_rows(section: str) -> list[tuple[str, str, str]]:
    """(AC, verdict, evidence) per `| AC-n | ... |` line; extra `|` in the evidence stay in it. Where a
    table's header names its second column Verdict, only such tables hold verdicts: a second table keyed
    by AC (red evidence, say) is not one. With no such header every table is read, as before, so a row
    cannot hide behind a header."""
    tables: list[tuple[bool, list[tuple[str, str, str]]]] = []
    in_table = False
    for line in section.splitlines():
        if not line.strip().startswith("|"):
            in_table = False
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if not in_table:
            in_table = True
            tables.append((len(cells) >= 2 and cells[0].lower() == "ac" and cells[1].lower().startswith("verdict"), []))
        if len(cells) >= 2 and re.fullmatch(r"AC-[\w.]+", cells[0]):
            tables[-1][1].append((cells[0], cells[1], " | ".join(cells[2:]).strip()))
    named = any(verdicts for verdicts, _ in tables)
    return [row for verdicts, rows in tables if verdicts or not named for row in rows]


def evidence_review_problems(text: str) -> list[str]:
    """What is wrong with an evidence reviewer's message: a verdict line and a section with a filled
    per-AC table for every ticket, PASS rows quoting the log, and no VERIFIED over a failed AC."""
    verdicts = evidence_verdicts(text)
    if not verdicts:
        return ["no `# VERDICT <id>: <verdict>` line"]
    problems: list[str] = []
    if len(_VERDICT_LINE_RE.findall(text)) != len(verdicts):
        problems.append("a ticket has two `# VERDICT` lines")
    headings = list(_REVIEW_HEADING_RE.finditer(text))
    sections = {m[1]: text[m.end():(headings[i + 1].start() if i + 1 < len(headings) else len(text))]
                for i, m in enumerate(headings)}
    for ticket_id, verdict in verdicts.items():
        if ticket_id not in sections:
            problems.append(f"{ticket_id}: no `# Evidence Review - {ticket_id}` section")
            continue
        rows = _ac_rows(sections[ticket_id])
        if not rows:
            problems.append(f"{ticket_id}: no per-AC rows (`| AC-n | verdict | evidence |`)")
        for ac, ac_verdict, evidence in rows:
            if ac_verdict not in _AC_VERDICTS:
                problems.append(f"{ticket_id} {ac}: AC verdict {ac_verdict!r} not in {sorted(_AC_VERDICTS)}")
            elif not evidence:
                problems.append(f"{ticket_id} {ac}: empty Evidence cell")
            elif ac_verdict == "PASS" and not _PASS_QUOTE_RE.search(evidence):
                problems.append(f"{ticket_id} {ac}: PASS evidence must quote a `state=` or exit line")
            if verdict == "VERIFIED" and ac_verdict in {"FAIL", "NO-EVIDENCE"}:
                problems.append(f"{ticket_id} {ac}: VERIFIED with a {ac_verdict} row")
    return problems


# ── Runner ───────────────────────────────────────────────────────────────────

def run(t: Transcript) -> int:
    total_errors = 0
    for fn in _CHECKS:
        errs = fn(t)
        if errs:
            print(f"[FAIL] {fn.__name__}")
            for e in errs:
                print(f"  {e}")
            total_errors += len(errs)
        else:
            print(f"[PASS] {fn.__name__}")

    print("\n" + "=" * 40)
    if total_errors:
        print(f"{total_errors} error(s). Transcript is NOT safe to post.")
        return 1
    print("All checks passed. Transcript is safe to post.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Reviews pre-post validator")
    parser.add_argument("--transcript", required=True, help="Path to review transcript or catalog file")
    parser.add_argument(
        "--skill", choices=["pr-review", "cleanup", "evidence-review"], default=None,
        help="Which skill produced the transcript (auto-detects if omitted)",
    )
    parser.add_argument(
        "--fragment", action="store_true",
        help="Treat input as a catalog/few-shot file with REVIEW-FINDINGS "
             "blocks but no ledger or gates (auto-detected when path is "
             "under arch-violations/).",
    )
    parser.add_argument(
        "--local", action="store_true",
        help="pr-review with nothing posted (local diff or read-only remote review): no report → post gate is required.",
    )
    parser.add_argument(
        "--repo", default=None,
        help="Repository root for on-disk proof verification (default: none; "
             "pass the reviewed repo to enable path-existence checks).",
    )
    parser.add_argument(
        "--prior", default=None,
        help="pr-review: the previous round's transcript; the round must follow it.",
    )
    args = parser.parse_args()

    transcript_path = Path(args.transcript)
    text = transcript_path.read_text(encoding="utf-8")
    fragment = args.fragment or "arch-violations" in transcript_path.parts

    skill = args.skill
    if skill is None:
        skill = "cleanup" if "REVIEW-PHASE-0" in text else "pr-review"

    if skill == "evidence-review":
        problems = evidence_review_problems(text)
        print("\n".join(problems) or "evidence review is well formed")
        return 1 if problems else 0

    mode = "fragment" if fragment else "transcript"
    print(f"reviews validator (mode: {mode}, skill: {skill})")
    print("=" * 40)
    transcript = parse_transcript(
        text, skill=skill, fragment=fragment, local=args.local,
        repo=Path(args.repo).resolve() if args.repo else None,
    )
    if args.prior:
        try:
            prior_text = Path(args.prior).read_text(encoding="utf-8")
        except OSError as exc:
            print(f"--prior: cannot read {args.prior}: {exc}")
            return 1
        transcript.prior = parse_transcript(prior_text, skill="pr-review").ledger or {}
    return run(transcript)


if __name__ == "__main__":
    sys.exit(main())
