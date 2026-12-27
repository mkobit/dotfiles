# Keep a WSL host available for remote agents

This opt-in setup keeps WSL running after all terminals close, and starts Claude remote control when WSL starts.

## What chezmoi configures

| Part | Function |
| --- | --- |
| `instanceIdleTimeout=-1` in `.wslconfig` | Stops WSL from shutting down an idle distribution. systemd services alone [do not keep it running](https://learn.microsoft.com/windows/wsl/systemd). |
| `WSLRemoteAgentHost` in the Windows `HKCU` `Run` key | Starts the default distribution when you sign in to Windows. |
| `claude-remote-control.service` | Runs `claude remote-control` in auto mode and restarts it after it exits. |

User lingering is not necessary. WSL opens a login session for the default user when the distribution starts, and that session starts the user services.

## Set up a machine

1. In the repository that remote sessions will use, run `claude remote-control --spawn worktree` in a terminal. Accept the trust and Remote Control questions, then stop it with Ctrl+C. The service cannot answer these questions.
2. Run `chezmoi init` and answer yes to the remote control question. To use a different repository, set `directory` under `[data.remote_agent_host]` in the chezmoi configuration file. Later `chezmoi init` runs keep the value.
3. Run `chezmoi diff`. Make sure that the `.wslconfig` values are correct for this machine, because apply replaces the full file. Then run `chezmoi apply`.
4. Save your work, then run `wsl.exe --shutdown` from Windows. This stops all agents and terminals in WSL. Open WSL again.

Examine the service:

```bash
systemctl --user status claude-remote-control.service
journalctl --user -u claude-remote-control.service
```

Do not run a second `claude remote-control` in the same directory.

## Manual steps that remain

- **After a Windows restart:** sign in to Windows. WSL does not start before sign-in.
- **Windows sleep:** chezmoi does not change power settings. Agents are not reachable while Windows sleeps. Run `powercfg /q SCHEME_CURRENT SUB_SLEEP` to see the sleep timers.
- **Permission prompts:** a remote session waits until you answer a prompt. Rules with `ask` in the [command approval policy](chezmoi-authoring.md#command-approval-policy) stop unattended work even in auto mode. Turn on **Push when actions required** in Claude `/config` to get prompts on your phone.
- **Session recovery:** Claude brings sessions back for [about four hours](https://code.claude.com/docs/en/remote-control#resume-sessions-after-stopping-the-server) after the server stops.

## Other agents

- **AGY:** `agy remote-control start` installs and enables its own systemd user service. That service starts with WSL.
- **Codex:** no start method is configured. Remote control is not tested, and its daemon does not start again after a restart.

## Turn it off

Answers persist, so set `enabled = false` under `[data.remote_agent_host]` in the chezmoi configuration file. Then remove the deployed parts:

```bash
systemctl --user disable --now claude-remote-control.service
rm ~/.config/systemd/user/claude-remote-control.service
/mnt/c/Windows/System32/reg.exe delete 'HKCU\Software\Microsoft\Windows\CurrentVersion\Run' /v WSLRemoteAgentHost /f
chezmoi apply
```
