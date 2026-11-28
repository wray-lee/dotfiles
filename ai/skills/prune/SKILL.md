---
name: prune
description: Prune always-loaded agent prompt material (instruction/rule files, auto-memory, skill/agent descriptions, context-injecting hooks) for the current project or globally — snapshot, audit, apply, verify, report.
disable-model-invocation: true
---

# Prune

Cuts always-loaded prompt material down to what is still live. Apply the writing rules from `writing-for-agents` (single source of truth, no-ops, sediment, short pointers); read it before step 3 if installed. Read [`HARNESSES.md`](HARNESSES.md) during step 1 to map the active harness(es) to exact paths, hooks, plugins, and snapshot roots.

## Scope

Four universal categories of always-loaded material are in scope whenever present:

1. **Instruction & rule files**: repo/user instruction docs (`AGENTS.md`, `CLAUDE.md`, `GEMINI.md`, etc.) and unconditionally loaded (`always_on`) rule files.
2. **Auto-loaded memory**: the memory index loaded each session and the memory files it points to, if the harness uses file-based memory.
3. **Skill & subagent pointers**: always-loaded `description` / trigger frontmatter lines of skills and custom agents (model-invoked items cost context every turn).
4. **Context-injecting hooks & plugins**: lifecycle hooks that inject text into context (session start, prompt submit, pre-compact, or additional-context outputs), plus enabled plugin descriptions/hooks. Run a hook or read its script to measure injected text.

Two modes, picked by the argument, with optional harness targeting (`<harness>` such as `claude`, `codex`, `agy`, `cursor`, or `all`):

- **Default harness auto-detection**: when no harness argument is given, detect the currently running harness and scope to it. In **project mode**, also include any sibling repo instruction/rule files (`AGENTS.md`, `CLAUDE.md`, `GEMINI.md`, etc.) present in the workspace so mixed-harness repos are audited and deduplicated together. In **global mode**, stay scoped to the currently running harness (plus `~/.agents/skills/` if loaded by it). Pass `all` to sweep every detected harness in full, or pass a harness name to restrict strictly to that harness.
- **Project mode (default: `/prune [harness|all]`)**: covers all four categories belonging to the current repo/workspace for the targeted harness(es), plus sibling repo instruction/rule files when no single-harness filter is set. User-level/global files serve every project and stay unchanged in this mode; resolve a project-specific conflict with a labeled override in the project instruction file and note any generic global flaw in the report.
- **Global mode (`/prune global [harness|all]`)**: runs the same steps over user-level material for the targeted harness(es). Every line kept here must hold across all projects: keep generic defaults, move any project-specific rule down into that project's instruction file, and never move project rules upward. Also list orphaned/cached upstream plugin versions (disk cost, not context). Upstream plugin or built-in files stay read-only; disable a plugin or hook through user settings only with the user's go-ahead.

## Steps

1. **Discover, measure, and snapshot.** Use [`HARNESSES.md`](HARNESSES.md) to discover every in-scope file and context-injecting hook for the active mode and harness(es). Record the byte size of each file and of each hook's injected text. Copy every in-scope file—including settings/hook configs—into `<project>/tmp/snap-prune-<YYYYMMDD>/` (project mode) or `~/.agents/tmp/snap-prune-<YYYYMMDD>/` (global mode, or `<harness-dir>/tmp/snap-prune-<YYYYMMDD>/` when scoped to one harness). Done when every in-scope item has a recorded size and the snapshot holds the same file count as the source.
2. **State.** Write 3–5 lines stating what is live right now: current phase, active work, and process rules in force, drawn from the newest memories and project contract. Judge staleness against this snapshot of reality. Done when those 3–5 lines are written.
3. **Audit.** Read every in-scope document, config, and memory body in full. Assign each item one verdict, quoting the exact line it rests on:
   - `KEEP`: live, unique, and changes behaviour versus default.
   - `TRIM`: live but wordy or partially stale; provide the exact replacement text.
   - `MERGE`: duplicates another item (including across sibling harness files like `AGENTS.md` and `CLAUDE.md`); name the single target and what moves.
   - `DELETE`: finished work, superseded decision with no remaining effect, factually wrong, environment cache the agent can look up directly, or a no-op the model already obeys by default.
   - `ARCHIVE`: history still worth keeping (papers, audits, postmortems) that does not need to load every session; keep the file and drop its always-loaded index line.

   **Protected**: keep active user decisions, authorizations, and hard constraints (safety, data custody, identity, budget caps, resource agreements). When a newer item supersedes part of an older one, `TRIM` only the superseded portion and state what changed. When more than ~25 memory files exist and the harness supports subagents, split the audit across parallel read-only subagents (~20–25 files each plus one for documents) returning structured verdicts; otherwise batch systematically. Done when every in-scope file, pointer, and hook has a verdict.
4. **Apply.** Re-check each verdict yourself before editing.
   - **Memory index & files**: remove index lines for `ARCHIVE`, `DELETE`, and `MERGE`-source items; tighten remaining index lines to one short pointer each with the leading word up front. Delete `DELETE` memory files and append moved text to `MERGE` targets. Rewrite memory bodies only when the user asks, since bodies load on demand.
   - **Instruction & rule files**: enforce one source of truth per rule. When multiple harness files coexist in one repo (e.g., `AGENTS.md` + `CLAUDE.md` / `GEMINI.md`), consolidate shared rules into one canonical file and keep harness-specific files to short pointers or labeled overrides. Remove rules duplicated from global files or installed skills unless explicitly labeled as an override. Cut finished history, dead commands, and stale copies of repo configs.
   - **Skill & agent descriptions**: state what the skill/agent is and the distinct trigger branches for reaching it; collapse synonym triggers. Mark retired agents as legacy or delete superseded ones. Convert strictly manual skills to user-invoked where the harness supports it.
   - **Hooks**: remove hooks whose script/command is missing, hooks duplicating another hook, and hooks whose injected text repeats a rule kept in instructions (keep one source). Shorten verbose injected text on user-owned hooks. Verify settings files are in the snapshot before editing.
   Done when every approved verdict is applied.
5. **Verify.** Confirm every memory index link resolves to an existing file and every memory file is either indexed or deliberately archived (list any orphan). Confirm every remaining hook command/script exists and valid JSON/TOML/YAML syntax holds. Remeasure byte sizes for all in-scope items. If any edited instruction/rule file is git-tracked, run `git diff --stat` and leave changes uncommitted. Done when all checks pass and post-prune sizes are recorded.
6. **Report** in the user's language:
   - a before/after byte-size table (per item and total);
   - one-line summary of each archived, deleted, merged, and rewritten item;
   - protected or out-of-scope items left untouched, and why;
   - the snapshot path so any change can be reverted.

## Notes

- A pointer's wording controls when material is reached: front-load the leading word on every index line and skill description.
- Dropping an index line preserves the underlying file, but stops automatic recall; archive only material the live phase will not need.
