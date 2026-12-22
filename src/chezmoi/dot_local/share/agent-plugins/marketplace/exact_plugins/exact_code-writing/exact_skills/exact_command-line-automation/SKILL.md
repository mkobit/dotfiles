---
name: command-line-automation
description: Use when planning or changing automation that may need a script or command-line helper. Choose among existing commands, Mise tasks, shell, and Python. Skip for routine runs of existing commands or tasks.
---

# Command-line automation

- Before you write a script, check if an existing command or Mise task can do the job. Use Mise to coordinate multiple steps.
- If you need a new shell script, use POSIX `sh` with `#!/bin/sh` and keep the script under 50 lines.
- If you need Python, use `argparse` for scripts that use only the standard library. Use Click when uv manages the script's dependencies.
- Give each script one purpose and keep business logic to a minimum. Prefer documented, named command-line flags over environment variables for script configuration.
