# Agent Skills

Four independent skills for people working with AI agents across projects. Each folder contains its own instructions, tools, tests and change history. Pick the one you need.

| Skill | What it helps you do | Before you install |
|---|---|---|
| [Offload](skills/offload/README.md) | Route new creative work to a verified network share or give local Rust builds one cache budget. | Linux. Without a NAS or other writable NFS or SMB share, choose cache-only mode for Rust. If neither applies, skip it. |
| [Article Editor](skills/article-editor/README.md) | Check a study’s evidence, sharpen the writing, choose helpful visuals and catch private details before publication. | Use the instructions directly. Optional offline checks use Python. No storage setup required. |
| [Production Ledger](skills/production-ledger/README.md) | Reconstruct Codex and Claude Code usage, record milestones and export project reports without invoking an AI model. | Linux and Python. Start locally. Review access to session records and verify a private share before enabling archive sync. |
| [Project Registry](skills/project-registry/README.md) | Keep a consistent identity through title changes, GitHub renames and local moves. | Optional Linux command. Local by default. Review candidates before applying changes. |

## Start with one folder

Open a guide above, review the files and keep the selected directory together at one revision. There are no cross-skill dependencies. Use Offload's installer for its commands. Article Editor can be copied directly into a skills directory.

If you are asking an agent to evaluate a skill, give it the folder link and try this prompt.

> Read the instructions and scripts in this folder. Explain whether the skill fits my setup, which files it can read, write or remove, and how to try it on a small example. Point out any requirements I might be missing. Give me a plan only. Do not install anything, execute code or change files.

## Updates and privacy

Check the change history in the relevant folder before updating. Test each skill on its own. If a fix applies to both, update and verify each copy separately. Keep local settings, private terminology, learned preferences, project files and generated reports outside this repository.
