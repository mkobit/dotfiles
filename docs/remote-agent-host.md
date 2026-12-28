# Keep a WSL host available for remote agents

Chezmoi can run `claude remote-control` as an opt-in systemd user service. The service runs in auto mode and restarts the server after it exits.
Two Windows settings keep WSL running and start it after a restart. Set them by hand, one time on each PC.

User lingering is not necessary. WSL opens a login session for the default user when the distribution starts, and that session starts the user services.

## Set up the service

1. In the repository that remote sessions will use, run `claude remote-control --spawn worktree` in a terminal. Accept the trust and Remote Control questions, then stop it with Ctrl+C. The service cannot answer these questions.
2. Run `chezmoi init` and answer yes to the remote control question. To use a different repository, set `directory` under `[data.remote_agent_host]` in the chezmoi configuration file. Later `chezmoi init` runs keep the value.
3. Run `chezmoi apply ~/.config/systemd`.
4. Run `systemctl --user daemon-reload`, then `systemctl --user start claude-remote-control.service`. The service also starts each time WSL starts.

## Set up Windows

1. In [WSL Settings](https://learn.microsoft.com/windows/wsl/wsl-config) or `%UserProfile%\.wslconfig`, turn off the idle shutdown. systemd services alone [do not keep WSL running](https://learn.microsoft.com/windows/wsl/systemd). Chezmoi replaces `.wslconfig` when its own WSL values change, so examine this setting after such a change.

   ```ini
   [general]
   instanceIdleTimeout=-1
   ```

2. In PowerShell, make WSL start when you sign in:

   ```powershell
   Set-ItemProperty HKCU:\Software\Microsoft\Windows\CurrentVersion\Run WSLRemoteAgentHost 'C:\Windows\System32\wsl.exe --exec /bin/true'
   ```

3. Save your work, then run `wsl.exe --shutdown`. This stops all agents and terminals in WSL. Open WSL again.

## Examine the service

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

Answers persist, so set `enabled = false` under `[data.remote_agent_host]` in the chezmoi configuration file. Then remove the service:

```bash
systemctl --user disable --now claude-remote-control.service
rm ~/.config/systemd/user/claude-remote-control.service
chezmoi apply
```

In PowerShell, remove the sign-in entry:

```powershell
Remove-ItemProperty HKCU:\Software\Microsoft\Windows\CurrentVersion\Run WSLRemoteAgentHost
```
