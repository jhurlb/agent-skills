# Private Offload notes

Edit the installed copy. Keep this file outside repositories and shared downloads.
The JSON file controls paths and limits. Only route media after project activation. Cache-only users should omit the media examples. These notes tell an agent how to use them.

## Project-A

- Match the project by its repository or working directory. Include alternate worktrees here and register each Cargo workspace root in config.json.
- Route preview renders to studies and approved deliveries to exports.
- The example renderer accepts --output-dir. The example test runner reads REPORT_DIR. Replace both examples with your tools’ actual output controls and list any sidecar or staging settings.
- Leave source models, input audio, project files and linked reference folders in place. List other paths a build, editor or gallery still reads here.
- Record the approved revision and its exact run folder here or link to your private approval log.
- Keep a failed review on hold until resolved. Only the owner can authorize finishing and deleting a specific review.
- Record any long-running builds here and apply a real pin with offload-cache pin. A note alone cannot protect a cache.

## Project-B

Replace this section with another project's routing instructions or remove it and its JSON entry. Never put passwords, tokens, connection strings with credentials or private keys in these files.
