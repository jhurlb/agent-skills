# Customize your setup

Keep the shared skill small. Give each agent the same private routing notes, and put enforceable paths and limits in configuration. Only distribute the original examples. Keep the installed settings, state, logs, mount details and job manifests private.

## Connect one project first

1. **Cache-only users can skip only the mount lookup.** Leave the mount and source empty, then complete steps 2–4. For media setup, on the machine that will write files, look at the existing mount. Run `findmnt -T /srv/example-share -o TARGET,SOURCE,FSTYPE` with your actual directory. Use the exact network mount point and source reported by Linux. Do not copy mount options or credentials. The example host is deliberately invalid. This starter expects NFS or SMB mount names without whitespace and no symlinked mount point.
2. Pick a stable label such as `Project-A`. It becomes the top-level project name. Use letters, digits, underscores or hyphens, starting with a letter or digit. Use `[]` for media-only projects.
3. For Rust, run `type -a cargo` to find the real executable or rustup proxy. Use its absolute path and keep the name `cargo`. Avoid other wrappers. Register each local directory containing the workspace's top-level `Cargo.toml`, including active worktrees. Use real paths below your home on the same local filesystem. Avoid symlinked directories.
4. Edit `~/.config/offload-kit/config.json`. Keep the file private with `chmod 600 ~/.config/offload-kit/config.json`. The example below illustrates the layout. Supply your actual values in the installed copy.

```json
{
  "media": {
    "mount": "/srv/example-share",
    "source": "files.example.invalid:/projects",
    "folder": "Creative"
  },
  "projects": {
    "Project-A": ["~/Projects/example", "~/Worktrees/example-alternate"],
    "Project-B": []
  },
  "cache": {
    "cargo": "/usr/bin/cargo",
    "profiles": ["debug"],
    "budget_gib": 100,
    "target_gib": 75,
    "initial_gib": 2,
    "expiry_hours": 48,
    "preferred_hours": 12,
    "minimum_hours": 6,
    "automatic_cleanup": false
  }
}
```

For an SMB share the source may look like `//files.example.invalid/projects`. For cache-only use, leave the mount and source empty. For media-only use, leave the Cargo path empty and use empty workspace lists. Run `~/.local/bin/offload-cache plan` again after editing the workspace list. Before retiring a workspace, inspect its pins and remaining caches. Removing it from the list takes it out of management. Keep a project label and share stable while any reviews are open.

## Teach the agents how your tools work

Edit `~/.config/offload-kit/PERSONAL.md`. Start with the examples and replace these details.

| Detail | Where to find it | How an agent should use it |
|---|---|---|
| Repository and worktrees | `git rev-parse --show-toplevel` and `git worktree list` | Match the current checkout to one label. Use only non-secret paths |
| Output option | A tool's help, project scripts or export dialog | Pass the run folder into the producer. Check sidecars, previews and intermediate encodes |
| Dependencies | Project files, edit timelines and build scripts | Leave input paths intact. Keep related sequences together |
| Review settings | Test runner documentation and report paths | Direct one-time output to the review folder and hold failures |
| Approval and reuse | Private decision log, revision and exact run path | Confirm version, retention, permissions and related files |
| Protected work | Long-running jobs and worktree owners | Use an actual cache pin and record who can release it |

For example, a private entry might say “For Project-A, use the renderer’s `--output-dir` for studies. Pass `REPORT_DIR` to the test runner for disposable screenshots. Keep the texture source tree in place. Use the approved run linked in the release notes.” Replace these fictional options with verified ones. Never paste API keys, passwords or authentication cookies.

If you use global agent instructions, append this short reminder to your own `~/.codex/AGENTS.md` or `~/.claude/CLAUDE.md`, keeping existing instructions intact.

> Use Offload only within its configured scope. Keep normal creative destinations for inactive projects. Use a verified share for explicitly enabled projects and the local cache launcher for registered Rust workspaces. Report any failure of an enabled share. Never expire reviews automatically.

Start fresh sessions and ask each agent to name the matching label, output option and protected inputs without writing anything. Then give them separate small test runs with the same filename. Check that both writers honored their destinations. When an editor launches Cargo internally, set its Cargo executable to the full path to `offload-cargo` if the editor supports it. The installer never shadows the system `cargo` command.

## Make a repeatable job reusable

A recipe is an ordinary file describing one reproducible result. Save a stable, complete description privately alongside the job. Use actual values from your workflow in place of every example field.

```json
{
  "output_role": "front-preview",
  "source_revision": "exact-revision",
  "input_checksums": ["full-input-digest", "full-dependency-digest"],
  "renderer": "exact-version",
  "model": "exact-model-version-and-checksum",
  "seed": 17,
  "settings": {"width": 1024, "height": 1024, "format": "png"}
}
```

`lookup` hashes the exact recipe bytes. Preserve ordering and formatting. Exclude timestamps and run paths unless they change the output. Include every input that can change the result. Use a separate recipe per output. If the job is stochastic, depends on changing services or must produce a new take, skip recipe lookup. You can still use `match` for an existing file. The helper cannot verify the completeness of a recipe.

In a deterministic pipeline, look up the recipe first. On exit 0, inspect the returned file and its approval. On exit 1, allocate a new directory and render directly there. On other errors, stop and investigate. After validating the new file, use `record` with the exact recipe used. A later request for the same result can reuse the verified path. A new export for another consumer may still need its own copy.

## Choose your own cache budget

- Record local available bytes with `df -B1 --output=avail "$HOME"`. Leave room for the OS, binaries, nonincremental outputs and the largest expected concurrent builds. Use only the remaining headroom for incremental caches. All registered projects under one account share that amount.
- Keep cleanup disabled while measuring several representative projects. Check `offload-cache list` after a first build and a repeat build. Use typical larger first-build sizes for `initial_gib`. Hard links, compression and snapshots make per-path totals differ from physical space.
- Keep `target_gib` below `budget_gib` and `minimum_hours < preferred_hours < expiry_hours`. Use profile directory names such as `debug`. Add a custom profile only after confirming the incremental layout with `plan`. A 30-minute schedule cannot enforce a hard cap.
- A held cache is a reason to inspect the worktree, process list, Cargo version and lock layout. Preserve the checks. Use a longer minimum if you rebuild working copies throughout the day. If many builds run uncached, inspect pins, concurrent requests and actual disk headroom before increasing the limit.

## Measure your own Offload result

For older media, inventory dependencies, classify tracked files and active inputs, verify checksums after copying, reopen projects through their normal paths and keep a rollback copy until recovery is proven. The starter has no bulk move or deletion command. Before retiring verified copies with separate authorization, record local available bytes. Repeat after disk activity settles. Subtract the first measurement from the second and divide by 1,073,741,824 for net GiB. Other disk activity can affect the result.

Track new work separately. Over a representative week, total new files written directly to the share, account for local staging and count verified reuses. Distinguish repeated content by checksum from physical space actually recovered. Review snapshots, retention and backups on the storage system separately.
