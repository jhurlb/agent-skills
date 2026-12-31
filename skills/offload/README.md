# Offload

Offload gives AI agents two independent tools on Linux. They can send new creative work to a network share and manage local Rust incremental caches across projects.

**No NAS or other mounted network share? Keep your current media workflow.** Your editor can keep saving concepts, exports and reviews in their usual folders. If you do not use Rust either, skip installation. Installing this kit alone frees no disk space.

| What you have | Choose | What changes |
|---|---|---|
| Rust projects and no network storage | [Cache only](#cache-only) | An optional Cargo launcher and a local cache budget. No media routing. |
| A writable NFS or SMB share | [Enable one media project](#enable-one-media-project) | The agent can request a fresh network folder for that project after a write check. |
| Both | Enable one media project and [configure Rust](CUSTOMIZE.md) | The same installation supports both. Compiler caches stay local. |

Media routing starts **off** for every project. The installer never moves existing work, redirects application defaults, starts services or turns on automatic cache deletion. The scripts do not mount a share or change access rights. A network share still needs its own backup.

## 1. Inspect the code and run the tests

Read the [agent instructions](SKILL.md), [installer](install.py), [network checks](lib/media.py), [review safeguards](lib/review.py), [cache manager](lib/offload_cache.py) and [tests](tests/check.py). Keep the entire `offload` folder together. Copying the instructions alone does not install the commands.

Use an ordinary account on Linux with a local, non-symlinked home, `/proc` and Python 3.11 or later at `/usr/bin/python3` with SQLite. Rust cache management needs a Rust toolchain and standard workspace-local Cargo targets. Both cache eviction and manual removal of a disposable review require systemd as PID 1 and visibility into processes under your account. Cache cleanup also needs Git at `/usr/bin/git`. Use only the features your environment supports.

Run all three suites from this directory. The first uses a temporary home and a simulated share. Add `--cargo /absolute/path/to/cargo` to the first command for an offline build, eviction and rebuild. The second uses disposable Git projects and scripted inspector replies to check retries, process holds and reporting. The third exercises the observer against a local child process and Unix socket pair.

```sh
python3 -IB tests/check.py
python3 -IB tests/test_inspection.py
python3 -IB tests/test_observer.py
```

## 2. Choose your setup

### Cache only

This path does not require a NAS. Preview the changes first. The second command installs the tools. Replace `both` with `claude`, `codex` or `none` as needed.

```sh
python3 -IB install.py --cache-only --agents both
python3 -IB install.py --cache-only --agents both --install
```

[Configure your Cargo executable and workspaces](CUSTOMIZE.md). Leave the two network settings empty. Read the installer’s visibility result. If it reports a hold, review [optional cache inspection](#optional-cache-inspection) before enabling cleanup. Skip to [Verify the build budget](#4-verify-the-build-budget). The cache-only installer creates no `creative-*` command links. It cannot turn off an already enabled project.

### Enable one media project

Use this path only if your network share is already mounted and you know its source, location and project label. Start with a test project. Run the commands below from the complete Offload folder. If you installed cache-only mode earlier, you can also run them from `~/.local/share/offload-kit`. Create the private configuration templates first.

```sh
python3 -IB install.py --init-config
```

[Fill in your private settings](CUSTOMIZE.md) before continuing. Replace `Project-A` with your registered label. The preview checks the mounted share without writing to it. The install step can create the base and project directories, then writes, reads back and removes one tiny random test file. A missing, mismatched, read-only or unwritable share stops activation. A normal local directory cannot pass the mount check.

```sh
python3 -IB install.py --media Project-A --agents both
python3 -IB install.py --media Project-A --agents both --install
~/.local/bin/offload-media status Project-A
```

- **`active`** means the project passed setup and the configured mount is present. Check the actual destination for every export.
- **`inactive`** means no activation exists for this project. Leave its existing media workflow alone.
- **An error** means the destination needs attention. Stop the affected network export. Preserve the draft, check the mount and retry. An agent must never silently substitute a local path.

Repeat the media commands only for projects you choose. This works after a cache-only installation of the same revision. For a media-only setup, leave the Cargo path blank and workspace lists empty.

### Installed files

Optional `--units` links the systemd files without starting them. Use it on both the preview and installation commands if you intend to schedule checks. Stop on conflicts. The installer preserves private settings, accepts repeat installation of identical code and leaves existing commands in place.

| Location | Contents |
|---|---|
| `~/.local/share/offload-kit` | Runtime, launchers, unit templates and skill |
| `~/.local/bin` | Cache commands and media status, plus three creative commands after media setup |
| `~/.agents/skills/offload` and `~/.claude/skills/offload` | Optional links to the installed skill |
| `~/.config/offload-kit` | Private settings, notes and per-project verification records |
| `~/.local/state/offload-kit` | Private ledger, review registry, reuse index and logs |
| `~/.config/systemd/user` | Optional unit links |

Start a fresh agent session and check that the agent recognizes your chosen mode before relying on it.

## 3. Verify media routing and reuse

Substitute your label for `Project-A`. The first command previews the path and checks the mount. The next block creates two small permanent test files. Run it only in a test project. A failed allocation stops the block before any file is written.

```sh
~/.local/bin/creative-output Project-A studies Example
(
  set -eu
  tools="$HOME/.local/bin"
  first=$("$tools/creative-output" Project-A studies Example --create)
  second=$("$tools/creative-output" Project-A studies Example --create)
  test -n "$first" && test -n "$second" && test "$first" != "$second" || exit 1
  printf 'first\n' > "$first/preview.txt"
  printf 'second\n' > "$second/preview.txt"
  "$tools/creative-reuse" record Project-A "$first/preview.txt"
  "$tools/creative-reuse" match Project-A "$first/preview.txt"
  printf '%s\n' "$first" "$second"
)
```

Expect two different run directories and the first file's path as the match. Check both files from the share. A missing or mismatched mount must produce an error. Confirm the mount source locally before relying on it. Never test failure by unmounting a busy share.

For real work, pass the new path directly to the writer. For example, choose it in an export dialog or use the application's actual output option. Check for local staging and sidecar files. A helper can verify the mount when it allocates the folder. It cannot control another program after handing off a path. Keep the underlying unmounted directory unwritable to the account if you administer the mount.

### Reuse a completed result

```sh
~/.local/bin/creative-reuse match Project-A "$source_file"
~/.local/bin/creative-reuse lookup Project-A "$recipe"
~/.local/bin/creative-reuse record Project-A "$finished_file" --recipe "$recipe"
```

These are separate operations. Replace the variables with real paths. Before copying, `match` hashes the existing source. Before rendering, `lookup` hashes a complete single-output recipe. After checking the result, `record` registers its absolute NAS path and checksum. Omit `--recipe` for content matching alone. [See a recipe example](CUSTOMIZE.md#make-a-repeatable-job-reusable).

A lookup or match returns exit 0 and an existing path after verifying the actual bytes again, 1 for no match, and 2 for an error. The private SQLite index contains only registered outputs on this account and share. It stores hashes and paths, never a copy of the media. Matching is scoped to one project. Files in review folders are excluded. Two agents can both miss before either finishes. Assign one producer for identical requests.

Confirm the version, approvals, dependencies, permissions and lifetime before reusing a path. Keep mutable files independent. Register finalized outputs after closing writers. If a duplicate is reported, both files remain. The helper never deletes or links files and makes no claim about physical space saved.

### Manage disposable reviews

Before starting a disposable review, run `~/.local/bin/creative-review check` on the host. If a protected desktop process blocks visibility, see [optional review inspection](#optional-review-inspection). If the scan is incomplete, the tool cannot remove the review until visibility is restored. It cannot see remote writers or processes belonging to other accounts.

```sh
~/.local/bin/creative-review start Project-A FirstLook
~/.local/bin/creative-review list
```

Save the ID from standard error and the path from standard output. These runs have a private registry entry and a matching marker on the share. Keep only disposable outputs inside. The following actions take one exact ID.

| Action after `creative-review` | When to use it |
|---|---|
| `check ID` | Check an open review in place without saving approval or removing files |
| `hold ID` | A failure needs investigation |
| `reopen ID` | The owner has resolved a held issue |
| `keep ID` | Save the whole run permanently in place |
| `finish ID` | **Deletes that open review** only after the owner explicitly requests this for that exact ID |

Close all readers and writers, including on other machines. The local process check cannot see remote clients. Use the original account, share and project mapping. An unavailable marker, unexpected link, changed directory identity or incomplete process view can block cleanup. Investigate and preserve the files. A passing test never authorizes cleanup of a review.

### Upgrade the user tools first

Skip this section on a fresh install. The ordinary installer stops if an older runtime differs. The system observer and user tools are updated separately.

1. Pause new builds and review commands. Stop the Offload user timers and pressure watcher you enabled and let running jobs finish. Back up `~/.config/offload-kit` and `~/.local/state/offload-kit` together, preserving permissions. Keep automatic cleanup off during the upgrade.
2. From a separate checkout of this release, run the isolated tests. Archive the existing `~/.local/share/offload-kit` directory under a new name without overwriting an earlier backup. Leave the settings, registry, markers and existing command links in place.
3. Repeat the preview and install commands for [your setup](#2-choose-your-setup) with your original agent and unit options. For enabled media, use the existing project and mapping with `--media`. Confirm `offload-media status PROJECT` reports `active`. If installation stops, keep cleanup paused and restore the archived runtime to its original location before resuming work. Never mix revisions or run both copies.
4. Check `creative-review list` against existing records, follow the optional inspector steps below and check the build plan before resuming previously enabled jobs. Reload the user manager if using systemd units.

### Optional review inspection

Skip this if direct inspection works or you have no verified media destination. This option reuses the [optional system inspector](#optional-cache-inspection) and its existing account socket. Read the service permissions and risks there first. The review scope requires separate administrator approval. Cache inspection alone cannot check NAS reviews.

1. Use the same local workspace parent as the cache inspector. Choose the configured media base directly under your mounted NFS or SMB share. Substitute your actual paths below. Run from the complete Offload directory as your ordinary account.

```sh
/usr/bin/python3 -IB inspector/setup.py --scope "$HOME/Projects" --reviews /mnt/share/Creative
```

2. Inspect the preview. Only after the administrator approves this scope, install the change and select the review inspector. The installer recognizes the exact original 1.1.0 observer for upgrade. It refuses unexpected files and keeps the original cache scope and units. The review policy file under `/etc` contains the local media base path. The service accepts review queries only for a directory handle matching `PROJECT/04-Review/One-Time/REVIEW_ID` below it.

```sh
/usr/bin/python3 -IB inspector/setup.py --scope "$HOME/Projects" --reviews /mnt/share/Creative --install &&
  ~/.local/bin/creative-review use-inspector &&
  ~/.local/bin/creative-review check
```

3. For an existing open review, use `creative-review check ID` with its exact ID. This checks the current share, marker, registry, file tree and local process activity without recording approval. The service reports activity only. It never opens the requested NAS path or deletes files. A missing service, timeout, invalid selection or unknown result blocks removal. A process can open files after a scan, and other machines remain invisible. Stop writers and viewers on every machine before finishing.

**Only `creative-review finish ID` requests removal**, immediately and for one open ID. Issue that command only when the owner explicitly marks that review finished and asks for its disposable files to be removed. The command repeats the checks. A failed attempt stores no pending deletion. Removal is sequential. If interrupted during removal, preserve the remaining files and investigate before any new request. A held review needs an explicit reopen, then separate approval to finish. Saved reviews remain protected. The command itself expresses approval. It cannot tell a human from another program running under the same account.

The private selection lives in `~/.local/state/offload-kit/review-inspector-v1.json`. It is independent of cache selection and the cleanup schedule. If retiring the service, suspend finish requests, archive the review selection deliberately and confirm direct visibility before trying to finish again. Preserve all registry entries and review markers.

### When cleanup stops

The installer checks visibility during preview and installation. Recheck from a normal host shell with `~/.local/bin/offload-cache check-processes`. It leaves the ledger and reviews untouched. Exit 0 means the cache probe passed at that moment. Exit 1 means cache inspection is blocked. **Always read `review_complete` separately** before relying on review removal. The review scan defaults to direct inspection. A separate opt-in can use the same system service for a narrow review scope. Run `creative-review check ID` to verify the actual open folder and its marker. Close remote clients separately.

A protected process can deny inspection on a normal desktop. A container, a restricted process mount or a host without systemd as PID 1 can also fail the check. Keep using the build launcher. An over-budget build can run without incremental compilation. Never elevate the cleaner, change system privacy settings or exempt processes by name. For an ordinary systemd host with protected same-account processes, see [optional cache inspection](#optional-cache-inspection).

New review IDs end in 16 hexadecimal digits. New registry records and markers use format 2 and bind the review to the configured share and path. Older commands reject the new IDs. The current command also understands exact legacy records with 12-digit suffixes. These have no recorded share identity, so keep the original mapping. A successful read never grants deletion permission. Unknown fields, duplicate keys, unfamiliar versions and marker mismatches block changes. If a record is reported as protected, keep its metadata intact and check the original tool version and settings.

When upgrading, stop new cleanup requests and let running jobs finish. Back up settings, registry and ledger together. Keep the two helpers, `lib/offload_health.py` and `lib/offload_processes.py` from one revision. Check the installer preview for conflicts. A previous release cannot manage newer reviews safely. Never edit IDs or markers to downgrade.

## 4. Verify the build budget

Run the first plan after registration and before using the launcher. It inventories caches and updates the ledger without deleting cache contents. New discoveries start protected.

```sh
~/.local/bin/offload-cache plan
~/.local/bin/offload-cache list
# From a registered Rust workspace
~/.local/bin/offload-cargo check
~/.local/bin/offload-cargo check
~/.local/bin/offload-cache status
```

Repeat builds should reuse the same path. Check `logical_bytes` in `list` for small caches. The manager counts files by size, including linked paths. It shares the largest reservation for a given path and records actual growth when each build exits. A new cache reserves 2 GiB by default, then uses observed sizes. An over-budget request can run with incremental compilation disabled for that invocation. No quota limits total disk usage. Binaries, dependencies, other accounts and unwrapped commands can still consume space.

| Default | Behavior once enabled |
|---|---|
| 100 GiB | Combined estimated limit for this account’s registered workspaces |
| 75 GiB | Lower target when reclaiming eligible caches idle at least 12 hours under pressure |
| 6–12 hours | Consider only if still over budget. Stop once the request fits |
| Below 6 hours | Protected from pressure cleanup |
| 48 idle hours | Eligible for routine expiry |
| 30 minutes | Optional timer interval |

Only configured profiles under `WORKSPACE/target/PROFILE/incremental` are eligible. The manager checks Git status, the Cargo tag, file layout, pins, processes and locks. Unknown layouts stay in place. Missing or unsupported toolchain metadata can cause a build to run uncached. Custom target locations, cross-compilation, custom aliases, tools invoking Cargo internally and nonstandard filesystems require separate validation.

Use `offload-cache pin /absolute/workspace` before long-running work. Use `offload-cache unpin /absolute/workspace` only when the owner releases the pin. A `.offload-keep` marker in a workspace also protects it.

## 5. Optional automatic cleanup

Inspect `plan`, `list` and the private configuration first. A successful plan command can still report a hold. Check `before.process_check.complete` and `held`. For a blocked scan, review [optional cache inspection](#optional-cache-inspection) before opting in. An empty plan on day one is expected. Review another plan once caches have aged. Leave cleanup off if the assumptions above do not match your environment.

**Setting `automatic_cleanup` to `true` permits irreversible removal of eligible incremental data at build admission and during a sweep.** That takes effect on the next invocation even without a timer. The next build may need to recompile. When disabled, `sweep` only previews. To add scheduled checks, repeat your installer command with `--units --install` if the unit links are missing. Then run the following as your normal user.

```sh
systemctl --user daemon-reload
systemctl --user enable --now offload-kit-cache.timer offload-kit-health.timer
systemctl --user status offload-kit-cache.timer offload-kit-health.timer
```

Optional for restricted agents sharing the same trusted user account, `systemctl --user enable --now offload-kit-cache-pressure.path` lets a host worker consider pending requests using the same guards. The worker runs with your user permissions. Leave it off if you do not want background admission checks. An unanswered request can run uncached. The timer runs while the user service manager is active and can catch up after a missed interval.

### Monitor cleanup

Run `~/.local/bin/offload-cache health` for a read-only report. Exit 1 means `issues` needs attention. With automatic cleanup enabled, the independent health timer checks every 15 minutes while the user manager runs. It flags a failed current cache check, a blocked or partial sweep, a missing or overdue sweep (75 minutes), a cache at 90% of budget, and local free space below 5 GiB or 5%, whichever is larger. The cache estimate comes from the last sweep.

| Report | Meaning | What to do |
| --- | --- | --- |
| `cache_check.complete` is false | Current cache inspection failed. | Check process visibility on the host. Keep held files in place. |
| `last_sweep.cleanup` is `blocked` or `partial` | The sweep stopped at `blocked_at`. A partial sweep removed some eligible caches before it stopped. | Check the preflight or workspace failure in `last-sweep.json` in the private state directory. |
| `last_sweep.cleanup` is `completed` | The sweep ran to completion. Individual protected or busy caches may remain. | Read the `held` and `removed` counts. Zero removals can be normal. |
| `last_sweep.final_check` is `incomplete` | The last observation failed after the cleanup decisions. | Check current visibility. This warning alone keeps exit 0. Never repeat a deletion to clear it. |

Only an explicit `unknown` from the authenticated cache inspector allows a retry. The client waits 100 ms, then 250 ms if needed. Retry replies must arrive within one second of starting the original query. The first attempt keeps its existing socket timeout. Each workspace retry checks the directory, Git state and cache again under the Cargo locks and asks for a fresh idle result. Unresolved uncertainty stops the pass. Busy workspaces stay protected. Socket errors, timeouts, unexpected replies, direct scans, review checks and deletions are never retried. `last_sweep.retries` counts extra queries by stage.

The monitor updates `~/.local/state/offload-kit/health.json`. It logs advisory `warnings` to the user journal and tries a desktop alert for changed `issues` or recovery if `notify-send` is installed. Unchanged issues trigger a reminder at most every six hours. Read `journalctl --user -u offload-kit-health.service` if desktop notifications are unavailable. Monitoring never authorizes deletion.

### Optional cache inspection

Use this only when a **direct host scan** cannot inspect protected same-account processes and the administrator accepts the extra trust involved. Direct checks remain the default. A separate read-only service can answer one cache query per connection. It cannot approve a review, see remote clients or establish that every future access is safe. Keep the Cargo locks, activity leases, Git checks, pins and file validation. Use private workspaces on a single-account machine.

1. Leave `automatic_cleanup` false during setup. Read the [observer](inspector/observer.py), [socket](inspector/observer.socket), [service](inspector/observer.service) and [setup program](inspector/setup.py). Pick a local parent directory below your home that contains the Git roots to inspect. Choose the narrowest suitable parent. A Git root equal to or outside that parent is ineligible.
2. From this folder, preview as your ordinary account. Substitute your own parent directory.

```sh
/usr/bin/python3 -IB inspector/setup.py --scope "$HOME/Projects"
```

3. **Administrator decision.** The separate installer uses sudo to place root-owned files and enable a persistent system socket. The short-lived service uses a separate dynamic identity with `CAP_SYS_PTRACE` and `CAP_DAC_READ_SEARCH`. These are powerful permissions. The code limits its answers to same-account activity in the approved workspace and optional review scopes. Kernel capabilities themselves are broader. Systemd restricts filesystem writes, networking, process tracing and memory access system calls. No capability is assigned to the Python executable, agents or cleaner. Use an administrator-reviewed copy and decline this option if that trust is inappropriate. The ordinary installer never starts this service.
4. After approval only, install and test the socket. This requires systemd, Linux procfs, sudo, system Python and root-controlled system directories including `/usr/local/lib`.

```sh
/usr/bin/python3 -IB inspector/setup.py --scope "$HOME/Projects" --install
~/.local/bin/offload-cache check-inspector
```

5. Setup checks idle, busy and idle again using a temporary directory and a short-lived process. Repeat just that test with `/usr/bin/python3 -IB inspector/setup.py --scope "$HOME/Projects" --check`. If the probe succeeds, select it for this installation with `~/.local/bin/offload-cache use-inspector`. Recheck `check-processes` and `plan`. The service checks a directory descriptor belonging to the authenticated caller against the approved scope. Each workspace is checked again while holding Cargo locks. A timeout, unexpected reply, missing socket or incomplete scan stops cleanup. The process snapshot can race with later activity. A quiet probe alone never establishes workspace eligibility.
6. Review any older eligible caches before enabling automatic cleanup in [Optional automatic cleanup](#5-optional-automatic-cleanup). Existing caches can qualify immediately. Keep the switch off if anything is unexpected.

The installer refuses differing files except for exact recognized older observers. The original 1.1.0 observer still requires explicit review scope approval to upgrade. To retire it, turn off automatic cleanup, stop your timers and let running jobs finish. Have the administrator disable `offload-inspect-UID.socket` with `systemctl disable --now`, replacing UID with your numeric account ID. Inspect the root-owned files listed by the preview before retiring them. Preserve the private `inspector-v1.json` selection until a deliberate return to direct mode. To return, with cleanup disabled, archive that file from `~/.local/state/offload-kit/` and verify the direct scan before opting in again.

## Pause or uninstall

Set `automatic_cleanup` back to `false` first. Disable the units you enabled with `systemctl --user disable --now offload-kit-cache.timer offload-kit-cache-pressure.path offload-kit-health.timer`. Let active builds and services finish. Stop invoking the wrapper and remove the optional instruction lines you added. Inspect the links listed in step 2 and unlink only those pointing into the installed runtime. Run `systemctl --user daemon-reload` after unlinking units. You can then retire the runtime folder. Preserve private notes, pins, registry and settings while reviews or references remain in use. No uninstall step requires touching media or build trees.

## Project renames and folder moves

If you use Project Registry, run `~/.local/bin/project-registry inspect NAME` and preview `~/.local/bin/project-registry audit` when a title, checkout or remote changes. Check the project ID, ledger key and media label. Stop on ambiguous ownership. Keep the old storage locations intact.

Keep the original physical label in the private configuration and during media activation. After activation the output, reuse, media status and review start commands accept registered aliases. Review IDs and prior paths stay unchanged. The optional registry can only add cache holds. Confirm the new path and pins separately before changing any cache allowlist. A registry never enables a share or authorizes review deletion.

This skill works independently without registry settings. With a registry, keep `~/.config/project-registry/projects.json` and its activation marker private. If a previously enabled registry is missing or invalid, restore the approved settings before retrying. Install the separate Project Registry skill only to manage those settings.

## Updating an existing inspector

Use this procedure for an already configured 1.2.x or 1.3.0 observer. The account, service, socket and policies must match. A new installation or a new review scope requires the separate procedure above. The host observer is a root-owned copy. Updating the user tools alone leaves the host copy unchanged.

From this directory, preview with the exact existing settings. Omit the reviews option on both commands for a cache-only installation. Inspect the files before running the second command in a normal host terminal.

```sh
/usr/bin/python3 -IB inspector/setup.py --scope "$HOME/Projects" --reviews /mnt/share/Creative
/usr/bin/python3 -IB inspector/setup.py --scope "$HOME/Projects" --reviews /mnt/share/Creative --update-observer
```

The updater accepts only recognized original bytes, stages and checks the replacement, then switches the observer atomically. It never starts a service, changes the memory limit, grants new permissions or enables cleanup. The existing socket launches a fresh observer on each request. Verification checks an idle directory, a real busy directory, idle again and the configured review scope. Run `offload-cache check-processes` to confirm client readiness. A failed previous sweep can remain in health output until the next scheduled pass.

When inspection ends with no reply, check the host log for the matching observer unit. Memory pressure, timeouts and service failures all block deletion. Never exclude the busiest process, sample descriptors, raise the limit as a first response or clear a hold from an earlier observation. Direct and service checks stream the handles. The optional `python3 -IB tests/test_observer.py --stress 400000` uses an isolated child and needs sufficient open-file allowance. The test caps process address space at 96 MiB. A separate systemd memory test includes kernel charges as well.
