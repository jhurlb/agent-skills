# Production Ledger

Reconstruct a project's AI usage, tools, milestones and timeline without sending prompts or running another model. Collection and reporting have a **$0 additional API budget**. No API client, model key or AI job is involved. A conversation where you ask an agent to interpret the report can still consume your normal usage.

This standalone Linux skill reads local Codex and Claude Code records and commits in registered Git projects. A private SQLite index supports queries. A separate optional network archive holds verified, compressed batches for each assigned project. The article site never receives data automatically.

## Try it locally

Use Python 3.11 or later, Git and an ordinary Linux account. Use Python 3.14+ for compressed Zstandard sessions. The optional orjson package speeds up parsing. No dependencies are downloaded.

From this folder, run the following commands.

```sh
python3 -IB tests/check.py
python3 -IB install.py --agents both
python3 -IB install.py --agents both --install
```

The first installer invocation previews changes. The second installs under `~/.local/share/production-ledger`, links the command in `~/.local/bin` and links the skill for both clients. Select `codex`, `claude` or `none` instead to change the links. Restart clients to discover the skill if needed. No instructions, config or live projects are changed.

Create a private `~/.config/production-ledger/config.json` from [the example](config.example.json). Replace the sample project root. Register worktrees under the same label. Use a distinct narrow root for each project. Confirm you may read both clients' local records before collecting. The agent option controls skill links only.

```sh
~/.local/bin/production-ledger collect
~/.local/bin/production-ledger status
~/.local/bin/production-ledger report
~/.local/bin/production-ledger export Example
```

An initial scan reads existing session files. Later scans resume appended files and skip unchanged inputs. Event identities prevent repeat imports from adding identical response or tool IDs. A user-level lock prevents simultaneous collectors. A command stops on lock contention. A local-only setup keeps its sole index in `~/.local/state/production-ledger`. For that setup, pending records have no network copy.

Use `milestone Example physics-tool-built` for short, project-approved tags. Use `report Example --start 2025-01-01T00:00:00Z --end 2025-02-01T00:00:00Z` for an inclusive start and exclusive end. Add `--model` for one exact model name. Exports write a new private JSON report and CSV. The CSV contains project totals when no project is selected or UTC hours for one project. Session labels are local to each report. Maintain stable publication labels separately. Review every output before sharing.

## What the counts mean

- Reads local Codex session and archive JSONL files and Claude Code project and subagent JSONL files. Records UTC time, pseudonymous keys, tool and model names, effort when available, and counters. Never archive raw chats, arguments, message bodies, source paths, credentials or original IDs. Use on trusted personal machines. Labels, tool names, timings and pseudonymous keys can still be sensitive.
- Codex uses per-response usage records, including recorded compactions, and excludes copied history. Running counters alone are flagged as legacy coverage gaps. Cached input is a subset of input. Reasoning is a subset of output. The example excludes the separate approval model from reports. Claude input, cache reads, short and long cache writes and output are separate. Duplicate message IDs use the first observed counts. Unavailable measurements, unrecognized formats and deleted histories limit coverage.
- Project roots and parent relationships drive attribution. A tool hit on a known path or optional project marker is a hint only. Inspect `unassigned` locally. Map a reviewed pseudonymous session key to a registered label in `assignments` and collect again. A mixed session may need a separate scoped analysis. Never force an uncertain assignment. Already archived records cannot be silently reassigned.
- Distinct calls measure outer invocations. The logs do not directly measure token spending per tool. Elapsed time includes breaks. An active hour means an hour containing an event. Concurrent sessions can overlap. Set `rates` per exact model as a five-number array of USD per million fresh input, cached reads, five-minute writes, one-hour writes and output. Add a dated `rate_note`. Estimates require known prices and cache categories. Keep historical snapshots separate from actual invoices.
- Git counts distinct reachable commits by project on local branches, tags and HEAD, including earlier history. No authors, diffs or subjects are retained. The optional `offload` adapter supports existing transfer CSV, reuse index and Cargo event files in the workstation layout in [extras.py](scripts/extras.py). Leave it false if you use another layout. An artifact record is an inventory observation. It does not copy or revalidate media. Build starts and finishes do not establish success.
- Review `status` for unassigned events, pending sync, malformed records, unfinished tails, missing counts and failed files. Individual records over 16 MiB are skipped. Coverage warnings persist with the scan index. Automatic collection cannot recover an event a client never recorded.

## Optional network archive

Configure `archive` only on a trusted, already mounted share. The mount path and source must match Linux mount information exactly. Use a new dedicated folder without whitespace.

```json
{"mount":"/mnt/share","source":"storage.example.invalid:/projects","folder":"Production-Ledger"}
```

Only writable NFS or SMB mounts supporting the required Unix file modes and atomic hard links work. Directories require mode 0700 and files 0600 under the configured owner. If the server maps UIDs, set `owner_uid` only after confirming the mapping and access controls. A mapped UID may be shared by multiple clients. Files are compressed, not encrypted. Keep the network, share permissions and backups private.

Run `production-ledger sync` once to archive eligible records. The collector writes a temporary batch, publishes it without replacing any prior file and verifies its contents before acknowledging IDs. Unassigned records stay local. Lost connectivity leaves pending metadata in the index. The optional timer tries to sync first when at least 50,000 records are pending after a scan. This threshold may be exceeded in a single pass. Collection pauses below 2 GiB free. The historical index has no automatic expiry or hard disk quota. This skill never moves or removes media.

To opt into five-minute checks, install with `--units --install`, then run the following. The timer only runs while your user manager is available. The service restricts sockets to the local machine and uses the existing kernel mount.

```sh
systemctl --user daemon-reload
systemctl --user enable --now production-ledger.timer
journalctl --user -u production-ledger.service -n 15
```

## Recovery

Back up your private config, version and expected archive inventory separately. Optional `archive.baseline` entries are paths of required batches relative to the archive root, such as `Example/<digest>.jsonl.gz`. Enable snapshots and a separate backup. Hashes catch corruption but cannot detect a missing batch without a trusted inventory.

On a fresh account, install the matching code, restore the config and reconnect the share. Before enabling a timer or collecting, run `production-ledger restore`. It verifies every batch, builds an index in a temporary directory and refuses to overwrite an existing index. Compare project totals with your prior report. A restored index lacks old source checkpoints, unresolved sessions, unsynced work and exported files. Old session logs can be scanned again with the same configuration. A recovery includes only the records that made it to the share.

To update, stop the timer, wait for any service to finish, back up settings and state, and move the old runtime aside. Test and install from the new revision. Leave the index and archive intact. To uninstall, disable the timer first and unlink only the links created by this installer after inspecting their destinations.

## Project renames and folder moves

If you use Project Registry, run `~/.local/bin/project-registry inspect NAME` and preview `~/.local/bin/project-registry audit` when a title, checkout or remote changes. Check the project ID, ledger key and media label. Stop on ambiguous ownership. Keep the old storage locations intact.

Use the stable key for settings, assignments and recovery. The optional registry maps display names and old titles to that same key for reports, exports and milestones. Its aliases can provide hints. A hint alone never assigns a session. Review newly included checkouts before applying a change. Missing or replaced folders are excluded from new path matches. Archived records keep their original keys. Set `"project_registry_required": true` in private settings if the ledger should refuse to run without the registry.

This skill works independently without registry settings. With a registry, keep `~/.config/project-registry/projects.json` and its activation marker private. If a previously enabled registry is missing or invalid, restore the approved settings before retrying. Install the separate Project Registry skill only to manage those settings.

## Optional Offload sources

Leave `offload` false to disable this adapter. Set `"offload": "offload-kit"` only to opt into the public kit's local build events and indexed media. This reads its private settings, reuse database and event logs. Match the configured server, folder and project label. Cache-only installations can collect build events without a media mount. No files are copied to the ledger. Only published reuse records and logged builds can be observed.

The legacy boolean `true` still selects the original workstation layout, with its transfer inventory, reuse database and build logs. It never combines the two layouts. A restore rejects conflicting project or session metadata for any repeated session, even inside one batch. Preserve the source archive and investigate a conflict before retrying.
