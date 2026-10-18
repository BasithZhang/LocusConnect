# Reusable cloud setup

The cloud instance uses `/workspace/LocusConnect`, Python 3.12, a local `.venv`, and pinned requirements. `scripts/install.sh` has been executed and repeated; `scripts/start.sh` has started the actual server. Chromium is provided by the cloud image for optional browser QA. Node is used for an optional JavaScript syntax check; the application has no npm dependencies.

The configuration draft needs `install_script` (install pinned development dependencies and run the Python suite) and `start_skill` (restart one local fog server, verify HTTP state and the actual WebSocket/UI). It needs no new secrets or runtime variables, and the existing package-manager network preset covers installation. No new domains are required.

The prepared filesystem retains source, `.venv`, and evidence; running processes do not survive publication/restoration. Future tasks use the existing isolated checkout without creating a Git worktree unless explicitly requested. A saved configuration draft does not execute scripts, publish a snapshot, push Git commits, or prove fresh-task restoration.

Draft persistence: **confirmed saved**, with `install_script` and `start_skill` written. No repository membership, secrets, variables or network settings were changed. The save response has `requires_publish: true`. Review and save these changes in environment settings, then publish the environment to create its reusable snapshot. This task has not published it or validated restoration in a fresh task.
