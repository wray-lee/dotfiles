"""Universal isolated runner for the blind-benchmark skill.

Reads blind-benchmark.json, normalizes and leak-audits prepared texts (main body, plus Methods in full scope)
(the audit runs on the exact text the reviewer will read), shuffles them into
paper-A.txt..paper-Z.txt inside a fresh neutral temp directory, runs isolated
headless reviewer(s) (--restricted --tools Read: no settings files, no CLAUDE.md,
no MCP, file access confined to the neutral directory), verifies each session
transcript fail-closed (every file read in full, nothing read outside the
neutral directory, no other tool used), archives the transcript to the output
directory, and removes the neutral directory and its CLI project directory.

Self-check without any API call: python -I run_blind.py --self-test
"""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
import random
import re
import secrets
import shutil
import string
import subprocess
import sys
import tempfile
import textwrap
import time
import uuid
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parent
CONFIG_PATH = SKILL_DIR / "blind-benchmark.json"
TOP_TIER_MODELS = ("opus", "fable", "astra")
REQUIRED_CLI_FLAGS = ("--restricted", "--tools", "--session-id", "--strict-mcp-config")

# CLAUDE* variables are stripped from the child env (messaging socket/token, child-session,
# notes dir, effort/model steering of the parent session); this one only locates the config dir.
KEEP_CLAUDE_VARS = {"CLAUDE_CONFIG_DIR"}

# Unicode whitespace that Pandoc/LaTeX emit but XML/PDF extractors usually do not
UNICODE_SPACES_RE = re.compile(r"[\u00A0\u2000-\u200B\u202F\u205F\u3000]")
LEADING_LABEL_RE = re.compile(r"^Paper\s+[A-Z]\s*\n+")
BROKEN_WORD_RE = re.compile(r"\b[a-z]{3,6}\s[a-z]{2}\b")
COMMON_SHORT_WORDS = {
    "al", "am", "an", "as", "at", "be", "by", "ci", "cm", "co", "db", "df",
    "do", "eg", "et", "go", "he", "hz", "id", "ie", "if", "in", "is", "it",
    "kg", "me", "ml", "mm", "ms", "mu", "my", "no", "of", "on", "or", "pi",
    "pm", "rt", "sd", "se", "so", "to", "up", "us", "vs", "we",
}
YEAR_DATE_RE = re.compile(
    r"\b(?:19|20)\d{2}\b(?!\s*(?:ms|s|hz|khz|trials?|cells?|animals?|subjects?|samples?|epochs?|steps?|tokens?|bytes?|kb|mb|gb|px|mm|cm|nm|um|kg|mg|ug|ml|ul|k|c)\b)",
    re.IGNORECASE,
)

# Shared by the blinding audit (draft_tag) and the hygiene gate (placeholder).
# The bare citation token [ref] is the normalized form, not a placeholder.
PLACEHOLDER_RE = re.compile(r"\[(?!ref\])(?:AUTHOR|TODO|FIXME|PENDING|TBD|INSERT|DATE|TEST|CITE|REF)\b[^\]]*\]",
                            re.IGNORECASE)
DOI_RE = re.compile(r"\b10\.\d{4,9}/[^\s]+", re.IGNORECASE)
URL_RE = re.compile(r"https?://\S+|www\.\S+", re.IGNORECASE)

DEFAULT_HARD_LEAK_PATTERNS = {
    "doi": DOI_RE,
    "url": URL_RE,
    "code_host": re.compile(r"\b(?:github\.com|gitlab\.com|zenodo\.org|figshare\.com|huggingface\.co)/\S+", re.IGNORECASE),
    "email": re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b"),
    "orcid": re.compile(r"\b\d{4}-\d{4}-\d{4}-\d{3}[\dX]\b"),
    "pmc_id": re.compile(r"\bPMC\d{5,}\b"),
    "arxiv_id": re.compile(r"\barXiv:\s*\d{4}\.\d{4,5}", re.IGNORECASE),
    "osf_id": re.compile(r"\bosf\.io/\w+", re.IGNORECASE),
    "preprint_server": re.compile(r"\b(?:bioRxiv|medRxiv|ChemRxiv|PsyArXiv|SSRN)\b", re.IGNORECASE),
    "draft_tag": PLACEHOLDER_RE,
    "venue_box": re.compile(r"\b(?:STAR\s+Methods|eLife\s+digest|In\s+Brief|Significance\s+Statement|Key\s+Resources\s+Table)\b", re.IGNORECASE),
    "latex_cmd": re.compile(r"\\(?:section|subsection|cite|ref|label|emph|textbf|begin|end|includegraphics)\b"),
    "xml_html_tag": re.compile(r"</?(?:sec|p|italic|bold|xref|fig|table-wrap|sup|sub|disp-formula)\b[^>]*>", re.IGNORECASE),
    # Drive letter with either slash (C:\ or D:/), macOS/Linux homes, WSL mounts
    "local_path": re.compile(r"(?:(?<!\w)[A-Za-z]:[\\/]|/Users/|/home/|/mnt/[a-z]/)\S+"),
}

SCOPES = ("main", "full")
METHODS_HEADING = "METHODS"

# Reviewer-facing description of what each file holds, per scope
SCOPE_NOTES = {
    "main": (
        "Each file contains only the main text (abstract, introduction, main results, discussion). "
        "For every paper alike, the methods/appendices, references, figures, figure legends, tables, "
        "supplementary material, author information, and venue formatting were removed, and every citation "
        "is shown as [ref]. Judge each paper on its text alone; do not penalize the missing figures or methods, "
        "which are absent for all {n_papers}, and do not try to identify the papers or search for them."
    ),
    "full": (
        "Each file contains the main text (abstract, introduction, main results, discussion) followed by the "
        "full methods under one plain METHODS heading. For every paper alike, the references, figures, figure "
        "legends, tables, supplementary material, author information, availability statements, and venue "
        "formatting were removed, and every citation is shown as [ref]. Judge each paper on its text, methods "
        "included; do not penalize the missing figures, which are absent for all {n_papers}, and do not try to "
        "identify the papers or search for them."
    ),
}
SCOPE_DIMENSIONS = {
    "main": "five dimensions: (a) importance and framing of the question; (b) strength of evidence and "
            "methodological/analytical rigor; (c) storyline and readability; (d) restraint of conclusions "
            "(claims proportionate to evidence); (e) naturalness and clarity of the language",
    "full": "six dimensions: (a) importance and framing of the question; (b) strength of evidence and "
            "methodological/analytical rigor; (c) storyline and readability; (d) restraint of conclusions "
            "(claims proportionate to evidence); (e) naturalness and clarity of the language; (f) the methods "
            "section itself: completeness for replication, concision, and consistency with the main text",
}

PROMPT_TEMPLATE = """You are a senior {discipline} reviewer who regularly reviews for {venue_tier}.

The current directory holds {n_papers} manuscripts, {file_range}. {scope_note}

Read all {n_papers} files in full, then write a comparative review in {review_language} with these parts:

1. Overall ranking, best to worst, with one or two sentences of justification for each position.
2. A comparison table scoring each paper from 1 to 10 on {dimensions}. Add one line explaining the scores in each dimension.
3. For each paper: its two or three main strengths, its two or three main weaknesses, and the three to five core objections you would raise as a reviewer, each specific enough for the authors to act on.
4. Which papers read as ready for a venue of this tier, which would need major revision or rejection, and why.

Be candid and specific, quote short phrases where useful, and keep the whole review under {max_words} words.
"""


def load_config(path: Path = CONFIG_PATH) -> dict:
    cfg = json.loads(path.read_text(encoding="utf-8"))
    for key in ("reviewer", "runner"):
        if key not in cfg:
            raise ValueError(f"Missing required top-level key '{key}' in {path}")
    return cfg


def normalize_text(raw: str) -> str:
    text = raw.replace("\r\n", "\n").replace("\r", "\n")
    text = UNICODE_SPACES_RE.sub(" ", text)
    text = (
        text.replace("\u201c", '"')
        .replace("\u201d", '"')
        .replace("\u2018", "'")
        .replace("\u2019", "'")
    )
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in text.split("\n")]
    out: list[str] = []
    blank = False
    for ln in lines:
        if not ln:
            if out and not blank:
                out.append("")
            blank = True
        else:
            out.append(ln)
            blank = False
    while out and not out[-1]:
        out.pop()
    result = "\n".join(out) + "\n"
    return LEADING_LABEL_RE.sub("", result)


def is_heading(line: str) -> bool:
    s = line.strip()
    return s.startswith("#") or (s.isupper() and len(s.split()) <= 4)


def wrap_paragraphs(text: str, width: int = 0) -> str:
    """Re-flow each prose block to `width` columns; heading lines always stay on their own line.

    width <= 0 returns the text unchanged: Read loads long lines whole, and full reads are
    proven from the transcript line counts instead.
    """
    if width <= 0:
        return text
    out: list[str] = []

    def flush(prose: list[str]) -> None:
        if prose:
            out.append(textwrap.fill(" ".join(prose), width=width, break_long_words=False, break_on_hyphens=False))
            prose.clear()

    for blk in text.strip().split("\n\n"):
        prose: list[str] = []
        for ln in blk.split("\n"):
            s = ln.strip()
            if not s:
                continue
            if is_heading(s):
                flush(prose)
                out.append(s)
            else:
                prose.append(s)
        flush(prose)
    return "\n\n".join(out) + "\n"


def prepare_text(raw: str, width: int) -> str:
    """The exact text the reviewer reads; the leak audit runs on this, never on an earlier form."""
    return wrap_paragraphs(normalize_text(raw), width)


def compile_forbid_pattern(term: str, case_sensitive: bool) -> re.Pattern[str]:
    # Any whitespace run (including a line break) may separate the words of a multi-word term
    esc = r"\s+".join(re.escape(part) for part in term.split())
    prefix = r"\b" if re.match(r"^\w", term) else ""
    suffix = r"\b" if re.search(r"\w$", term) else ""
    flags = 0 if case_sensitive else re.IGNORECASE
    return re.compile(f"{prefix}{esc}{suffix}", flags)


TOP_HEADINGS = {"ABSTRACT", "INTRODUCTION", "RESULTS", "MAIN", "DISCUSSION", METHODS_HEADING}


def methods_check(text: str) -> tuple[int | None, list[str]]:
    """(word count of the METHODS section, layout problems); count is None without a METHODS line.

    The section runs from the METHODS line to the next top heading; full scope needs exactly
    one non-empty METHODS section placed last.
    """
    lines = text.split("\n")
    idx = [i for i, ln in enumerate(lines) if ln == METHODS_HEADING]
    if not idx:
        return None, []
    problems = [] if len(idx) == 1 else [f"{len(idx)} '{METHODS_HEADING}' lines"]
    after = lines[idx[0] + 1:]
    nxt = next((i for i, ln in enumerate(after) if ln in TOP_HEADINGS), None)
    if nxt is not None:
        problems.append(f"top heading '{after[nxt]}' after '{METHODS_HEADING}' (Methods must come last)")
        after = after[:nxt]
    words = len(re.findall(r"\b\w+\b", "\n".join(after)))
    if words == 0:
        problems.append(f"'{METHODS_HEADING}' section is empty")
    return words, problems


# Draft artifacts no reader should see; scanned on the target's own reader-facing text
# (main, Methods and Supplement), separately from the blinding audit.
HYGIENE_PATTERNS = {
    "placeholder": PLACEHOLDER_RE,
    "bare_marker": re.compile(r"\b(?:TODO|FIXME|TBD|XXX)\b"),
    # Hex ids of 7+ chars with a digit and a letter: commit ids, hashes, truncated hashes.
    # Scanned with URLs and DOIs blanked out (their fragments look hex); e-locators (e1001863) excluded.
    "hex_id": re.compile(r"\b(?!e\d+\b)(?=[0-9a-f]*\d)(?=[0-9a-f]*[a-f])[0-9a-f]{7,64}\b"),
    "local_path": DEFAULT_HARD_LEAK_PATTERNS["local_path"],
    "internal_note": re.compile(r"^\s*(?:#+\s*)?(?:placeholders?|notes? to (?:self|authors?)|internal notes?)\s*:?\s*$",
                                re.IGNORECASE | re.MULTILINE),
}


# DOIs and URLs, including PDF text that breaks them across one line ("10.1\n007/bf0194", "https:\n//...");
# masking may also swallow the first token of the next line, which only matters for hex_id.
HEX_MASK_RE = re.compile(r"\b10\.\d+(?:\n\d+)?/\S+(?:\n\S+)?|https?:\n?//\S+(?:\n\S+)?|www\.\S+(?:\n\S+)?",
                         re.IGNORECASE)


def hygiene_scan(text: str) -> dict[str, list[str]]:
    """Every hit (no cap) as 'line: match'."""
    # Blanks of the same length that keep every newline, so offsets and line numbers stay true
    masked = HEX_MASK_RE.sub(lambda m: re.sub(r"[^\n]", " ", m.group(0)), text)
    hits: dict[str, list[str]] = {}
    for name, pat in HYGIENE_PATTERNS.items():
        src = masked if name == "hex_id" else text
        found = [f"{src.count(chr(10), 0, m.start()) + 1}: {m.group(0).strip()[:80]}" for m in pat.finditer(src)]
        if found:
            hits[name] = found
    return hits


def audit_text(
    text: str,
    forbid_terms: list[str],
    forbid_exact: list[str],
    check_years: bool = True,
    scope: str = "main",
) -> dict:
    hard_hits: dict[str, list[str]] = {}
    # Every file must match the scope, or the one odd file stands out
    m_words, m_problems = methods_check(text)
    if scope == "full" and m_words is None:
        hard_hits["missing_methods_heading"] = [f"no line '{METHODS_HEADING}' (full scope needs one)"]
    if scope == "full" and m_problems:
        hard_hits["methods_layout"] = m_problems
    if scope == "main" and m_words is not None:
        hard_hits["methods_in_main_scope"] = [f"line '{METHODS_HEADING}' present (main scope strips Methods)"]
    for name, pat in DEFAULT_HARD_LEAK_PATTERNS.items():
        matches = pat.findall(text)
        if matches:
            hard_hits[name] = matches[:5]
    for terms, case_sensitive, tag in ((forbid_terms, False, "forbid"), (forbid_exact, True, "forbid_exact")):
        for term in terms:
            t = term.strip()
            if not t:
                continue
            matches = compile_forbid_pattern(t, case_sensitive=case_sensitive).findall(text)
            if matches:
                hard_hits[f"{tag}:{t}"] = matches[:5]

    warnings: dict[str, list[str]] = {}
    if check_years:
        years = YEAR_DATE_RE.findall(text)
        if years:
            warnings["possible_dates"] = years[:8]

    broken = []
    for m in BROKEN_WORD_RE.finditer(text):
        pair = m.group(0)
        parts = pair.split()
        if len(parts) == 2 and parts[1] not in COMMON_SHORT_WORDS:
            broken.append(pair)
    if broken:
        warnings["possible_broken_words"] = broken[:8]

    paras = [p for p in text.split("\n\n") if p.strip()]
    words = len(re.findall(r"\b\w+\b", text))
    refs = len(re.findall(r"\[ref\]", text))
    max_para_chars = max((len(p) for p in paras), default=0)

    return {
        "words": words,
        "methods_words": m_words,
        "refs": refs,
        "paragraphs": len(paras),
        "max_para_chars": max_para_chars,
        "hard_hits": hard_hits,
        "warnings": warnings,
    }


def check_ancestor_instructions(neutral_dir: Path) -> list[str]:
    found: list[str] = []
    cur = neutral_dir.resolve()
    home = Path.home().resolve()
    for parent in (cur, *cur.parents):
        for fname in ("CLAUDE.md", "AGENTS.md", ".claude"):
            candidate = parent / fname
            if candidate.exists():
                if fname == ".claude" and parent == home:
                    continue
                found.append(str(candidate))
    return found


def git_repo_root(path: Path) -> Path | None:
    p = path.resolve()
    for parent in (p, *p.parents):
        if (parent / ".git").exists():
            return parent
    return None


def claude_config_dir() -> Path:
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")


def encode_claude_project_dir(path: Path) -> str:
    # Verified against the CLI's own project dirs for Windows paths with ':', '\\', '.', '_' (CLI 2.1.341)
    s = str(path.resolve())
    return re.sub(r"[:\\/._\s]", "-", s)


def same_dir(a: Path, b: Path) -> bool:
    return os.path.normcase(os.path.realpath(a)) == os.path.normcase(os.path.realpath(b))


def spans_cover(total: int, spans: list[tuple[int, int]]) -> bool:
    """True when the union of inclusive 1-based line spans covers lines 1..total."""
    if total <= 0:
        return bool(spans)
    reach = 0
    for start, end in sorted(spans):
        if start > reach + 1:
            return False
        reach = max(reach, end)
    return reach >= total


def inspect_claude_transcript(
    transcript: Path, neutral_dir: Path, expected_files: list[str], requested_model: str
) -> dict:
    """Fail-closed blinding check: verified is True only when the transcript exists and parses."""
    result: dict = {"transcript": str(transcript), "verified": False}
    if not transcript.exists():
        result["note"] = "Transcript not found; blinding cannot be verified."
        return result

    expected = set(expected_files)
    models: set[str] = set()
    reads: list[str] = []
    unexpected: list[str] = []
    other_tools: list[str] = []
    coverage: dict[str, list] = {}  # file name -> [totalLines, [(start, end), ...]]

    for line in transcript.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(obj, dict):
            continue
        msg = obj.get("message") or {}
        if isinstance(msg, dict):
            if msg.get("model"):
                models.add(str(msg["model"]))
            content = msg.get("content")
            if isinstance(content, list):
                for block in content:
                    if not (isinstance(block, dict) and block.get("type") == "tool_use"):
                        continue
                    name = str(block.get("name", ""))
                    if name != "Read":
                        other_tools.append(name)
                        continue
                    fp = str((block.get("input") or {}).get("file_path", ""))
                    reads.append(fp)
                    p = Path(fp)
                    if not fp or not same_dir(p.parent, neutral_dir) or p.name not in expected:
                        unexpected.append(fp)
        tur = obj.get("toolUseResult")
        f = tur.get("file") if isinstance(tur, dict) else None
        if isinstance(f, dict):
            fp = str(f.get("filePath", ""))
            p = Path(fp)
            if fp and same_dir(p.parent, neutral_dir) and p.name in expected:
                entry = coverage.setdefault(p.name, [0, []])
                entry[0] = max(entry[0], int(f.get("totalLines") or 0))
                start, n = int(f.get("startLine") or 1), int(f.get("numLines") or 0)
                if n > 0:
                    entry[1].append((start, start + n - 1))

    incomplete = sorted(
        name for name in expected if name not in coverage or not spans_cover(coverage[name][0], coverage[name][1])
    )
    result.update(
        {
            "verified": True,
            "models": sorted(models),
            "reads": reads,
            "unexpected_reads": unexpected,
            "incomplete_reads": incomplete,
            "other_tools": other_tools,
            "lines_read": {k: {"total": v[0], "spans": sorted(v[1])} for k, v in sorted(coverage.items())},
        }
    )
    if requested_model and not any(requested_model.lower() in m.lower() for m in models):
        # Gateways may map aliases to other model ids; record, do not fail.
        result["model_note"] = f"requested '{requested_model}', transcript shows {sorted(models)}"
    return result


def build_cli_command(cfg: dict, model: str, effort: str, session_id: str) -> list[str]:
    r = cfg["runner"]
    cli = r.get("cli", "claude")
    cmd = [shutil.which(cli) or cli, "-p", "--model", model, "--effort", effort, "--session-id", session_id]
    if r.get("restricted", True):
        cmd.append("--restricted")
    cmd.extend(["--tools", ",".join(r.get("tools") or ["Read"])])
    if r.get("strictMcpConfig", True):
        cmd.append("--strict-mcp-config")
    if r.get("disableAllHooks", True):
        cmd.extend(["--settings", json.dumps({"disableAllHooks": True})])
    if r.get("disableSlashCommands", True):
        cmd.append("--disable-slash-commands")
    return cmd


def clean_child_env() -> dict[str, str]:
    """Parent env plus the user settings' env block, minus every CLAUDE* variable and ANTHROPIC_MODEL.

    --restricted ignores settings files, so gateway auth that lives only in settings.json must be
    passed through the environment (never on the command line, which is logged). The merge happens
    before stripping so settings cannot re-inject session or model variables.
    """
    env = dict(os.environ)
    try:
        settings = json.loads((claude_config_dir() / "settings.json").read_text(encoding="utf-8"))
        for k, v in (settings.get("env") or {}).items():
            env.setdefault(str(k), str(v))
    except (OSError, ValueError, AttributeError):
        pass
    env = {
        k: v
        for k, v in env.items()
        if k in KEEP_CLAUDE_VARS or not (k.startswith("CLAUDE") or k == "ANTHROPIC_MODEL")
    }
    env["PYTHONIOENCODING"] = "utf-8"
    return env


def check_config_mode(cfg: dict, config_path: Path) -> int:
    cli = cfg["runner"].get("cli", "claude")
    cli_path = shutil.which(cli)
    missing_flags: list[str] = list(REQUIRED_CLI_FLAGS)
    if cli_path:
        try:
            help_text = subprocess.run(
                [cli_path, "--help"], capture_output=True, text=True, encoding="utf-8", timeout=60
            ).stdout
            missing_flags = [f for f in REQUIRED_CLI_FLAGS if f not in help_text]
        except (OSError, subprocess.SubprocessError):
            pass
    tmp_base = Path(tempfile.gettempdir())
    ancestors = check_ancestor_instructions(tmp_base)
    model = str(cfg["reviewer"].get("model", ""))
    max_conc = int(cfg["reviewer"].get("maxConcurrent", 3))
    warnings = []
    if any(k in model.lower() for k in TOP_TIER_MODELS) and max_conc > 3:
        warnings.append(f"top-tier model '{model}' has maxConcurrent={max_conc} > 3")
    scope = cfg.get("scope", "main")
    summary = {
        "config_path": str(config_path),
        "scope": scope,
        "reviewer": cfg["reviewer"],
        "collector": cfg.get("collector"),
        "comparators": cfg.get("comparators"),
        "cli": cli,
        "cli_found": cli_path,
        "cli_missing_flags": missing_flags,
        "claude_config_dir": str(claude_config_dir()),
        "temp_dir": str(tmp_base),
        "ancestor_instruction_files": ancestors,
        "warnings": warnings,
        "ok": bool(cli_path) and not missing_flags and not ancestors and scope in SCOPES,
    }
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return 0 if summary["ok"] else 1


def execute_single_run(
    run_idx: int,
    count: int,
    run_seed: int,
    entries: list[tuple[str, Path]],
    letters: list[str],
    prepared_texts: dict[str, str],
    audit_report: dict[str, dict],
    out_dir: Path,
    prompt: str,
    model: str,
    effort: str,
    cfg: dict,
    keep_neutral: bool,
) -> dict:
    rng = random.Random(run_seed)
    shuffled = list(entries)
    rng.shuffle(shuffled)

    timeout_s = int(cfg["runner"].get("timeoutSeconds", 900))
    session_id = str(uuid.uuid4())
    cmd = build_cli_command(cfg, model, effort, session_id)
    neutral_dir = Path(tempfile.mkdtemp(prefix=f"blindrev-r{run_idx}-"))
    project_dir = claude_config_dir() / "projects" / encode_claude_project_dir(neutral_dir)
    transcript = project_dir / f"{session_id}.jsonl"
    suffix = "" if count == 1 else f"-r{run_idx}"
    archived = out_dir / "transcripts" / f"review{suffix}-{session_id}.jsonl"
    try:
        ancestors = check_ancestor_instructions(neutral_dir)
        if ancestors:
            raise RuntimeError(f"Ancestor instruction files found above {neutral_dir}: {ancestors}")

        blind_map: dict[str, dict] = {}
        expected_files: list[str] = []
        blind_copy_dir = out_dir / f"blind-inputs{suffix}"
        blind_copy_dir.mkdir(parents=True, exist_ok=True)

        for letter, (role, src_path) in zip(letters, shuffled):
            fname = f"paper-{letter}.txt"
            expected_files.append(fname)
            content = f"Paper {letter}\n\n{prepared_texts[role]}"
            (neutral_dir / fname).write_text(content, encoding="utf-8")
            (blind_copy_dir / fname).write_text(content, encoding="utf-8")
            blind_map[f"Paper {letter}"] = {
                "role": role,
                "source": str(src_path),
                "words": audit_report[role]["words"],
                "refs": audit_report[role]["refs"],
                "max_line_chars": max((len(ln) for ln in content.splitlines()), default=0),
            }

        key_name = f"blind-key{suffix}.json"
        (out_dir / key_name).write_text(
            json.dumps({"seed": run_seed, "map": blind_map}, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )

        started_at = time.time()
        timed_out = False
        try:
            proc = subprocess.run(
                cmd,
                input=prompt,
                text=True,
                encoding="utf-8",
                capture_output=True,
                cwd=str(neutral_dir),
                env=clean_child_env(),
                timeout=timeout_s,
            )
            exit_code = proc.returncode
            stdout_text = proc.stdout or ""
            stderr_text = proc.stderr or ""
        except subprocess.TimeoutExpired as exc:
            timed_out = True
            exit_code = 124
            stdout_text = exc.stdout.decode("utf-8", errors="replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
            stderr_text = f"TIMEOUT after {timeout_s}s\n" + (
                exc.stderr.decode("utf-8", errors="replace") if isinstance(exc.stderr, bytes) else (exc.stderr or "")
            )
        elapsed = round(time.time() - started_at, 1)

        raw_name = f"blind-review-raw{suffix}.md"
        log_name = f"review-run{suffix}.log"
        (out_dir / raw_name).write_text(stdout_text, encoding="utf-8")
        (out_dir / log_name).write_text(
            f"cmd: {' '.join(cmd)}\ncwd: {neutral_dir}\nelapsed_s: {elapsed}\nexit: {exit_code}\n\n--- STDERR ---\n{stderr_text}",
            encoding="utf-8",
        )

        if cfg["runner"].get("cli", "claude") == "claude":
            transcript_info = inspect_claude_transcript(transcript, neutral_dir, expected_files, model)
        else:
            transcript_info = {"verified": False, "note": "Non-claude CLI: transcript check not implemented."}
        if transcript.exists():
            archived.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(transcript, archived)
            transcript_info["archived"] = str(archived)

        blinding_ok = (
            bool(transcript_info.get("verified"))
            and not transcript_info.get("unexpected_reads")
            and not transcript_info.get("incomplete_reads")
            and not transcript_info.get("other_tools")
        )
        verified_ok = (exit_code == 0) and (not timed_out) and bool(stdout_text.strip()) and blinding_ok

        return {
            "run": run_idx,
            "seed": run_seed,
            "session_id": session_id,
            "model_requested": model,
            "effort_requested": effort,
            "exit_code": exit_code,
            "timed_out": timed_out,
            "output_chars": len(stdout_text.strip()),
            "elapsed_s": elapsed,
            "verified_ok": verified_ok,
            "raw_review": str(out_dir / raw_name),
            "blind_key": str(out_dir / key_name),
            "neutral_dir_kept": str(neutral_dir) if keep_neutral else None,
            "transcript": transcript_info,
        }
    finally:
        if not keep_neutral:
            shutil.rmtree(neutral_dir, ignore_errors=True)
            # The CLI project dir holds full manuscript text; the transcript was archived to out_dir above.
            shutil.rmtree(project_dir, ignore_errors=True)


def self_test() -> int:
    """Offline checks of the text and transcript logic (no CLI or API call)."""
    # Headings never merge into prose, even without a blank line
    w = wrap_paragraphs("RESULTS\nWe found a thing\nthat continues.\n\n## Sub head\nMore text.", width=40)
    assert w.split("\n\n")[:2] == ["RESULTS", "We found a thing that continues."], w
    assert "## Sub head" in w.split("\n\n"), w
    assert wrap_paragraphs("A\nB\n", 0) == "A\nB\n"
    # A multi-word forbidden term split by a soft line break is still caught
    hits = audit_text("Published in Current\nBiology last year.", ["Current Biology"], [])["hard_hits"]
    assert "forbid:Current Biology" in hits, hits
    assert "local_path" in audit_text("see D:/Projects/x/draft.tex", [], [])["hard_hits"]
    assert "local_path" not in audit_text("see https://example.org/a", [], [])["hard_hits"]
    # Full scope needs exactly one non-empty METHODS section, placed last
    full = prepare_text("RESULTS\nWe found it.\n\nMETHODS\n## Animals\nTwenty crickets were used.", 0)
    assert methods_check(full) == (5, []) and not audit_text(full, [], [], scope="full")["hard_hits"], full
    assert "missing_methods_heading" in audit_text("RESULTS\nx.", [], [], scope="full")["hard_hits"]
    assert "methods_in_main_scope" in audit_text(full, [], [], scope="main")["hard_hits"]
    empty = audit_text("RESULTS\nx.\n\nMETHODS", [], [], scope="full")
    assert empty["methods_words"] == 0 and "methods_layout" in empty["hard_hits"], empty
    early = "RESULTS\nx.\n\nMETHODS\nTwo words.\n\nDISCUSSION\nMany more words follow here."
    assert methods_check(early)[0] == 2 and "methods_layout" in audit_text(early, [], [], scope="full")["hard_hits"]
    assert "methods_layout" in audit_text(full + "\nMETHODS\nagain\n", [], [], scope="full")["hard_hits"]
    assert "STAR Methods" in str(audit_text("See STAR Methods.", [], [])["hard_hits"])
    # Audit and hygiene share one placeholder rule
    assert "draft_tag" in audit_text("as shown [TEST: value] here", [], [])["hard_hits"]
    assert "draft_tag" not in audit_text("as shown [ref] and [REF] here", [], [])["hard_hits"]
    assert {"draft_tag"} <= set(audit_text("see [REF: Smith] and [date]", [], [])["hard_hits"])
    for sc in SCOPES:
        p = PROMPT_TEMPLATE.format(discipline="d", venue_tier="v", n_papers=3, file_range="r",
                                   scope_note=SCOPE_NOTES[sc].format(n_papers=3), dimensions=SCOPE_DIMENSIONS[sc],
                                   review_language="English", max_words=10)
        assert ("METHODS heading" in p) == (sc == "full") and "{" not in p, p
    # Hygiene catches draft artifacts and leaves ordinary prose alone
    h = hygiene_scan("x [TEST: fill] y\ncode at commit 363c446\nsha 5030654b9e1f\nPlaceholders\nTODO later")
    assert {"placeholder", "hex_id", "internal_note", "bare_marker"} <= set(h), h
    assert hygiene_scan("We tested 20 animals at 42.3 ms; effects faded by day 12.") == {}, "false positive"
    # Every hit is reported (no cap); DOI/URL fragments are not hex ids; line numbers survive the masking
    assert len(hygiene_scan("[AUTHOR: x]\n" * 25)["placeholder"]) == 25
    refs = ("Ref https://doi.org/10.1007/bf01940534 and 10.1016/j.cub.2019.214a047.\ncommit 363c446\n"
            "Exp, 1988. doi: 10.1\n007/bf01940534.\nChem, 1964. doi: 10.1021/ac60\n214a047.\n"
            "PLoS Biol, 12(5):\ne1001863, 2014. https:\n//example.org/a1b2c3d4e5\nsha 5030654b9e1f")
    assert hygiene_scan(refs) == {"hex_id": ["2: 363c446", "10: 5030654b9e1f"]}, hygiene_scan(refs)
    # Line-span coverage
    assert spans_cover(10, [(1, 10)]) and spans_cover(10, [(6, 10), (1, 5)])
    assert not spans_cover(10, [(1, 4), (6, 10)]) and not spans_cover(10, [])
    # Transcript inspection is fail-closed and path-aware
    with tempfile.TemporaryDirectory() as td:
        nd = Path(td) / "neutral"
        nd.mkdir()
        (nd / "paper-A.txt").write_text("x\n", encoding="utf-8")
        outside = Path(td) / "paper-A.txt"
        tr = Path(td) / "t.jsonl"

        def rows(*objs):
            tr.write_text("\n".join(json.dumps(o) for o in objs), encoding="utf-8")

        def use(name, fp):
            return {"message": {"model": "m-1", "content": [{"type": "tool_use", "name": name, "input": {"file_path": str(fp)}}]}}

        def res(fp, start, n, total):
            return {"toolUseResult": {"file": {"filePath": str(fp), "startLine": start, "numLines": n, "totalLines": total}}}

        assert inspect_claude_transcript(Path(td) / "missing.jsonl", nd, ["paper-A.txt"], "m")["verified"] is False
        rows(use("Read", nd / "paper-A.txt"), res(nd / "paper-A.txt", 1, 1, 1))
        ok = inspect_claude_transcript(tr, nd, ["paper-A.txt"], "m")
        assert ok["verified"] and not ok["unexpected_reads"] and not ok["incomplete_reads"] and not ok["other_tools"], ok
        rows(use("Read", outside), res(outside, 1, 1, 1))  # same file name, other directory
        bad = inspect_claude_transcript(tr, nd, ["paper-A.txt"], "m")
        assert bad["unexpected_reads"] and bad["incomplete_reads"] == ["paper-A.txt"], bad
        rows(use("Glob", nd), use("Read", nd / "paper-A.txt"), res(nd / "paper-A.txt", 1, 1, 2))
        part = inspect_claude_transcript(tr, nd, ["paper-A.txt"], "m")
        assert part["other_tools"] == ["Glob"] and part["incomplete_reads"] == ["paper-A.txt"], part
    # Child env drops every CLAUDE* variable except the config-dir locator
    os.environ["CLAUDE_CODE_MESSAGING_TOKEN"] = "x"
    try:
        env = clean_child_env()
        assert "CLAUDE_CODE_MESSAGING_TOKEN" not in env and "ANTHROPIC_MODEL" not in env
        assert not [k for k in env if k.startswith("CLAUDE") and k not in KEEP_CLAUDE_VARS]
    finally:
        os.environ.pop("CLAUDE_CODE_MESSAGING_TOKEN", None)
    print("self-test ok")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Run isolated blind-benchmark peer review.")
    ap.add_argument("--config", type=Path, default=CONFIG_PATH)
    ap.add_argument("--check-config", action="store_true", help="Validate config, CLI flags, and neutral temp path.")
    ap.add_argument("--self-test", action="store_true", help="Offline checks of text and transcript logic.")
    ap.add_argument("--audit-only", type=Path, help="Normalize & leak-audit all .txt files in this directory.")
    ap.add_argument("--target", type=Path, help="Prepared .txt for the target manuscript.")
    ap.add_argument("--comparators", type=Path, nargs="+", help="Prepared .txt files for comparators.")
    ap.add_argument("--out-dir", type=Path, help="Output directory for blind-key, raw reviews, transcripts, and logs.")
    ap.add_argument("--discipline", default="scientific research", help="Field label for reviewer persona.")
    ap.add_argument("--venue-tier", default="leading peer-reviewed journals in this field", help="Target venue tier.")
    ap.add_argument("--forbid", action="append", default=[], help="Case-insensitive word-bounded forbidden string; repeat per term.")
    ap.add_argument("--forbid-exact", action="append", default=[], help="Case-sensitive word-bounded forbidden string; repeat per term.")
    ap.add_argument("--seed", type=int, default=None, help="Base random seed (default: fresh cryptographic seed).")
    ap.add_argument("--model", help="Override reviewer.model from blind-benchmark.json.")
    ap.add_argument("--effort", help="Override reviewer.effort from blind-benchmark.json.")
    ap.add_argument("--count", type=int, help="Override reviewer.count from blind-benchmark.json.")
    ap.add_argument("--review-language", help="Override reviewer.reviewLanguage from blind-benchmark.json.")
    ap.add_argument("--no-year-check", action="store_true", help="Skip year/date warning check.")
    ap.add_argument("--allow-leaks", action="store_true", help="Do not fail closed on hard leak hits (not recommended).")
    ap.add_argument("--keep-neutral", action="store_true", help="Keep neutral temp dir and CLI project dir after run for audit.")
    ap.add_argument("--scope", choices=SCOPES, help="main = main text only; full = main text + METHODS (default: config 'scope').")
    ap.add_argument("--hygiene", type=Path, nargs="+",
                    help="Scan the target's reader-facing text files (main, Methods, Supplement) for draft artifacts; exit 1 on any hit.")
    args = ap.parse_args()

    if args.self_test:
        return self_test()
    if args.hygiene:
        report = {str(f): hygiene_scan(f.read_text(encoding="utf-8", errors="replace")) for f in args.hygiene}
        print(json.dumps(report, indent=2, ensure_ascii=False))
        return 1 if any(report.values()) else 0
    cfg = load_config(args.config)
    if args.check_config:
        return check_config_mode(cfg, args.config)
    scope = args.scope or cfg.get("scope", "main")
    if scope not in SCOPES:
        raise ValueError(f"scope must be one of {SCOPES}, got {scope!r}")

    forbid_terms = [t.strip() for t in args.forbid if t.strip()]
    forbid_exact = [t.strip() for t in args.forbid_exact if t.strip()]
    wrap_width = int(cfg["runner"].get("wrapWidth", 0))

    if args.audit_only:
        files = sorted(args.audit_only.glob("*.txt"))
        if not files:
            print(f"No .txt files in {args.audit_only}", file=sys.stderr)
            return 2
        report = {}
        any_hard = False
        for f in files:
            res = audit_text(prepare_text(f.read_text(encoding="utf-8"), wrap_width), forbid_terms, forbid_exact,
                             check_years=not args.no_year_check, scope=scope)
            report[f.name] = res
            any_hard = any_hard or bool(res["hard_hits"])
        print(json.dumps(report, indent=2, ensure_ascii=False))
        return 1 if (any_hard and not args.allow_leaks) else 0

    if not args.target or not args.comparators or not args.out_dir:
        ap.error("--target, --comparators, and --out-dir are required unless using --check-config, --self-test, --audit-only or --hygiene.")

    entries = [("TARGET", args.target)] + [(f"COMP_{i+1}", p) for i, p in enumerate(args.comparators)]
    if len(entries) > 26:
        raise ValueError("At most 26 manuscripts are supported (A-Z).")

    args.out_dir.mkdir(parents=True, exist_ok=True)
    run_warnings: list[str] = []
    repo = git_repo_root(args.out_dir)
    if repo is not None:
        run_warnings.append(f"out-dir is inside git repo {repo}; blind-key and transcripts will sit in that worktree")
        print("WARNING: " + run_warnings[-1], file=sys.stderr)

    prepared_texts: dict[str, str] = {}
    audit_report: dict[str, dict] = {}
    any_hard = False
    for role, path in entries:
        prepared = prepare_text(path.read_text(encoding="utf-8"), wrap_width)
        aud = audit_text(prepared, forbid_terms, forbid_exact, check_years=not args.no_year_check, scope=scope)
        prepared_texts[role] = prepared
        audit_report[role] = {"source": str(path), **aud}
        any_hard = any_hard or bool(aud["hard_hits"])

    if scope == "full":
        # A Methods section far longer or shorter than every comparator's can identify the target
        comp = [audit_report[r]["methods_words"] for r, _ in entries[1:] if audit_report[r]["methods_words"] is not None]
        tgt = audit_report["TARGET"]["methods_words"]
        if comp and tgt is not None and not (0.5 * min(comp) <= tgt <= 1.5 * max(comp)):
            run_warnings.append(f"methods length asymmetry: target {tgt} words vs comparators {min(comp)}-{max(comp)}; "
                                "length alone may identify the target")
            print("WARNING: " + run_warnings[-1], file=sys.stderr)

    (args.out_dir / "leak-audit.json").write_text(
        json.dumps(audit_report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    if any_hard and not args.allow_leaks:
        print("ABORTED: hard blinding leak hits detected. Inspect leak-audit.json.", file=sys.stderr)
        return 1

    model = args.model or cfg["reviewer"]["model"]
    effort = args.effort or cfg["reviewer"]["effort"]
    count = args.count or int(cfg["reviewer"].get("count", 1))
    max_words = int(cfg["reviewer"].get("maxWords", 2500))
    review_lang = args.review_language or cfg["reviewer"].get("reviewLanguage", "English")
    max_conc = int(cfg["reviewer"].get("maxConcurrent", 3))
    if any(k in model.lower() for k in TOP_TIER_MODELS):
        max_conc = min(max_conc, 3)

    base_seed = args.seed if args.seed is not None else secrets.randbelow(10**9)
    letters = list(string.ascii_uppercase[: len(entries)])
    file_range = f"paper-{letters[0]}.txt to paper-{letters[-1]}.txt"
    prompt = PROMPT_TEMPLATE.format(
        discipline=args.discipline,
        venue_tier=args.venue_tier,
        n_papers=len(entries),
        file_range=file_range,
        scope_note=SCOPE_NOTES[scope].format(n_papers=len(entries)),
        dimensions=SCOPE_DIMENSIONS[scope],
        review_language=review_lang,
        max_words=max_words,
    )
    (args.out_dir / "reviewer-prompt.txt").write_text(prompt, encoding="utf-8")

    def run(i: int) -> dict:
        return execute_single_run(
            i, count, base_seed + i - 1, entries, letters, prepared_texts,
            audit_report, args.out_dir, prompt, model, effort, cfg, args.keep_neutral,
        )

    workers = max(1, min(count, max_conc))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        runs_summary = list(pool.map(run, range(1, count + 1)))

    summary = {"config": str(args.config), "scope": scope, "base_seed": base_seed, "warnings": run_warnings,
               "runs": runs_summary}
    (args.out_dir / "audit-summary.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return 0 if all(r["verified_ok"] for r in runs_summary) else 1


if __name__ == "__main__":
    raise SystemExit(main())
