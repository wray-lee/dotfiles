# Lexicons

Word lists for paper-ai-detector `--custom-lexicon` (https://github.com/chengqing198-lang/paper-ai-detector), reusable across research-paper projects. v1.2, 2026-12-19. Canonical copy: NSMoR repo `scripts/paper-ai-detector/` (branch chore/paper-lexicon, commit 0586112), with its README and checker.

- `ai-flavor-en.txt`: hard list. A final draft must have zero hits.
  - Contents: filler formulas, set promotional phrases and chat residue, all with no literal reading in empirical prose.
- `ai-flavor-en-review.txt`: review list. Each hit is judged in context, because these words and phrases are over-used in LLM-era prose but can be legitimate.

Loader rules:
- One literal term per line; case-insensitive.
- A term matches on word boundaries only if it starts and ends with a letter or digit. A trailing hyphen or comma makes it match as a substring, so terms ending that way cause false hits.
- No stemming: list every word form.

Usage:
- Project-specific bans go in a separate project list, merged with the hard list at run time.
- When gating, mount only the hard lists.
- A direct quotation, or a paper that studies these phrases, may keep a hit if the waiver is recorded.
