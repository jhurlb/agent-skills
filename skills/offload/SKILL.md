---
name: offload
description: Configure or use the Linux Offload kit for registered Rust build caches and explicitly activated NFS or SMB media projects. Use before routing outputs, reusing results or managing one-time reviews on those projects. Cache-only users keep their usual creative workflow.
---

# Offload

## Check what the owner enabled

Reading this skill never activates anything. For setup, start with the [setup guide](README.md). A machine without a mounted, writable NFS or SMB share can use `--cache-only` for Rust. With neither Rust nor a share, skip installation. Never migrate existing files, change global output paths, mount storage or enable cleanup as a side effect of setup.

Use the installed private project labels in `~/.config/offload-kit/config.json` and instructions in `~/.config/offload-kit/PERSONAL.md`. Keep settings, paths, logs and approval records private. Replace uppercase placeholders in commands with actual values.

- **Ordinary creative work.** If the kit has never been installed, the project is outside its scope or the owner chose cache-only mode, use the project's usual workflow. Do not require a NAS, block concept creation or call media commands. If a network destination was specifically requested, report missing setup before routing.
- **Configured media.** For a registered label run `~/.local/bin/offload-media status PROJECT`. On `inactive`, leave current output settings alone. Only `active` enables the three media sections below. On errors or a previously enabled destination becoming unavailable, preserve unsaved work and pause the affected network write. Report the problem. Never reinterpret a failed NAS check as permission to switch to local storage.
- **Rust builds.** Use the build section only for registered workspaces with a configured Cargo executable. Media-only setup leaves builds alone.

## Check for a reusable result first

- For a finished file you want to copy, run `~/.local/bin/creative-reuse match PROJECT SOURCE_FILE`. For a repeatable job with a complete manifest for one output, run `~/.local/bin/creative-reuse lookup PROJECT RECIPE_FILE` before generating it. Include input hashes, revision, tool and model versions, settings, seed, format and output role. Skip recipe reuse for a fresh variation, incomplete inputs, nondeterministic work or a requested rerun.
- Exit 0 returns a verified same-project file. Reuse its exact path for read-only work only when its version, approval, companion files, permissions and retention fit. Never pass it to a writer. Exit 1 means no verified match. On other errors report the issue. Keep editable outputs independent. Never merge or delete duplicates automatically, replace files with hard links or reuse disposable reviews.
- After closing and validating a durable result intended for future reuse, run `~/.local/bin/creative-reuse record PROJECT ABSOLUTE_NAS_FILE`, optionally adding `--recipe RECIPE_FILE`. Record only finalized outputs. The private index stores paths and hashes. A duplicate report leaves both files intact. Coordinate simultaneous identical jobs with one producer and share the finished path.

## New project media

1. Choose `reference`, `concepts`, `production`, `audio`, `review`, `exports`, `studies` or `packages`. Request a fresh run with `~/.local/bin/creative-output PROJECT SECTION TASK --create`. Use short labels with letters, digits, underscores or hyphens.
2. Pass the returned directory directly to the writer, including for sidecars and temporary encodes. Stop and report a failed mount, unwritable folder or writer that cannot honor the path. Never silently fall back to local disk.
3. Check the actual destination. Report the exact run path and relevant source revision to the next agent. Preserve approved versions. Never select a revision solely by modification time.
4. Keep tracked files, active inputs, dependencies, secrets and profiles where the project needs them. Avoid blanket redirects. Existing media needs a separate dependency review, verified transfer, recovery plan and authorization before removal.

## One-time review

Before starting a disposable review, check process visibility as described below and warn the owner if deletion is blocked. Start with `~/.local/bin/creative-review start PROJECT TASK`. Return the ID and directory to the owner. Send only disposable review output there. Use `creative-review list` to locate runs, `hold ID` for unresolved failures and `keep ID` for permanent retention. Reopen a held review only after resolution with owner approval. No automatic expiry. A passing test gives no deletion permission.

Use `~/.local/bin/creative-review check ID` to check a specific open review without approving or deleting anything. Only run `~/.local/bin/creative-review finish ID` after the owner explicitly marks that exact review finished and requests deletion. Close all local and remote clients first. A check, a timer, a resolved failure, activation of the inspector or approval for a different ID never authorizes deletion. On a blocked finish, preserve the review and report the reason. Do not schedule a retry.

## Rust builds

Reuse a suitable worktree when possible. Keep source and builds local. Run `~/.local/bin/offload-cargo` with normal Cargo arguments in a registered workspace. Configure the calling tool to use that executable if supported. Report unwrapped commands, admission warnings or an unavailable ledger. Never force incremental caching to bypass the shared budget.

Use `~/.local/bin/offload-cache plan` to preview and `list` to review ages and pins. Only pin or unpin a registered workspace on owner instruction. Leave cleanup opt-in and budget changes to the owner. Never remove a target tree or override holds. If the cache cannot fit safely, allow the launcher to disable incremental compilation for that invocation.

## When cleanup is blocked

- On the host, run `~/.local/bin/offload-cache check-processes` before enabling cleanup or starting a disposable review. Read `complete` for cache inspection and `review_complete` separately for reviews. Both describe the current scan only. Cache and one-time review inspection are separate opt-ins on the same service. A false review result blocks deletion. Run `~/.local/bin/creative-review check` to check review readiness independently.
- Run `~/.local/bin/offload-cache health` for free space, the last sweep and current visibility. Report holds and stale checks. Keep using the launcher, which may disable incremental compilation for one build. Never ignore denied processes, elevate the cleaner or delete held files manually.
- Read `last_sweep.cleanup` separately from `last_sweep.final_check`. For `blocked` or `partial`, report `blocked_at`, removals and holds. A warning about the final inspection alone means the last observation failed. Do not replay cleanup. The cache client can retry an explicit `unknown` twice within one second. Never retry a deletion or use an old result to clear a hold.
- The inspector is an optional, separately authorized system change. It requires administrator review of its capabilities, account and workspace scope. Never install it automatically or opt in on the owner's behalf without explicit approval. A failed check, missing service or uncertain result must preserve the cache. Never remove the selection file to work around a failed check.
- Confirm that other machines have closed the review before requesting deletion. The local check cannot see remote clients. Treat an unfamiliar record, marker, protection flag, ID or changed share as protected. Preserve the folder, original metadata and holds. Check the matching tool version and mapping. Never strip fields, shorten an ID, recreate a marker or retry with an older helper to force removal.

## Project identity

If you use Project Registry, run `~/.local/bin/project-registry inspect NAME` and preview `~/.local/bin/project-registry audit` when a title, checkout or remote changes. Check the project ID, ledger key and media label. Stop on ambiguous ownership. Keep the old storage locations intact. Keep the original physical label in the private configuration and during media activation. After activation the output, reuse, media status and review start commands accept registered aliases. Review IDs and prior paths stay unchanged. The optional registry can only add cache holds. Confirm the new path and pins separately before changing any cache allowlist. A registry never enables a share or authorizes review deletion.

## Inspection failures

A closed connection, timeout, memory limit or incomplete process scan preserves the affected data. Never skip a busy process or accept a stale result. Use current process checks separately from the historical sweep status. The optional host observer needs its own administrator update. Verify idle, busy and idle again with a disposable workspace. Never test the upgrade by finishing a real review or triggering a live cleanup. Recheck a changed checkout, cache, mount or review before any later operation.
