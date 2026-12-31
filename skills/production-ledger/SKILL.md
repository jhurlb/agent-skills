---
name: production-ledger
description: Record a project's approved milestones and prepare production reports from local Claude Code, Codex, Git and optional Offload metadata. Use for making-of articles, token accounting, coverage checks and production history. Ordinary project work requires no extra AI runs.
---

# Production Ledger

Use the installed `~/.local/bin/production-ledger` command. For a new installation, follow [the guide](README.md). This skill has a zero additional API budget. Use local processing only. Never start a model, remote summarizer, agent or paid lookup for collection, enrichment or validation.

- Run `production-ledger status` to inspect the latest collection and archive state. A timer can collect automatically. Use `collect` for a local update or `run` for a local update and verified archive sync. Never activate a timer or new project without permission.
- A specific project root or a reviewed session assignment is evidence of scope. Shared workspaces can contain unrelated projects. Use `unassigned` privately. Never use a weak match alone to assign a session. Keep private identifiers out of articles.
- At a significant milestone, record an approved short project-safe label with `production-ledger milestone PROJECT TAG`. Examples include `replay-tool-built`, `release-2` and `cloth-simulation-rejected`. Do not add private notes, copy conversations or run a new session to generate tags. The collector never reads a project's instructions as commands.
- For a report, run `production-ledger export PROJECT` and optionally set `--start`, `--end` and `--model`. Keep the data private. Compare equivalent populations, time windows and providers before drawing conclusions. Include limitations and unmapped work. Separate exact recorded totals, estimates, overlapping time, breaks and dated price equivalents. Do not infer exact per-tool token spending from invocation counts.
- Archive files and the local database are private. Share only a reviewed aggregate. On errors, preserve sources and records, report the gap and follow [recovery instructions](README.md#recovery). Never auto-publish reports, change totals to match a target or delete originals.

## Project identity

If you use Project Registry, run `~/.local/bin/project-registry inspect NAME` and preview `~/.local/bin/project-registry audit` when a title, checkout or remote changes. Check the project ID, ledger key and media label. Stop on ambiguous ownership. Keep the old storage locations intact. Use the stable key for settings, assignments and recovery. The optional registry maps display names and old titles to that same key for reports, exports and milestones. Its aliases can provide hints. A hint alone never assigns a session. Review newly included checkouts before applying a change. Missing or replaced folders are excluded from new path matches. Archived records keep their original keys. Set `"project_registry_required": true` in private settings if the ledger should refuse to run without the registry.
