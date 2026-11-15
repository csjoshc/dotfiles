#!/usr/bin/env python3
"""Mechanical prose checks: prints `path:line: code message` lines and exits 1 when it finds any.

  prose_check.py [--mode default|easy|ste] [--final] <file | -> ...

Report only; it never edits. A finding is a place to look, not a verdict: the script cannot parse grammar,
so a code that ends in `?` marks a guess. Code blocks, tables, headings, frontmatter and quoted text are skipped.
default  em dashes, and this file's short lists of stock phrases, watch words and filler (references/patterns.md
         has the full set).
easy     default, plus sentences over 20 words, a clause that drops `that` before a pronoun subject, and a
         mental-state verb on a subject that cannot think ("the function assumes").
ste      default, plus the ASD-STE100 limits a script can count: 20 words in a numbered step, 25 in any other
         sentence, 6 sentences in a paragraph, contractions, and passive, perfect, progressive and `-ing` forms.
A path that cannot be read is named on stderr, and the run then exits 2.
Two runs per text: the first footer asks for a rerun with --final, and the --final footer says to stop editing.
"""
from __future__ import annotations

import argparse
import re
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

MAX_FINDINGS = 20  # listed lines; the agent reads every byte
CAPS = {"easy": (20, 20), "ste": (20, 25)}  # words: (numbered step, any other sentence)
MAX_PARAGRAPH = 6  # sentences, ste only

STOCK = re.compile(
    r"\b(?:here(?:'s| is) the thing|the truth is|it turns out|let me be clear|can we talk about|let that sink in"
    r"|make no mistake|here(?:'s| is) why (?:that|this|it) matters|(?:it(?:'s| is) )?worth noting|at its core"
    r"|in this section,? we|let me walk you through|as we(?:'ll| will) see|great question|i hope this helps"
    r"|let me know if|in today's|when it comes to|at the end of the day|in a world where|in conclusion|to sum up"
    r"|in summary|in simple terms|the key (?:idea|takeaway)|this is huge|this changes everything|think about it"
    r"|and that's okay|what most people get wrong|here(?:'s| is) what nobody tells you|game[- ]changer"
    r"|paradigm shift|stands as a testament|plays an? (?:vital|crucial|key|pivotal) role|pivotal moment"
    r"|it(?:'s| is) important to note|needless to say)\b", re.I)
WATCH = re.compile(
    r"\b(?:delv(?:e|es|ed|ing)|tapestry|leverag(?:e|es|ed|ing)|utiliz(?:e|es|ed|ing)|streamlin(?:e|es|ed|ing)"
    r"|seamless(?:ly)?|cutting-edge|groundbreaking|ever-evolving|supercharg(?:e|es|ed|ing)|robust|multifaceted"
    r"|meticulous(?:ly)?|paramount|transformative|empower(?:s|ed|ing)?|foster(?:s|ed|ing)?|embark(?:s|ed|ing)?)\b", re.I)
FILLER = re.compile(
    r"\b(?:honestly|genuinely|truly|literally|really|fundamentally|crucially|importantly|interestingly)\b", re.I)
FORMULA = re.compile(
    r"\bnot (?:just|only|merely|simply) [^.;:\n]{1,60}?,? but\b"
    r"|\b(?:is|was|are|were)(?:n't| not) (?:just |only |about )?[^.!?\n]{1,50}[.!?] (?:It|They|That|This)(?:'s|'re| is| are| was)\b",
    re.I)
QUOTED = re.compile(r'"[^"]{1,200}"|“[^”]{1,200}”')

SUBORDINATORS = frozenset("if when once after before because while since unless until although though as so that "
                          "whether whenever where and but or then".split())
TIME_NOUNS = frozenset("time day night week month year morning evening moment second minute hour way".split())
# A word here between the noun and the next subject means a new clause or phrase starts, not a relative clause.
JOINERS = SUBORDINATORS | frozenset(
    "which who whom whose of to in on for with from by at into is are was were be has have had does do did can will "
    "not than without within beside under over between through across against about per via inside outside behind "
    "during around near upon onto off like".split())
# "the names the tool reads", "the file you edited": a noun, then a new subject and its verb, with no `that`.
NO_RELATIVIZER = re.compile(
    r"\b(?:the|a|an)\s+([\w-]+(?:\s+[\w-]+)?)\s+(?:(I|we|you|they|he|she|it)\s+([a-z]\w*)"
    r"|(?:the|a|an|its|their|our|your)\s+[\w-]+\s+([\w-]+)(?:\s+([\w-]+))?)", re.I)
VERB_AFTER_NOUN = re.compile(
    r"\w+(?:s|ed)|caught|found|made|wrote|sent|took|gave|built|held|kept|ran|saw|read|set|put|got|had|did|can|will"
    r"|would|must|should|could|may|might|was|were", re.I)
MENTAL = re.compile(
    r"(?<![\w()`.-])([\w()`.-]+)\s+(?:(?:never|always|also|still|now|silently|simply|just|already|no longer)\s+)?"
    r"(swallows|bites|chokes|complains|refuses|wants|knows|thinks|believes|assumes|decides|forgets|remembers|hopes"
    r"|cares|trusts|notices|realizes|pretends)\b")
THINKERS = frozenset("he she who that which one user developer reviewer engineer person team nobody everyone someone "
                     "anyone author reader operator owner customer finance".split())

BE = r"(?:is|are|was|were|be|been|being|am)"
IRREGULAR = ("been|done|gone|known|made|written|taken|given|seen|shown|sent|set|kept|held|built|found|lost|read|run|put"
             "|cut|left|met|paid|sold|told|thought|bought|brought|caught|taught|broken|chosen|driven|fallen|forgotten"
             "|frozen|hidden|spoken|stolen|thrown|begun|drawn|grown|shut|split|spread|stuck|struck|won|understood"
             "|withdrawn|overridden|rewritten")
PARTICIPLE = rf"(?:\w+ed|{IRREGULAR})"
PASSIVE = re.compile(rf"\b{BE}\s+(?:not\s+)?(?:\w+ly\s+)?{PARTICIPLE}\b", re.I)
# `read` after have is most often a noun ("have read access"), so the perfect leaves it out.
PERFECT = re.compile(rf"\b(?:has|have|had)\s+(?:not\s+)?(?:\w+ly\s+)?(?!read\b){PARTICIPLE}\b", re.I)
PROGRESSIVE = re.compile(rf"\b{BE}\s+(?:not\s+)?(?:\w+ly\s+)?\w+ing\b", re.I)
# A gerund after a preposition, or a participle clause after a comma ("after restarting", ", causing").
ING = re.compile(r"(?:\b(?:by|after|before|when|while|without|for|of|on|in|from|instead of)\s+|,\s+)(\w{2,}ing)\b", re.I)
ING_NOUNS = frozenset("staging logging warning setting string thing nothing anything something everything during "
                      "sibling morning evening building meeting mapping binding encoding padding timing routing "
                      "monitoring testing training networking billing pricing tracing versioning formatting "
                      "rendering king ring spring bring".split())
CONTRACTION = re.compile(r"\b\w+(?:n't|'re|'ve|'ll)\b|\b(?:it|that|there|here|what|who|let|he|she)'s\b", re.I)

ABBREVIATION = re.compile(r"\b(?:[Ee]\.g|[Ii]\.e|vs|cf|Mr|Mrs|Dr|Fig|approx)\.")
SENTENCE_END = re.compile(r"(?<=[.!?])[\"'”’)\]]*\s+(?=[\"'“‘(\[]*[A-Z0-9`])")
FENCE = re.compile(r"(`{3,}|~{3,})")
ITEM = re.compile(r"(?:>\s*)*(?:[-*+]|(\d+[.)]))\s+(.*)")


@dataclass(frozen=True)
class Block:
    line: int  # 1-based line of its first text
    text: str  # inline markdown removed, newlines kept so offsets still map to lines
    step: bool  # a numbered list item


@dataclass(frozen=True)
class Finding:
    line: int
    code: str
    message: str


def _inline(text: str) -> str:
    text = re.sub(r"`[^`\n]+`", "CODE", text)
    text = re.sub(r"!?\[([^\]\n]{0,300})\]\([^)\n]{0,500}\)", r"\1", text)
    text = re.sub(r"https?://[^\s<>]*[^\s<>.,;:!?)\]]", "URL", text)
    return re.sub(r"(?<!\w)[*_]{1,3}(?=\S)|(?<=\S)[*_]{1,3}(?!\w)", "", text)


def blocks(source: str) -> Iterator[Block]:
    lines = [line.rstrip("\r") for line in source.split("\n")]  # splitlines() also breaks on form feeds
    skip_until = 0
    if lines and lines[0].strip() == "---" and "---" in (ln.strip() for ln in lines[1:]):
        skip_until = next(i for i, ln in enumerate(lines[1:], 2) if ln.strip() == "---")
    fence = ""
    start, step = 0, False
    current: list[str] = []
    for number, raw in enumerate(lines, 1):
        text = raw.strip()
        if number <= skip_until:
            continue
        opened = FENCE.match(text)
        boundary = bool(fence or opened or not text or text.startswith(("#", "|", "<!--"))
                        or re.fullmatch(r"[-*_=]{3,}", text))
        item = None if boundary else ITEM.match(text)
        if (boundary or item) and current:
            yield Block(start, _inline("\n".join(current)), step)
            current = []
        if fence:
            # Only a bare run of the same character, at least as long, closes a fence (CommonMark).
            closing = FENCE.fullmatch(text)
            if closing and closing.group(1)[0] == fence[0] and len(closing.group(1)) >= len(fence):
                fence = ""
        elif opened:
            fence = opened.group(1)
        elif item:
            start, step, current = number, bool(item.group(1)), [item.group(2)]
        elif not boundary:
            if not current:
                start, step = number, False
            current.append(re.sub(r"^(?:>\s*)+", "", text))
    if current:
        yield Block(start, _inline("\n".join(current)), step)


def sentences(text: str) -> Iterator[tuple[int, str]]:
    """(offset, sentence) pairs; an abbreviation's period does not end a sentence."""
    masked = ABBREVIATION.sub(lambda m: m.group(0)[:-1] + "\0", text)
    position = 0
    for end in SENTENCE_END.finditer(masked):
        yield position, text[position:end.start()]
        position = end.end()
    yield position, text[position:]


def _words(sentence: str) -> int:
    return sum(1 for token in sentence.split() if any(ch.isalnum() for ch in token))


def _quote(text: str, limit: int = 48) -> str:
    flat = " ".join(text.split())
    return f'"{flat if len(flat) <= limit else flat[:limit].rstrip() + "…"}"'


def _word_before(sentence: str, offset: int) -> str:
    before = sentence[:offset].split()
    return before[-1].lower().strip(",;:(") if before else ""


def _easy(sentence: str) -> Iterator[tuple[int, str, str]]:
    """(offset in the sentence, code, message) for each guess."""
    for match in NO_RELATIVIZER.finditer(sentence):
        head = match.group(1).lower().split()
        # "the worker treats it as": a second head word in -s is a verb, so this is a plain clause.
        # "When the job ran it wrote": right after a subordinator the head is a clause of its own.
        plain_clause = len(head) == 2 and head[1].endswith("s")
        if match.group(2):
            verb_fits = match.group(3).lower() not in JOINERS
        else:  # the new subject is one noun or two, so its verb is the next word or the one after
            verb_fits = any(word and VERB_AFTER_NOUN.fullmatch(word) for word in match.group(4, 5))
        if (verb_fits and not plain_clause and head[-1] not in TIME_NOUNS and not JOINERS.intersection(head)
                and _word_before(sentence, match.start()) not in SUBORDINATORS):
            yield match.start(), "no-relativizer?", f"{_quote(match.group(0))}: add `that` or split the sentence"
    for match in MENTAL.finditer(sentence):
        if match.group(1).lower() not in THINKERS:
            yield match.start(), "mental-verb?", f"{_quote(match.group(0))}: say literally what happens"


def _ste(sentence: str) -> Iterator[tuple[int, str, str]]:
    for code, pattern in (("contraction", CONTRACTION), ("passive?", PASSIVE), ("tense?", PERFECT),
                          ("tense?", PROGRESSIVE)):
        for match in pattern.finditer(sentence):
            if pattern is not PROGRESSIVE or match.group(0).split()[-1].lower() not in ING_NOUNS:
                yield match.start(), code, _quote(match.group(0))
    for match in ING.finditer(sentence):
        if match.group(1).lower() not in ING_NOUNS:
            yield match.start(1), "ing-form?", _quote(match.group(0).lstrip(", "))


def check(source: str, mode: str = "default") -> list[Finding]:
    findings: list[Finding] = []
    for block in blocks(source):
        def line_at(offset: int, block: Block = block) -> int:
            return block.line + block.text.count("\n", 0, offset)

        # Same length as block.text, so offsets still map to lines: quoted text blanked, wrapped lines joined
        # and typographic apostrophes made plain, so one pattern matches each phrase.
        flat = QUOTED.sub(lambda m: m.group(0)[0] + " " * (len(m.group(0)) - 2) + m.group(0)[-1], block.text)
        flat = flat.replace("\n", " ").replace("’", "'")
        for offset in (i for i, ch in enumerate(flat) if ch == "—"):
            findings.append(Finding(line_at(offset), "em-dash", "use a comma or two sentences"))
        for code, pattern in (("stock-phrase", STOCK), ("watch-word", WATCH), ("filler", FILLER), ("formula", FORMULA)):
            findings.extend(Finding(line_at(m.start()), code, _quote(m.group(0))) for m in pattern.finditer(flat))
        if mode == "default":
            continue
        cap = CAPS[mode][0 if block.step else 1]
        count = 0
        for offset, sentence in sentences(block.text):
            words = _words(sentence)
            if words < 2:
                continue
            count += 1
            line = line_at(offset + len(sentence) - len(sentence.lstrip()))
            if words > cap:
                findings.append(Finding(line, "long-sentence", f"{words} words (cap {cap}): {_quote(sentence)}"))
            guesses = (_easy if mode == "easy" else _ste)(flat[offset:offset + len(sentence)])
            findings.extend(Finding(line_at(offset + at), code, message) for at, code, message in guesses)
        if mode == "ste" and count > MAX_PARAGRAPH:
            findings.append(Finding(block.line, "long-paragraph", f"{count} sentences (cap {MAX_PARAGRAPH})"))
    return sorted(findings, key=lambda f: f.line)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Mechanical prose checks; report only.")
    parser.add_argument("--mode", choices=("default", "easy", "ste"), default="default")
    parser.add_argument("--final", action="store_true", help="second and last run for this text")
    parser.add_argument("paths", nargs="+", help="files to check; - reads stdin")
    args = parser.parse_args(argv)
    total, unreadable = 0, False
    for path in args.paths:
        try:
            raw = sys.stdin.buffer.read() if path == "-" else Path(path).read_bytes()
            source = raw.decode("utf-8-sig")  # drops a byte order mark, which would hide the frontmatter fence
        except (OSError, UnicodeDecodeError) as error:
            reason = "not UTF-8 text" if isinstance(error, UnicodeDecodeError) else error.strerror or str(error)
            print(f"prose-check: cannot read {path}: {reason}", file=sys.stderr)
            unreadable = True
            continue
        findings = check(source, args.mode)
        total += len(findings)
        for finding in findings[:MAX_FINDINGS]:
            print(f"{path}:{finding.line}: {finding.code} {finding.message}")
        if len(findings) > MAX_FINDINGS:
            print(f"{path}: +{len(findings) - MAX_FINDINGS} more")
    if not total:
        if not unreadable:
            print(f"prose-check: clean ({args.mode})")
    elif args.final:
        print(f"prose-check: {total} left ({args.mode}). Final run: stop editing and report these.")
    else:
        print(f"prose-check: {total} to inspect ({args.mode}). Fix the real problems, then rerun once with --final.")
    if unreadable:
        return 2
    return 1 if total else 0


if __name__ == "__main__":
    sys.exit(main())
