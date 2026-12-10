---
name: agent
description: "/agent <model> [effort]: write a project agent definition so the Agent tool can dispatch that model by subagent_type."
disable-model-invocation: true
---

Use this when the Agent tool's `model` enum cannot reach a model (gateway names such as `sonnet1` or `advance[1m]`). An agent definition's frontmatter `model` can carry any name, and `subagent_type: "<slug>"` then dispatches that model.

1. **Parse the args.**
   - `<model>` is required and is written verbatim into the frontmatter, for example `sonnet1` or `advance[1m]`.
   - `[effort]` is optional: one of `low`, `medium`, `high`, `xhigh` or `max`. When it is omitted, write no `effort` line.
   - Without a model argument, ask for one and stop.
2. **Derive the slug.** Lowercase the model name, then replace every run of characters outside `[a-z0-9]` with `-`, then trim `-` from both ends. `advance[1m]` becomes `advance-1m`; `sonnet1` stays `sonnet1`. If the slug collides with a built-in type (`general-purpose`, `Explore`, `Plan`, `claude`, `claude-code-guide`, `statusline-setup`), prefix it with `m-`.
3. **Pick the target.** The target is `<project root>/.claude/agents/<slug>.md`, where the project root is `git rev-parse --show-toplevel`, or the cwd when not inside a repo.
   - If the target file already exists, show its frontmatter and stop. Overwrite it only when the user says so.
4. **Write the file** from the template below, filling in `<slug>`, `<model>` and the optional effort line.
   - Keep agent definitions local, out of the repo. Inside a git repo, make sure `.claude/agents/` appears as a line in `$(git rev-parse --git-common-dir)/info/exclude`, and append it if missing. Never edit `.gitignore` for this.
5. **Report the steps that load and confirm it.**
   - Agent types load at session start, so the user runs `/reload-plugins` (or restarts).
   - After that, probe: `Agent(subagent_type: "<slug>", prompt: "Reply with the single word PONG and nothing else.")`.
   - Confirm the transcript's `"model":` field shows the gateway model, not a remap.
   - Nested spawns from this agent leave out `name`: a named child joins the session team at level 1, and its replies go to the main session.

Template:

```markdown
---
name: <slug>
description: "General-purpose worker on <model>. Use for any task that must run on <model>; dispatch with subagent_type \"<slug>\"."
model: "<model>"
effort: <effort>   # only when given
---

You are a general-purpose agent working on a task the main session delegated to you. You have the same tools and project instructions (CLAUDE.md) as the main session.

- Do exactly the task in the brief: stay inside the files, directories and rules it names.
- Verify your own work (rerun the checks or tests the brief names) and report evidence: commands, result lines, commit SHAs.
- Report honestly: what you did, what you did not do, and anything uncertain.
```
