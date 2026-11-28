# Harness Map

Lookup table for `prune` step 1. When no harness argument is given, auto-detect the currently running harness (from your own runtime identity, loaded system prompt paths, or active config directory) and discover its existing paths; in **project mode**, also include any sibling repo instruction/rule files (`AGENTS.md`, `CLAUDE.md`, `GEMINI.md`, etc.) present in the workspace for cross-file deduplication; in **global mode**, stay scoped to the active harness (plus Shared `.agents/skills/` if it loads them). When `all` is passed, discover every harness present; when a harness name (e.g. `claude`, `codex`, `agy`) is passed, restrict strictly to that harness.

## Shared Cross-Agent (`.agents/`)

- **Project**:
  - `AGENTS.md` (repo root and nested subdirectories)
  - `.agents/rules/*.md` (check frontmatter: `always_on` loads every turn; `model_decision` costs its trigger description)
  - `.agents/skills/*/SKILL.md` (and `.agents/skills.json`, `.agents/rules.json`)
- **Global**:
  - `~/.agents/skills/*/SKILL.md`
  - Snapshot default (multi-harness global): `~/.agents/tmp/snap-prune-<YYYYMMDD>/`

## Claude Code (`claude`)

- **Project**:
  - `CLAUDE.md`, `CLAUDE.local.md`, nested `**/CLAUDE.md`, `.claude/rules/*.md`
  - Auto-memory: `~/.claude/projects/<project-slug>/memory/MEMORY.md` and linked `*.md` files
  - Descriptions: `<project>/.claude/agents/*.md`, `<project>/.claude/skills/*/SKILL.md`
  - Hooks: `<project>/.claude/settings.json`, `<project>/.claude/settings.local.json` — context-injecting events include `SessionStart`, `UserPromptSubmit`, `PreCompact`, or any hook returning `additionalContext`
- **Global**:
  - `~/.claude/CLAUDE.md`
  - Descriptions: `~/.claude/skills/*/SKILL.md`, `~/.claude/agents/*.md`
  - Hooks & plugins: `~/.claude/settings.json` (`hooks`, `enabledPlugins`), plugin hooks under `~/.claude/plugins/` (also list stale cached plugin versions)
  - Snapshot (claude-only global): `~/.claude/tmp/snap-prune-<YYYYMMDD>/`

## OpenAI Codex (`codex`)

- **Project**:
  - `AGENTS.md`, `AGENTS.override.md` (repo root and nested subdirectories)
  - `.codex/skills/*/SKILL.md`, `.codex/config.toml`
- **Global**:
  - `~/.codex/AGENTS.md`, `~/.codex/AGENTS.override.md`
  - `~/.codex/rules/*`
  - Descriptions: `~/.codex/skills/*/SKILL.md` (skip `.system` upstream skills unless auditing overrides)
  - Config & plugins: `~/.codex/config.toml`, `~/.codex/plugins/` (upstream plugins read-only)
  - Snapshot (codex-only global): `~/.codex/tmp/snap-prune-<YYYYMMDD>/`

## Antigravity / Gemini CLI (`agy`, `gemini`)

- **Project**:
  - `GEMINI.md`, `AGENTS.md` (root and ancestor directories)
  - `.agents/` (or `.agent/`, `_agents/`, `_agent/`): `rules/*.md`, `rules.json`, `skills/*/SKILL.md`, `skills.json`, `hooks.json`, `plugins.json`
- **Global**:
  - `~/.gemini/GEMINI.md` (if present), `~/.gemini/config/` (rules, skills, `hooks.json`, `plugins/*/plugin.json`)
  - `~/.gemini/antigravity-cli/settings.json` (enabled hooks/plugins; built-in skills under `builtin/` are read-only)
  - Shared skills in `~/.agents/skills/*/SKILL.md`
  - Snapshot (agy-only global): `~/.gemini/tmp/snap-prune-<YYYYMMDD>/`

## Other Harnesses (Cursor, GitHub Copilot, Windsurf, OpenCode)

Discover when present in the project or home directory:

- **Cursor**: `.cursorrules`, `.cursor/rules/*.mdc` / `*.md` (`alwaysApply: true` loads every turn; `description` loads as pointer), `.cursor/skills/*/SKILL.md`
- **GitHub Copilot**: `.github/copilot-instructions.md`, `.github/instructions/*.instructions.md`
- **Windsurf**: `.windsurfrules`, `.windsurf/rules/*.md`
- **OpenCode**: `AGENTS.md`, `opencode.json` (`instructions` array), `~/.config/opencode/AGENTS.md`

## Multi-Harness Repo Rule

When a repo carries sibling instruction files (e.g., `AGENTS.md` alongside `CLAUDE.md` or `GEMINI.md`):
- Treat them together in step 3 (`Audit`) so duplicate rules are caught as `MERGE`.
- Prefer one canonical shared file (usually `AGENTS.md`) and keep harness-specific files to a short pointer plus genuine harness-only overrides.
