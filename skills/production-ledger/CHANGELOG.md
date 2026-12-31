# Changes

## 1.1.1

- Reject conflicting session ownership on restore, bound archive reads and group recovery checks by project.
- Add explicit opt-in for the public Offload kit's local evidence. Stream build events and keep the existing boolean configuration scoped to its original sources.

## 1.1.0

- Added an optional, bundled reader for Project Registry schema 1. Resolve project aliases for reports and milestones. Preserve archive keys and existing assignments. Exclude missing, retired or replaced roots from new path matches. Use the registered physical label for Offload evidence.

## 1.0.0

- Added offline local Codex and Claude Code collection, explicit project routing, optional Git and Offload evidence, and private reports.
- Added optional archive verification, restore into an empty index, and a Linux user timer. The installer leaves collection disabled.
