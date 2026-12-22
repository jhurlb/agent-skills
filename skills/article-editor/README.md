# Article Editor

Use this skill to turn a draft or case study into a piece readers can understand, question and act on. It covers the argument, sourcing, line edits, privacy and whether readers would benefit from a table, chart, animation or interactive detail.

## Use the skill

Read [SKILL.md](SKILL.md) directly, or copy this entire `article-editor` directory into your agent's skills directory. Typical destinations are `~/.agents/skills/article-editor` for Codex and `~/.claude/skills/article-editor` for Claude Code. Check for an existing installation first. Keep the [visual guide](references/visual-decisions.md) and scripts alongside the instructions. Start a fresh session and ask the agent to use Article Editor.

> Review this study for a reader deciding whether to adopt the approach. Preserve my voice. Identify the most important unsupported claim, suggest a better way to show the results and flag private details. Give me an editorial review without changing or publishing the draft.

For a revision, specify the intended audience and output format. The skill distinguishes factual fixes from stylistic choices. Publication requires its own authorization.

## Optional offline tools

The scripts use Python 3.11 or newer and the standard library. The lesson manager needs POSIX file locking. Run these examples from this directory, substituting your own file names in the last two commands.

```sh
python3 -IB tests/check.py
python3 -IB scripts/preflight.py draft.md appendix.zip
python3 -IB scripts/reader_check.py article.html
```

[Preflight](scripts/preflight.py) scans text, ZIP members and embedded archives for possible privacy issues. [Reader check](scripts/reader_check.py) screens static HTML for navigation, structure, labels and accessible alternatives. Neither tool renders a page or submits content to a service. A finding returns a nonzero status for review. Check images, private context, factual accuracy, charts and actual interactions yourself even when both checks pass.

## Keep preferences private

Add sensitive words or labels to `~/.config/article-editor/private-terms.txt`, one per line. Keep the file owner-only with mode 600. The [lesson manager](scripts/lessons.py) records general editorial corrections under `~/.local/state/article-editor`. It never edits the core skill. Use `python3 -IB scripts/lessons.py list --all` to inspect lessons and `retire ID` or `restore ID` with that script to change which ones apply.

Keep the term list, lessons, originals and unpublished evidence off public branches and out of attachments.
