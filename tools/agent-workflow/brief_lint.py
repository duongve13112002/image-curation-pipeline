"""Gate for worker briefs: Git writes (R3 audit F-10, P-10) and the PM's own repeated brief mistakes (T-MEM).

Usage: python -B -I brief_lint.py [--require-footer] [--brief [--footer F]] <brief.md>...
       python -B -I brief_lint.py --footer-ref [--footer F]   (prints the footer reference block)
       python -B -I brief_lint.py --footer-digest [--footer F]   (prints the sha256 the reference quotes)
Exit 0: clean. Exit 1: findings (one `file:line: [rule] text` per hit). `cli_worker.py start` and `send` call
`lint_message` and refuse to launch on a finding (`--lint-waive "<reason>"` logs an override).

Rules that run on every message (`full=False`):
- git-write: workers never commit, merge, stash, push or create branches (footer rule 2; the PM does). Only Git
  actions are flagged: `git <verb>`, a branch-creating phrase, or a bare verb followed by a Git object in the same
  clause ("merge the masks" or "commit the transaction" are plain English and pass). Checked per clause (split on
  commas and but/and/then/so/or/nor): a clause with a negation ("do not", "is forbidden", "is denied") or the PM
  before the verb is allowed, and that allowance carries to the next list item of a Git verb ("never merge,
  stash or push") but not across but/then/so. Not checked: the footer block, fenced code, blockquotes, inline code,
  double- and single-quoted text.
- base-url-empty / base-url-unset (mistake #27): the brief never makes `ANTHROPIC_BASE_URL` empty and, when it
  names the variable, says it is unset. Checked in code and quotes too.
- gemini-absolute-path (#12, #18) and inline-python (#14).
Rules of a complete brief (`full=True`: a start, or a send for which `is_brief_message` holds, i.e. a `[NEW TASK`
line in any case or a `Kind:` header outside a fence):
- kind: a `Kind:` header line with one of KINDS (feature, code, review, docs, scout, run, trivial);
- footer: .agents/policy/AGENT_BRIEF_FOOTER.md verbatim, or (decision 721 B) its reference block: a line
  `Footer: .agents/policy/AGENT_BRIEF_FOOTER.md sha256:<hex of the footer, CRLF and trailing blanks folded>`
  followed directly by the FOOTER_REF_RULES lines quoted verbatim (more verbatim rules may follow; no other
  line). A wrong path, a stale hash or a non-verbatim line in the block is refused. `--footer-ref` prints the block;
- lane (decision 721 A): an optional `Lane:` header; `small-fix` only with `Kind: code` and with `Regression test:`
  and `Small-fix scope:` header lines (at least 20 characters each; the scope names a changed file). Whether a
  change qualifies stays PM judgement: no word list decides it (S36);
- r-ids: `R-IDs:` with an R-<n> for a feature;
- test-sets (#25): feature, code and review briefs name the configs sweep, `test_config_key_effect`,
  `test_evidence_hash_scopes`, `test_json_depth`, the digest-pin suites and the importers, or carry a line
  `Test sets: not applicable: <reason of at least 10 characters>`;
- run-gates (#8, #9): a run brief names the one-job smoke, `run_approval_gate.py check` and `gpu_preflight`;
- slices (#26): with a `Task file:` header, every id of that file's slice table (a table whose first header cell
  starts with `Slice`) appears in the brief;
- task-file: the `Task file:` path stays inside the checkout (`read_task_file`); an outside path is not read.
- root-cause (decision 568): a non-review brief whose `[NEW TASK ...]` tag names a fix carries `Root cause:` and
  `Class sweep:` header lines (at least 20 characters each), so no fix goes out before its root cause and the audit
  of every sibling site.

Approach-note provenance (decision 582; the approach scout comes before the code):
- a feature brief requires an `Approach note:` path; `none` is refused even when it names a file read;
- a code brief may instead use `none: <reason>` naming the file the PM read to skip the scout;
- a note path must differ from `Task file:` after the same lexical path normalization on both values (slashes,
  dot components and case for Windows paths); the scout's output is separate from the task record;
- the existing minimum of 20 characters and read-file pattern remain unchanged. This rule compares header values;
  it does not read note files or introduce a vocabulary of reasons.
"""

from __future__ import annotations

import argparse
import bisect
import hashlib
import ntpath
import os
import re
import sys
import unicodedata
from pathlib import Path, PureWindowsPath
from typing import NamedTuple

FOOTER_HEADING = "# Agent brief footer"

_VERBS = r"(?:commit|merge|stash|push|rebase|cherry-pick)"
# Bare verb in imperative or infinitive form; "commits", "merged", "merge-tree", "merge check" do not match.
_VERB = re.compile(
    rf"(?<![\w-]){_VERBS}(?![\w-])"
    r"(?!\s+(?:check|gate|base|conflicts?|procedure|candidates?|commits?|requests?)\b)",
    re.IGNORECASE,
)
_GIT_CMD = re.compile(rf"(?<![\w-])git\s+{_VERBS}(?![\w-])", re.IGNORECASE)
# A Git object after the verb makes the bare verb a Git action.
_OBJECT = re.compile(
    r"\b(?:changes?|commits?|branch(?:es)?|worktree|HEAD|origin|upstream|remote|main|master|locally|"
    r"the\s+batch|REFNAME)\b",
    re.IGNORECASE,
)
_BRANCH = re.compile(
    r"(?<![\w-])(?:(?:create|make|open|cut|start|switch\s+to|check\s*out)\s+"
    r"(?:an?\s+|the\s+|your\s+)?(?:new\s+|own\s+|separate\s+)?branch"
    r"|branch\s+off|git\s+branch|git\s+checkout\s+-b|git\s+switch\s+-c)(?![\w-])",
    re.IGNORECASE,
)
_NEGATION = re.compile(
    r"\b(?:do\s+not|don't|dont|never|must\s+not|may\s+not|cannot|can't|not\s+allowed|forbidden|"
    r"denied|without|no\s+one|nobody|not)\b",
    re.IGNORECASE,
)
_PM = re.compile(r"\bPM\b")
_LQ, _RQ = chr(0x201C), chr(0x201D)
_QUOTED = re.compile(rf'"[^"\n]*"|{_LQ}[^{_RQ}\n]*{_RQ}|(?<!\w)\'[^\'\n]*\'(?!\w)')
_CODE = re.compile(r"`[^`\n]*`")
_REF_LIKE = re.compile(r"[\w.-]+/[\w./-]+|[A-Za-z][\w.]*-[\w.-]*\d{6,}")
_SENTENCE_END = re.compile(r"(?<=[.;:!?])\s+|\s+[-" + chr(0x2013) + chr(0x2014) + r"]\s+")
_CLAUSE_SEP = re.compile(
    r"\s*,\s*(?:(?:but|and|then|so|or|nor)\s+)?|\s+(?:but|and|then|so|or|nor)\s+", re.IGNORECASE
)
_NO_CARRY = {"but", "then", "so"}
_LIST_START = re.compile(r"^\s*(?:[-*+]\s|\d+[.)]\s|\||#)")


def _strip_footer(text: str) -> str:
    cut = text.find(FOOTER_HEADING)
    return text if cut < 0 else text[:cut]


def _mask(text: str) -> str:
    """Blank quoted text and code (same length); a ref-like code span becomes the word REFNAME."""

    def code(match: re.Match[str]) -> str:
        span = match.group()
        if len(span) >= 9 and _REF_LIKE.fullmatch(span[1:-1]):
            return ("REFNAME" + " " * len(span))[: len(span)]
        return " " * len(span)

    text = _CODE.sub(code, text)
    return _QUOTED.sub(lambda m: " " * len(m.group()), text)


def _blocks(text: str) -> list[list[tuple[int, str]]]:
    """Paragraph blocks of (line number, stripped line); wrapped lines of one paragraph stay together."""
    blocks: list[list[tuple[int, str]]] = []
    current: list[tuple[int, str]] = []
    in_fence = False
    for number, line in enumerate(text.splitlines(), start=1):
        stripped = line.strip()
        if stripped.startswith("```"):
            in_fence = not in_fence
            skip = True
        else:
            skip = in_fence or stripped.startswith(">")
        if skip or not stripped or _LIST_START.match(line):
            if current:
                blocks.append(current)
            current = []
        if skip or not stripped:
            continue
        current.append((number, stripped))
    if current:
        blocks.append(current)
    return blocks


def _segments(text: str, pattern: re.Pattern[str]) -> list[tuple[int, str, str]]:
    """(start offset, segment, lower-cased separator before it) for each piece between separators."""
    out: list[tuple[int, str, str]] = []
    pos, before = 0, ""
    for match in pattern.finditer(text):
        out.append((pos, text[pos : match.start()], before))
        pos, before = match.end(), match.group().strip().lower()
    out.append((pos, text[pos:], before))
    return out


def _lint_sentence(sentence: str) -> int | None:
    """Offset of the first Git-write request in the sentence, or None."""
    carry = False
    for start, clause, separator in _segments(sentence, _CLAUSE_SEP):
        words = re.findall(r"[a-z]+", separator)
        inherit = carry and bool(separator) and not (words and words[-1] in _NO_CARRY)
        git = _GIT_CMD.search(clause) or _BRANCH.search(clause)
        bare = _VERB.search(clause)
        hit = git or bare
        if hit is None:
            carry = False
            continue
        is_action = git is not None or (
            bare is not None and _OBJECT.search(clause[bare.end() :]) is not None
        )
        allowed = bool(_NEGATION.search(clause) or _PM.search(clause[: hit.start()])) or inherit
        if is_action and not allowed:
            return start + hit.start()
        carry = allowed
    return None


def lint_brief(text: str) -> list[tuple[int, str]]:
    """Return (1-based line number, offending sentence) for every worker Git-write request."""
    findings: list[tuple[int, str]] = []
    for block in _blocks(_strip_footer(text)):
        joined = _mask(" ".join(line for _, line in block))
        starts: list[int] = []
        offset = 0
        for _, line in block:
            starts.append(offset)
            offset += len(line) + 1
        for s_start, sentence, _ in _segments(joined, _SENTENCE_END):
            found = _lint_sentence(sentence)
            if found is not None:
                index = bisect.bisect_right(starts, s_start + found) - 1
                findings.append((block[index][0], sentence.strip()))
    return findings


class Finding(NamedTuple):
    rule: str
    line: int
    message: str


# Brief kinds (protocol-bound: the header vocabulary documented in .agents/policy/AGENT_TASK_TEMPLATE.md and the footer).
KINDS = ("feature", "code", "review", "docs", "scout", "run", "trivial")
# Kinds whose diff or subject can change code, configs or contracts: they carry the class test sets (#25).
SETS_KINDS = ("feature", "code", "review")
# Kinds that change code and so carry the approach note (decision 582): the approach scout comes first.
APPROACH_KINDS = ("feature", "code")
BASE_URL = "ANTHROPIC_BASE_URL"
# Decision 721 B, protocol-bound: the path a reference block names, and the footer rules it quotes verbatim. The
# numbers are evidence-chosen (T-LEANWF task file: lesson entries of tasks/LESSONS_LEARNED.md per footer rule topic:
# rule 1 16, rule 2 10, rule 7 9, rule 10 9, rule 18 7 of 84); a footer renumbering is caught by the rule lookup.
FOOTER_PATH = ".agents/policy/AGENT_BRIEF_FOOTER.md"
FOOTER_REF_RULES = (1, 2, 7, 10, 18)
_FOOTER_REF = re.compile(
    r"^\s*\*{0,2}Footer\*{0,2}\s*:\s*\*{0,2}\s*`?([^`\s]+)`?\s+sha256:([0-9A-Fa-f]+)\b"
)
_FOOTER_RULE = re.compile(r"^(\d+)\.\s")
# Decision 721 A, protocol-bound header vocabulary: the lanes a brief may declare and the kind each one requires.
LANES = {"small-fix": "code"}
# Layout of the wording check, as _RCA_MIN_CHARS: shortest value that can name a test or a file and a reason.
_LANE_MIN_CHARS = 20
_HEADER = re.compile(
    r"^\s*(?:[-*]\s+)?\*{0,2}(Kind|R-IDs|Task file|Root cause|Class sweep|Approach note|Lane|Regression test"
    r"|Small-fix scope)\*{0,2}"
    r"\s*:\s*\*{0,2}\s*(.*?)\s*$",
    re.IGNORECASE,
)
# Decision 568 (user 2026-11-05: no fix loops, root cause and audit before any fix): a fix brief, i.e. a
# `[NEW TASK ...]` tag naming a fix, carries the root cause and the bug-class sweep as header lines.
_TAG_TEXT = re.compile(r"^(?:[\s#>*_`+|-]|<!--)*\[\s*new\s+task([^\]\n]*)", re.IGNORECASE)
_FIX_WORD = re.compile(r"(?<![a-z])fix", re.IGNORECASE)
# Layout of the wording check, not a deployment choice: shortest header value that can name a cause or a sweep.
_RCA_MIN_CHARS = 20
# Same layout reason for the approach note: shortest value that can name a project path or `none: <reason>`.
_APPROACH_MIN_CHARS = 20
_APPROACH_NONE = re.compile(r"none\b", re.IGNORECASE)
# A skipped scout is justified by a file actually read, not by a phrase. A file is a token shaped like one: path
# characters, a dot and an extension of 2-8 alphanumerics that starts with a letter (`brief_lint.py`, `ci.log`,
# `.tmp/x/report.txt`, `evidence.csv`). `e.g.`, `i.e.` and version numbers (`v1.2`, `3.4`) are not (T-TOOL-4 C4).
_APPROACH_READ_FILE = re.compile(r"[\w./-]+\.[A-Za-z][A-Za-z0-9]{1,7}\b")
_RID = re.compile(r"(?<![\w-])R-\d+[a-z]?(?![\w-])")
_SETS_WAIVER = re.compile(
    r"^\s*(?:[-*]\s+)?\*{0,2}Test sets\*{0,2}\s*:\s*\*{0,2}\s*not applicable\s*:\s*(\S.{9,})$",
    re.IGNORECASE,
)
# Each class set a code brief must name (mistake #25): label -> pattern.
_SET_PATTERNS = {
    'the configs sweep (`rg -l "configs/" tests`)': re.compile(
        r"rg\s+-l\s+[\"']configs/[\"']\s+tests|configs/?\s+sweeps?", re.IGNORECASE
    ),
    "`test_config_key_effect`": re.compile(r"test_config_key_effect"),
    "`test_evidence_hash_scopes`": re.compile(r"test_evidence_hash_scopes"),
    "`test_json_depth`": re.compile(r"test_json_depth"),
    "the digest-pin suites": re.compile(r"digest[- ]pin", re.IGNORECASE),
    "every test importing a changed module": re.compile(
        r"tests?\s+import(?:ing|s)\b|\bimporters?\b", re.IGNORECASE
    ),
}
_SMOKE = re.compile(
    r"(?:one|1)[- ]job\s+smoke|smoke\s+(?:one|1)\s+job|smoke\s+test\s+of\s+(?:one|1)\s+job",
    re.IGNORECASE,
)
# `check` may follow global options (`--worktree DIR`, `--project-root DIR`, ...): any `--name value` pairs, the
# value bare or quoted. An option without a value, or another sub-command, does not match. A bare value holds no
# quote character, so a quoted value (`--worktree "a check"`) can never be split to fake the sub-command; the
# script name has a leading boundary, so `other_run_approval_gate.py` is another script.
_GATE_CHECK = re.compile(
    r"(?<![\w-])run_approval_gate\.py"
    r"(?:\s+--[\w-]+\s+(?:\"[^\"\n]*\"|'[^'\n]*'|[^\s\-\"'][^\s\"']*))*"
    r"\s+check(?![\w-])"
)
_PREFLIGHT = re.compile(r"gpu_preflight")
_GEMINI_ABS = re.compile(
    r"-(?:PromptPath|Workspace|TaskPath)\s+[\"']?(?:[A-Za-z]:[\\/]|/)", re.IGNORECASE
)
_INLINE_PY = re.compile(r"python[\w.]*\s+(?:-\s*<<|-c\s+[\"'][^\"'\n]*$)", re.IGNORECASE)
_FENCE = re.compile(r"^\s*```")
_BASE_ASSIGN_EMPTY = re.compile(r"[`*]{0,2}\s*=\s*(?:\"\"|'')?\s*$")
# "empty"/"blank" right after the name ("X empty", "X is blank", "X set it to empty"); a later sentence about
# something else being empty ("X unset and the output directory empty") is not about the variable.
_EMPTY_AFTER = re.compile(
    r"^[`*\"'(:\s]{0,5}(?:(?:is|are|was|be|being|stays?|left|set|it|to|as|kept|keep|an?)\s+){0,4}"
    r"(?:empty|blank)\b",
    re.IGNORECASE,
)
_EMPTY_BEFORE = re.compile(r"\b(?:empty|blank)\s+(?:value\s+)?[`*(]*$", re.IGNORECASE)
_BASE_NEGATION = re.compile(r"\b(?:never|not|no|don't|dont|instead|rather)\b", re.IGNORECASE)
_BASE_UNSET = re.compile(
    rf"{BASE_URL}[`*\s]{{0,4}}(?:(?:is|stays|stay|must\s+be|being|remains)\s+)?unset",
    re.IGNORECASE,
)
# Layout of the wording check, not a deployment choice: how far before the name "empty" still refers to it.
_BASE_BEFORE = 25


def _clean(text: str) -> str:
    return "\n".join(line.rstrip() for line in text.replace("\r\n", "\n").split("\n")).strip()


def footer_digest(footer: str) -> str:
    """sha256 of the footer after `_clean`, so a CRLF checkout or trailing blanks give the same reference."""
    return hashlib.sha256(_clean(footer).encode("utf-8")).hexdigest()


def _footer_rules(footer: str) -> dict[int, str]:
    """Numbered footer rule lines: number -> the whole line (a rule is one line in the footer)."""
    rules: dict[int, str] = {}
    for line in _clean(footer).split("\n"):
        match = _FOOTER_RULE.match(line)
        if match:
            rules.setdefault(int(match[1]), line)
    return rules


def footer_reference(footer: str) -> str:
    """The reference block a brief may carry instead of the whole footer (decision 721 B)."""
    rules = _footer_rules(footer)
    missing = [str(n) for n in FOOTER_REF_RULES if n not in rules]
    if missing:
        raise ValueError(f"the footer has no rule {', '.join(missing)}: update FOOTER_REF_RULES")
    head = (
        f"Footer: `{FOOTER_PATH}` sha256:{footer_digest(footer)} "
        "(sha256 of the file read as UTF-8 with CRLF as LF, trailing blanks on each line and outer blank lines "
        "removed; reproduce with `python tools/agent-workflow/brief_lint.py --footer-digest`; read the whole file "
        "before Step 0; it binds as if appended; its most-broken rules:)"
    )
    return "\n".join([head, *(rules[n] for n in FOOTER_REF_RULES)])


def _find_footer_ref(lines: list[str]) -> tuple[int, re.Match[str]] | None:
    """(0-based index, match) of the first `Footer:` reference line outside fenced code."""
    in_fence = False
    for index, line in enumerate(lines):
        if _FENCE.match(line):
            in_fence = not in_fence
            continue
        match = None if in_fence else _FOOTER_REF.match(line)
        if match:
            return index, match
    return None


def _footer_ref_findings(text: str, footer: str) -> list[Finding] | None:
    """Findings of the brief's footer reference block, or None when it carries no reference line."""
    lines = [line.rstrip() for line in text.split("\n")]
    found = _find_footer_ref(lines)
    if found is None:
        return None
    index, match = found
    number = index + 1
    findings: list[Finding] = []
    path = match[1].replace("\\", "/").removeprefix("./")
    if path != FOOTER_PATH:
        message = f"the footer reference names {match[1]!r}; the footer is `{FOOTER_PATH}`"
        findings.append(Finding("footer", number, message))
    if match[2].lower() != footer_digest(footer):
        message = (
            "the footer reference hash does not match the current footer (stale or edited): "
            "regenerate it with `brief_lint.py --footer-ref`"
        )
        findings.append(Finding("footer", number, message))
    rules = _footer_rules(footer)
    quoted: set[int] = set()
    for line_number, line in enumerate(lines[index + 1 :], start=number + 1):
        if not line.strip():
            break
        rule = _FOOTER_RULE.match(line)
        if rule is None or rules.get(int(rule[1])) != line:
            message = "a line of the footer reference block is not a footer rule quoted verbatim"
            findings.append(Finding("footer", line_number, message))
        else:
            quoted.add(int(rule[1]))
    missing = [str(n) for n in FOOTER_REF_RULES if n not in quoted]
    if missing:
        message = f"the footer reference quotes the most-broken rules verbatim; missing: {', '.join(missing)}"
        findings.append(Finding("footer", number, message))
    return findings


def header_fields(text: str) -> dict[str, tuple[int, str]]:
    """First `Kind:`, `R-IDs:`, `Task file:`, `Root cause:`, `Class sweep:` and `Approach note:` header line outside
    fenced code:
    key -> (line, value)."""
    found: dict[str, tuple[int, str]] = {}
    in_fence = False
    for number, line in enumerate(text.split("\n"), start=1):
        if _FENCE.match(line):
            in_fence = not in_fence
            continue
        match = None if in_fence else _HEADER.match(line)
        if match:
            found.setdefault(match[1].lower(), (number, match[2].strip("` *")))
    return found


def _fold(text: str) -> str:
    """NFKC (fullwidth brackets and colons become ASCII), no format characters (BOM, zero-width space), LF lines."""
    folded = unicodedata.normalize("NFKC", text)
    folded = "".join(c for c in folded if unicodedata.category(c) != "Cf")
    return folded.replace("\r\n", "\n").replace("\r", "\n")


# A line that opens with the tag, after whitespace and the markup a heading, quote, list or comment adds.
_TAG_LINE = re.compile(r"^(?:[\s#>*_`+|-]|<!--)*\[\s*new\s+task", re.IGNORECASE)


def is_brief_message(text: str) -> bool:
    """Whether a worker message is a task brief and gets the full lint. Allowlist invariant: a message is a brief iff,
    after folding, some line opens with a `[NEW TASK` tag (any case, any line, a fence does not hide it) or a `Kind:`
    header stands outside a fenced block. Feedback (`[QA FEEDBACK]`, `[RETEST]`, `[EVALUATE]`) without a `Kind:`
    header is not one and keeps the always-rules. Fail closed: a doubtful message is linted, and a waiver is logged."""
    folded = _fold(_strip_footer(text))
    return any(_TAG_LINE.match(line) for line in folded.split("\n")) or "kind" in header_fields(
        folded
    )


def is_fix_brief(text: str) -> bool:
    """Whether some `[NEW TASK ...]` tag line (after folding) names a fix: `fix`, `fixes`, `fix2`, `fix round`.
    A word that merely contains the letters after another letter (`prefix`) does not count."""
    folded = _fold(text)
    return any(
        (match := _TAG_TEXT.match(line)) is not None and _FIX_WORD.search(match[1]) is not None
        for line in folded.split("\n")
    )


def read_task_file(root: Path, relative: str) -> tuple[str | None, str | None]:
    """(text of the `Task file:` or None, problem or None). The path is resolved first and must stay inside `root`:
    an absolute path or a `..` walk to another checkout is refused, never read."""
    try:
        base = root.resolve()
        targets = [(spelling, (base / spelling).resolve()) for spelling in _spellings(relative)]
    except (OSError, ValueError, RuntimeError):
        return None, f"`Task file:` path {relative!r} cannot be resolved"
    # Every spelling must stay inside: the raw one (the file the OS names, a `\` being a filename character on
    # Linux, as before) and the folded one (the walk a Windows author means). A refusal of either stands.
    for spelling, target in targets:
        if not target.is_relative_to(base):
            return (
                None,
                f"`Task file:` {spelling!r} is outside the checkout {base.name}; only project files are read",
            )
    existing = [t for _spelling, t in targets if t.exists()]
    if any(not _same_object(existing[0], other) for other in existing[1:]):
        return (
            None,
            f"`Task file:` {relative!r} names two different files by its two spellings; refused",
        )
    return _read(existing[0] if existing else targets[0][1]), None


def _spellings(relative: str) -> list[str]:
    """The raw path, and the same path with every `\\` read as `/` when that differs: a backslash separates path
    parts on Windows only, so the brief gets one verdict on both systems."""
    folded = relative.replace("\\", "/")
    return [relative] if folded == relative else [relative, folded]


def _same_object(first: Path, second: Path) -> bool:
    try:
        return first == second or first.samefile(second)
    except OSError:
        return False


def task_file_findings(text: str, root: Path) -> tuple[str | None, list[Finding]]:
    """(text of the brief's `Task file:`, findings): an outside path is a finding (rule `task-file`), not a read."""
    row = header_fields(_strip_footer(text.replace("\r\n", "\n"))).get("task file")
    if not row:
        return None, []
    content, problem = read_task_file(root, row[1])
    return content, [Finding("task-file", row[0], problem)] if problem else []


def _line_of(text: str, offset: int) -> int:
    return text.count("\n", 0, offset) + 1


def _same_approach_task_path(approach: str, task: str) -> bool:
    # Explicit Windows path syntax selects its lexical rules on either host;
    # otherwise native path rules preserve POSIX case sensitivity.
    paths = (approach, task)
    windows = any(PureWindowsPath(path).drive or "\\" in path for path in paths)
    normalizer = ntpath if windows else os.path
    normalized_approach: str = normalizer.normcase(normalizer.normpath(approach))
    normalized_task: str = normalizer.normcase(normalizer.normpath(task))
    return normalized_approach == normalized_task


def _base_url_findings(body: str) -> list[Finding]:
    """Mistake #27: the variable is never "empty"; a brief that names it says `unset`."""
    findings: list[Finding] = []
    named = False
    for match in re.finditer(BASE_URL, body):
        named = True
        start, end = match.span()
        rest = body[end:].split("\n", 1)[0]
        before = body[:start].rsplit("\n", 1)[-1][-_BASE_BEFORE:]
        empty = (
            _BASE_ASSIGN_EMPTY.match(rest) is not None
            or _EMPTY_AFTER.match(rest) is not None
            or (_EMPTY_BEFORE.search(before) is not None and not _BASE_NEGATION.search(before))
        )
        if empty:
            message = f"{BASE_URL} is never empty: write `{BASE_URL}` unset (remove the variable)"
            findings.append(Finding("base-url-empty", _line_of(body, start), message))
    if named and not findings and not _BASE_UNSET.search(body):
        findings.append(
            Finding(
                "base-url-unset",
                1,
                f"the brief names {BASE_URL} but never writes `{BASE_URL}` unset "
                "(remove the variable, never set it to empty)",
            )
        )
    return findings


def _line_findings(body: str) -> list[Finding]:
    findings: list[Finding] = []
    for number, line in enumerate(body.split("\n"), start=1):
        if _GEMINI_ABS.search(line):
            message = "gemini script paths are relative to the repository (mistakes #12, #18)"
            findings.append(Finding("gemini-absolute-path", number, message))
        if _INLINE_PY.search(line):
            message = "multi-line inline Python is blocked: use a script file (mistake #14)"
            findings.append(Finding("inline-python", number, message))
    return findings


def _slice_ids(task_text: str) -> list[str]:
    """First-column ids of the first Markdown table whose first header cell starts with `Slice`."""
    ids: list[str] = []
    in_table = False
    for line in task_text.replace("\r\n", "\n").split("\n"):
        stripped = line.strip()
        if not stripped.startswith("|"):
            if in_table:
                break
            continue
        cells = [cell.strip() for cell in stripped.strip("|").split("|")]
        first = cells[0].strip("` *")
        if not in_table:
            in_table = first.lower().startswith("slice")
            continue
        token = re.match(r"[\w.-]+", first)
        if token and not re.fullmatch(r":?-{2,}:?", first):
            ids.append(token[0])
    return ids


def lint_message(
    text: str,
    *,
    full: bool,
    footer: str | None = None,
    task_file_text: str | None = None,
) -> list[Finding]:
    """All findings of one worker message; `full` adds the rules of a complete brief (see the module doc).

    `footer` is the text of .agents/policy/AGENT_BRIEF_FOOTER.md (None = unreadable, itself a finding of a full lint);
    `task_file_text` is the text of the brief's `Task file:` (None = no slice check)."""
    text = text.replace("\r\n", "\n")
    body = _strip_footer(text)
    findings = [
        Finding("git-write", n, f"worker Git write requested: {s}") for n, s in lint_brief(text)
    ]
    findings += _base_url_findings(body)
    findings += _line_findings(body)
    if full:
        findings += _brief_findings(text, body, footer, task_file_text)
    return sorted(findings, key=lambda f: (f.line, f.rule))


def _brief_findings(
    text: str, body: str, footer: str | None, task_file_text: str | None
) -> list[Finding]:
    findings: list[Finding] = []
    if footer is None or not footer.strip():
        message = (
            ".agents/policy/AGENT_BRIEF_FOOTER.md could not be read: the footer cannot be checked"
        )
        findings.append(Finding("footer", 1, message))
    elif _clean(footer) not in _clean(text):
        reference = _footer_ref_findings(text, footer)
        if reference is None:
            message = (
                "the brief carries neither .agents/policy/AGENT_BRIEF_FOOTER.md verbatim nor its reference "
                "block (`brief_lint.py --footer-ref`)"
            )
            findings.append(Finding("footer", 1, message))
        else:
            findings += reference
    header = header_fields(body)
    kind_row = header.get("kind")
    kind = kind_row[1].lower() if kind_row else ""
    if kind not in KINDS:
        shown = f"`{kind_row[1]}`" if kind_row else "missing"
        message = f"`Kind:` header {shown}; allowed: {', '.join(KINDS)}"
        findings.append(Finding("kind", kind_row[0] if kind_row else 1, message))
    findings += _lane_findings(header, kind)
    if kind == "feature" and not _RID.search(header.get("r-ids", (0, ""))[1]):
        message = "a feature brief needs an `R-IDs:` header line with at least one R-<n>"
        findings.append(Finding("r-ids", 1, message))
    if kind in SETS_KINDS and not any(_SETS_WAIVER.match(line) for line in body.split("\n")):
        missing = [label for label, pattern in _SET_PATTERNS.items() if not pattern.search(body)]
        if missing:
            message = (
                "name the class test sets (mistake #25) or add `Test sets: not applicable: "
                f"<reason>`; missing: {'; '.join(missing)}"
            )
            findings.append(Finding("test-sets", 1, message))
    if kind != "review" and is_fix_brief(body):
        absent = [
            label
            for label, key in (("`Root cause:`", "root cause"), ("`Class sweep:`", "class sweep"))
            if len(header.get(key, (0, ""))[1]) < _RCA_MIN_CHARS
        ]
        if absent:
            message = (
                f"a fix brief states {' and '.join(absent)} (at least {_RCA_MIN_CHARS} characters each): "
                "root cause and the audit of every sibling site come before any fix (decision 568)"
            )
            findings.append(Finding("root-cause", 1, message))
    approach = header.get("approach note", (0, ""))[1]
    task_file = header.get("task file", (0, ""))[1]
    skipped_scout = _APPROACH_NONE.match(approach) is not None
    if kind in APPROACH_KINDS and (
        len(approach) < _APPROACH_MIN_CHARS
        or (skipped_scout and (kind == "feature" or not _APPROACH_READ_FILE.search(approach)))
        or (not skipped_scout and task_file and _same_approach_task_path(approach, task_file))
    ):
        message = (
            "a feature brief needs an `Approach note:` path distinct from `Task file:`; a code brief may instead "
            "use `none: <reason>` naming the file read. "
            f"The value is at least {_APPROACH_MIN_CHARS} characters: the approach scout comes before the code "
            "(decision 582)"
        )
        findings.append(Finding("approach-note", 1, message))
    if kind == "run":
        needs = [
            label
            for label, pattern in (
                ("the one-job smoke", _SMOKE),
                ("`run_approval_gate.py check`", _GATE_CHECK),
                ("`gpu_preflight`", _PREFLIGHT),
            )
            if not pattern.search(body)
        ]
        if needs:
            message = f"a run brief names {', '.join(needs)} (mistakes #8, #9)"
            findings.append(Finding("run-gates", 1, message))
    if task_file_text is not None:
        absent = [
            ident
            for ident in _slice_ids(task_file_text)
            if not re.search(rf"(?<![\w.-]){re.escape(ident)}(?![\w-])", body)
        ]
        if absent:
            message = (
                f"slice ids of the task file missing from the brief: {', '.join(absent)} (#26)"
            )
            findings.append(Finding("slices", 1, message))
    return findings


def _lane_findings(header: dict[str, tuple[int, str]], kind: str) -> list[Finding]:
    """Decision 721 A: a declared lane names its kind and the two lines the PM's judgement rests on."""
    row = header.get("lane")
    if row is None:
        return []
    lane = row[1].lower()
    if lane not in LANES:
        return [Finding("lane", row[0], f"`Lane:` `{row[1]}` unknown; allowed: {', '.join(LANES)}")]
    problems: list[str] = []
    if kind != LANES[lane]:
        problems.append(f"lane `{lane}` is only for `Kind: {LANES[lane]}`")
    for label, key in (
        ("`Regression test:`", "regression test"),
        ("`Small-fix scope:`", "small-fix scope"),
    ):
        if len(header.get(key, (0, ""))[1]) < _LANE_MIN_CHARS:
            problems.append(
                f"lane `{lane}` needs a {label} line of at least {_LANE_MIN_CHARS} characters"
            )
    if not _APPROACH_READ_FILE.search(header.get("small-fix scope", (0, ""))[1]):
        problems.append("`Small-fix scope:` names the changed files and why the change qualifies")
    return [Finding("lane", row[0], problem) for problem in problems]


def _read(path: Path | None) -> str | None:
    if path is None:
        return None
    try:
        return path.read_text(encoding="utf-8-sig")
    except OSError:
        return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("briefs", nargs="*", type=Path)
    parser.add_argument(
        "--footer-ref",
        action="store_true",
        help="print the footer reference block (path, sha256, most-broken rules) for a brief and exit",
    )
    parser.add_argument(
        "--footer-digest",
        action="store_true",
        help="print the sha256 the footer reference quotes (cleaned footer text) and exit",
    )
    parser.add_argument(
        "--require-footer", action="store_true", help="also fail when the footer heading is absent"
    )
    parser.add_argument(
        "--brief",
        action="store_true",
        help="lint each file as a complete brief (Kind, footer, R-IDs, test sets, run gates, slices)",
    )
    parser.add_argument(
        "--footer",
        type=Path,
        default=Path(__file__).resolve().parents[2]
        / ".agents"
        / "policy"
        / "AGENT_BRIEF_FOOTER.md",
        help="footer file compared with --brief (default: .agents/policy/AGENT_BRIEF_FOOTER.md of this checkout)",
    )
    args = parser.parse_args(argv)
    if args.footer_ref or args.footer_digest:
        footer = _read(args.footer)
        if footer is None or not footer.strip():
            print(f"{args.footer}: footer unreadable", file=sys.stderr)
            return 1
        print(footer_digest(footer) if args.footer_digest else footer_reference(footer))
        return 0
    if not args.briefs:
        parser.error("name at least one brief, or pass --footer-ref")
    failed = False
    for path in args.briefs:
        text = path.read_text(encoding="utf-8-sig")
        task_text, extra = (
            task_file_findings(text, args.footer.parents[2]) if args.brief else (None, [])
        )
        findings = lint_message(
            text,
            full=args.brief,
            footer=_read(args.footer) if args.brief else None,
            task_file_text=task_text,
        )
        findings = sorted([*findings, *extra], key=lambda f: (f.line, f.rule))
        for finding in findings:
            print(f"{path}:{finding.line}: [{finding.rule}] {finding.message}")
            failed = True
        has_reference = _find_footer_ref(text.replace("\r\n", "\n").split("\n")) is not None
        if args.require_footer and FOOTER_HEADING not in text and not has_reference:
            print(f"{path}: footer missing")
            failed = True
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
