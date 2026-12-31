# Project Registry

A project can change its title, repository address and checkout folder independently. Keep its generated ID, historical ledger key and physical media folder stable. This optional Linux skill works on its own. Offload 1.3.0 and Production Ledger 1.1.0 can read the same private file. Neither requires this skill.

## Start privately

Use Python 3.11 or newer, Git at `/usr/bin/git` and an ordinary account. The tests use disposable directories and a simulated GitHub client. Run these commands in this directory.

```sh
python3 -IB tests/check.py
python3 -IB install.py --agents both
python3 -IB install.py --agents both --install
~/.local/bin/project-registry init --from-ledger --from-offload
```

Omit either import flag if you do not use that client's private configuration. Use `init` without flags to start empty. Inspect both configuration files first. Use account-owned settings directories with mode 700 and files with mode 600. Only combine identical labels when they represent one project. Ledger roots take precedence for shared keys. Offload-only paths do not expand the ledger's collection scope. An existing installation with different code requires a reviewed upgrade. Run the installer with `--agents none` for just the command.

When the proposed count and the sources are correct, repeat the same initialization with `--apply`. This creates `~/.config/project-registry/projects.json` and an `enabled` marker. Both clients start using the registry on the next invocation. Back up this directory privately. It contains paths, titles, local file identities, commit IDs, repository identifiers and change history. Keep it out of public Git.

## A title change

For an empty registry, register one project with the stable key `example`. Use `--media Studio` only if Studio is already its configured physical label. Registration never enables a share or starts collection. For an existing project start with inspect.

```sh
project-registry register example --media Studio
project-registry register example --media Studio --apply --if-revision 1
project-registry inspect example
project-registry rename example 'New Title!'
project-registry rename example 'New Title!' --apply --if-revision 2
project-registry inspect 'New Title!'
project-registry history
project-registry undo 3
```

Use the current revision in your own commands. The preview shows the proposed next revision. The old title, key, ID, explicitly approved aliases and physical label resolve to the same record. `alias KEY NAME` adds a spelling. `bind-media KEY LABEL` sets a previously empty label. Choose the exact configured label. A replacement or merger of physical folders requires an independent migration. Run a read-only Offload destination check and a Ledger report after applying changes.

## Distinguish a folder move from another checkout

| Situation | Preview | What the tool verifies |
|---|---|---|
| Find unresolved paths | `project-registry audit --scan ~/Projects` | Registered roots and nearby Git checkouts up to five levels deep. Stops at each repository. |
| Changed GitHub address | `project-registry refresh KEY` | Records the current GitHub numeric ID and canonical name after a local identity and ancestry check. |
| First checkout for a record with no roots | `project-registry add-root KEY ~/Projects/Example` | Explicit local path. Confirm the scope before collecting. |
| Renamed local checkout | `project-registry move KEY ~/Projects/Old ~/Projects/New` | Old path absent, same directory and Git entry, same recognized origin, recorded commit still in history. |
| Additional clone | `project-registry link KEY OLD NEW --github` | Original present, previously verified GitHub ID, unique owner and recorded commit in the new history. |
| Verified replacement at the same path | `project-registry rebind KEY PATH --github` | Previously recorded GitHub ID and ancestry after a restore or fresh clone. |

Only `refresh` and explicit `--github` checks contact GitHub via the signed-in `gh` CLI. They send recognized repository names, including private names when present. Use only on approved trees. Capture the ID with `refresh` **before** moving across filesystems. Then use `move ... --github`. A changed ID, unrelated fork, absent anchor or shared identity can prevent an automatic match. No fetches or Git remotes are changed. Local checks cannot prove ownership or detect all in-place changes. A read-only `repair --dry-run` prints the audit. Review candidates individually.

## Recovery and limits

- All metadata edits default to preview. Apply with a current revision after writers stop. Settings use a local lock, atomic replacement and private permissions. If a client or build is busy, retry later. No command renames folders or rewrites archived events.
- Missing, replaced or retired roots stop automatic path attribution. Existing session assignments remain. Explicitly verify and recover missing root metadata from a private backup when no trusted ID exists. A copied registry on another machine needs an identity audit before collection resumes.
- Offload still enforces media activation, exact scope and the original review rules. Recheck pins and separately approve the new path in any cache allowlist. Historical pins continue protecting corresponding moved paths. Keep inactive mappings and old aliases until all consumers are verified.
- `undo REVISION` restores the latest eligible record snapshot. Restore the original checkout first for a move. Registration and undo themselves cannot be undone this way. This does not reverse any subsequent outputs. Restore the private snapshot for older revisions after reviewing intervening edits, pins and client versions. Never remove the marker to bypass an error. Back up again after every accepted change.
