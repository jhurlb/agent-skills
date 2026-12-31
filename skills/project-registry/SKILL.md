---
name: project-registry
description: Use when a project changes title, a Git repository or checkout moves, a new clone appears, or Offload and Production Ledger disagree about a project. Audit identities locally and preview reversible metadata changes.
---

# Project Registry

1. Run `~/.local/bin/project-registry inspect NAME` and `~/.local/bin/project-registry audit`. Treat the report as private. If the registry is absent, see [setup](README.md). Never initialize over missing or damaged settings.
2. Match the owner's intent. Use `rename KEY TITLE` for the display title, `alias KEY NAME` for another name, `move KEY OLD NEW` for an already relocated checkout and `link KEY OLD NEW --github` for an additional checkout. Use `refresh KEY` only with permission to look up repository metadata on GitHub. A remote redirect can coexist with an unchanged local folder.
3. Inspect the preview, immutable ID, ledger key, physical media label, affected workspaces and active pins. Stop on a collision, fork, missing evidence, overlapping scopes or unresolved shared history. Never infer ownership from a name alone. Explain any newly included collection scope before applying it.
4. For an authorized change only, repeat with `--apply --if-revision N` where N is the current revision from inspect. Check the result through both clients that are installed. Preserve review IDs, pins and local build protections. A move never enables cache cleanup in a new workspace. Avoid moving an active checkout.
5. Keep the updated owner-only registry in the owner's private configuration backup. Review `history` and preview `undo N` for the latest eligible change. Never move a NAS directory, edit archive batches, merge histories, finish a review, or remove data as part of identity repair.

Propose recurring discrepancies as isolated regression tests. Keep personal labels and machine settings out of the distributable skill.
