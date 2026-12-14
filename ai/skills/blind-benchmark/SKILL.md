---
name: blind-benchmark
description: Real-blind comparative peer review of a manuscript against published open-access papers from the same field and venue tier. Use when the user asks for a blind benchmark, real-blind review, or head-to-head blind comparison against published papers.
---

# Blind benchmark

Benchmarks a draft manuscript against published open-access papers from the same field and target tier, using context-free reviewer(s) that see only anonymized, identically formatted main-body text.

**Read-only on the manuscript.** Never edit the target manuscript; output a report and prioritized revision plan.

## Config

Read `blind-benchmark.json` in this skill folder before starting. It controls `reviewer` (`model`, `effort`, `count`, `maxConcurrent`, `maxWords`, `reviewLanguage`), `collector` (`model`, `effort`), `comparators.count`, and headless `runner` flags (`restricted`, `tools`, `wrapWidth`, timeout). To change the reviewer model, effort, language, or number of independent reviewers, edit `blind-benchmark.json` directly — `run_blind.py` reads it at runtime.

Verify config and environment first (resolve `<skill-dir>` to this skill's folder, e.g. `$HOME/.claude/skills/blind-benchmark`). `--check-config` fails if the CLI lacks `--restricted`, `--tools`, `--session-id` or `--strict-mcp-config`; `--self-test` checks the text and transcript logic offline:
```bash
python -I "<skill-dir>/run_blind.py" --check-config
python -I "<skill-dir>/run_blind.py" --self-test
```
Run the script with a Python that launches the same `claude` CLI and config directory the user is logged in with. `--restricted` ignores settings files, so the runner passes the `env` block of `<config-dir>/settings.json` (gateway auth) to the reviewer through the environment, then strips every `CLAUDE*` variable except `CLAUDE_CONFIG_DIR`, plus `ANTHROPIC_MODEL`.

## Procedure

### 1. Scope
Identify the target manuscript's source (`.tex`, `.md`, `.pdf`), research field, target venue tier, and forbidden identifiers (author names, project codenames, multi-word journal names, preregistration/repo IDs). Choose a scratch output directory `<out-dir>` outside the manuscript's deliverable folders.

### 2. Select open-access comparators
Find `comparators.count` (default 4) recent published open-access papers closely matching the manuscript's topic, methodology, and venue tier. You may delegate literature search and download to a lightweight collector subagent (configured by `collector` in `blind-benchmark.json`) — the collector is not blind.

Pick sources by discipline:
- **Biomedical / neuroscience / life sciences**: PMC OA JATS XML or Europe PMC full text.
- **CS / ML / physics / mathematics / statistics**: arXiv LaTeX source, OpenReview, or ACL Anthology.
- **Social sciences / economics / other fields**: OpenAlex + Unpaywall OA full text (XML/HTML/PDF).

Record provenance (`title`, `venue`, `year`, `id`, `license`, `why_selected`) in `<out-dir>/work/comparators.json`. Done when all comparator full texts are saved locally.

### 3. Extract main body and de-fingerprint
Extract **only the main text body** (Abstract/Summary, Introduction, Results/Main body, Discussion/Conclusion) for the target manuscript and every comparator into `<out-dir>/prepared/*.txt`.

Strip uniformly across every file:
- Methods / STAR Methods / Appendices, References, author/affiliation/funding/acknowledgments;
- Figure legends, tables, supplementary sections, venue boxes (Highlights, eTOC, In Brief, digests, significance statements);
- Headers/footers, page/line numbers, DOIs, URLs, emails, ORCIDs, repo/preprint/OSF/PMC/arXiv IDs, dates with years, and markup (LaTeX/XML).

Normalize identically across all files:
- Top headings: `ABSTRACT`, `INTRODUCTION`, `RESULTS` (or `MAIN`), `DISCUSSION`; subsections as `## Heading` with no trailing period.
- Citations collapsed to `[ref]`; callouts standardized (`Figure N`, `Figure S#`, `Table N`, `Table S#`); one paragraph per line with a blank line between paragraphs, headings on their own lines. `Read` loads long lines whole (a 6,000-character line was read in full), so `wrapWidth` defaults to 0; full reads are proven from the transcript instead.
- Join XML inline tags on word boundaries so words never split (`elic it`).
- Delete draft placeholders by removing the whole clause rather than leaving `[date]` or `[AUTHOR: ...]` markers.

Done when `run_blind.py --audit-only <out-dir>/prepared --forbid "<term>" [--forbid "<term>" ...]` reports zero hard leak hits. Pass one term per `--forbid` (case-insensitive) or `--forbid-exact` (case-sensitive); commas are not separators, and words of a multi-word term match across line breaks. Read every `warnings` entry (`possible_dates`, `possible_broken_words`) by eye: they do not block, and the broken-word heuristic misses pairs whose second half is a common short word (`elic it`).

### 4. Run isolated headless blind review
Always run reviewers through `run_blind.py` — **never** dispatch a blind reviewer via the `Agent` tool (subagents inherit project `CLAUDE.md` and break blinding), and never pass `--allow-leaks` without explicit user approval:

```bash
python -I "<skill-dir>/run_blind.py" \
  --target "<out-dir>/prepared/target.txt" \
  --comparators "<out-dir>/prepared/comp1.txt" ... \
  --out-dir "<out-dir>" \
  --discipline "<field>" \
  --venue-tier "<target venues>" \
  --forbid "<codename>" --forbid "<author name>" --forbid "<multi-word journal>"
```

Choose `<out-dir>` outside the manuscript's git repository; the runner warns if it is inside one.

What `run_blind.py` does:
- Audits the exact text the reviewer will read and aborts on any hard leak hit.
- Shuffles the papers into `paper-A.txt..` inside a fresh neutral temp directory with no ancestor `CLAUDE.md`/`AGENTS.md`.
- Runs each reviewer (`reviewer.count` independent shuffles, parallel up to `maxConcurrent`) as `claude -p --session-id <uuid> --restricted --tools Read --strict-mcp-config`. Under this command the reviewer gets no settings files, no `CLAUDE.md`, no skills, no MCP and no other tool, and every read outside the neutral directory is denied.
  - `--allowedTools` only pre-approves tools, and user settings with `bypassPermissions` leave every tool and path open, so it is not used.
- Verifies each transcript fail-closed. A run passes only if the transcript exists, every `Read` targets a `paper-*.txt` inside the neutral directory, the line spans read cover every file in full, and no other tool was called.
- Records the actual model ids without failing on them, because gateways may map aliases.
- Archives each transcript to `<out-dir>/transcripts/`, then deletes both the neutral directory and its CLI project directory (both hold full manuscript text).

Outputs in `<out-dir>`:
- `leak-audit.json`, `reviewer-prompt.txt`;
- `blind-inputs*/`, `blind-key*.json`, `blind-review-raw*.md`, `review-run*.log`;
- `transcripts/`, `audit-summary.json`.

Done when `audit-summary.json` shows `verified_ok: true` for every run.

### 5. Unblind and write report
Map labels back via `blind-key*.json` and write `<out-dir>/blind-benchmark-report.md`:
1. **Unblinded table**: label, title, venue/year, ID, license, word count, `[ref]` count.
2. **Audit & asymmetries**: de-fingerprinting summary, transcript verification (reads, line coverage, recorded model ids), and any real asymmetries left intact (e.g., citation density, unavoidable extraction artifacts).
3. **Blind ranking & 5-dimension table**: overall ranking (plus rank stability if `count > 1`) and 1–10 scores across all five dimensions.
4. **Target critique**: strengths, weaknesses, tier-readiness verdict, and core objections verbatim.
5. **Action plan**: concrete, impact-ranked revisions (separating writing/structure fixes from scientific/experimental gaps).
