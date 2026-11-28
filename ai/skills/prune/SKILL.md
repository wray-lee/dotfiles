---
name: prune
description: Prune always-loaded prompt material - `/prune` for the current project (memory, project CLAUDE.md, project agent/skill descriptions, project hooks), `/prune global` for user-level CLAUDE.md, skills, agents and plugin hooks - snapshot, audit, apply, verify, report.
disable-model-invocation: true
---

# Prune

Cuts what this project loads into every session down to what is still live. Writing rules come from the `writing-for-agents` skill: single source of truth, no-ops, sediment, short pointers. Read it before step 3.

## Scope

Two modes, picked by the argument.

**`/prune`** (default, project). In scope, because every session of this project loads it:
- the auto-memory index `MEMORY.md` and the memory files it points at (`~/.claude/projects/<project-slug>/memory/`);
- the project `CLAUDE.md` (and any nested `CLAUDE.md` in the repo);
- the `description` lines of `<project>/.claude/agents/*.md` and `<project>/.claude/skills/*/SKILL.md`;
- the hooks in `<project>/.claude/settings.json` and `settings.local.json`. A hook costs context when its output is injected: `SessionStart`, `UserPromptSubmit`, `PreCompact`, or any hook that returns `additionalContext`. Run it, or read its script, to measure the injected text.

User-level material serves every project and is out of scope in this mode: `~/.claude/CLAUDE.md`, user skills and agents, user-settings hooks and plugin hooks. Leave it unchanged. Fix a project-specific conflict with it by writing an override in the project `CLAUDE.md`. Mention any generic flaw you notice in the report.

**`/prune global`**. Same steps over the user-level material: `~/.claude/CLAUDE.md`, the descriptions of `~/.claude/skills/*` and `~/.claude/agents/*`, and the hooks in `~/.claude/settings.json` and in enabled plugins (`enabledPlugins` there, hook files under `~/.claude/plugins/`). It also lists cached plugin versions that are no longer the installed version; those cost disk, not context. The test for every line is that it holds in any project. Keep generic defaults. Move a project rule found here into that project's `CLAUDE.md`, never the other way. Plugin files are owned upstream: disable a plugin or its hook through settings rather than editing the plugin, and only with the user's go-ahead.

## Steps

1. **Measure and snapshot.** Record the byte size of each in-scope file and of each hook's injected text. Then copy every in-scope file, including the settings files that hold hooks, to `<project>/tmp/snap-prune-<date>/`, or to `~/.claude/tmp/snap-prune-<date>/` in global mode. Done when the copy holds the same number of files as the source.
2. **State.** Write 3-5 lines on what is live now: the current phase, the running work, and the process rules in force. Take them from the newest memories and the project contract. Staleness is judged against this.
3. **Audit.** Read every memory file in full, not just its name or index line, plus each in-scope document. Give each item one verdict, quoting the line it rests on:
   - `KEEP`: live and not duplicated.
   - `TRIM`: live but wordy; give the replacement text.
   - `MERGE`: same meaning as another item; name the target and say what moves.
   - `DELETE`: finished work or a superseded decision with no remaining effect, wrong, or a no-op the model follows by default.
   - `ARCHIVE`: history that may matter later (the paper, an audit) but does not need to load every session. Keep the file and drop its index line.

   Protected: never `DELETE` a user decision, authorization, data-custody rule, identity rule, budget cap or resource agreement that is still in force. If a newer item supersedes part of an older one, `TRIM` the older one and say which part. With more than about 25 memory files, split the audit across parallel read-only agents, about 23 files each plus one for the documents, each returning the verdicts as structured output. Done when every file has a verdict.
4. **Apply.** Check each verdict yourself before applying it.
   - Index: remove the lines of `ARCHIVE`, `DELETE` and `MERGE`-source items. Rewrite long or stale lines to one hook each.
   - Files: delete the `DELETE` items. Append the moved text to each `MERGE` target. Apply `TRIM` to the index and documents first. Rewrite memory bodies only when the user asks, since they load on demand.
   - Documents: one source of truth per rule. If a rule also lives in the global file or a skill, delete the project copy unless it is an intentional override, and label overrides as overrides. Delete history, commands that no longer apply, and copies of files the agent can read itself (BOUNDARY files, configs).
   - Descriptions: state what the agent or skill is and when to reach for it. Mark retired agents as legacy. Delete superseded ones.
   - Hooks: remove a hook whose command or script no longer exists. Remove a hook that duplicates another hook. Remove a hook whose injected text repeats a rule kept in `CLAUDE.md`, keeping one source. Shorten long injected text where the hook is ours. Back up the settings file in the snapshot first.
5. **Verify.** Every index link resolves to an existing file. Every memory file is either indexed or deliberately archived; list any that are neither. Remeasure the sizes. If the project `CLAUDE.md` is tracked in git, show `git diff --stat` and leave it uncommitted.
6. **Report** in the user's language:
   - a before and after size table;
   - what was archived, deleted, merged and rewritten, one line each;
   - anything protected or out of scope that was left alone, and why;
   - the snapshot path, so any change can be undone.

## Notes

- A pointer's wording decides when material is reached. Keep the leading word at the front of each index line.
- Removing an index line loses no information, but the memory is no longer recalled automatically. Archive only what the current work will not need.
