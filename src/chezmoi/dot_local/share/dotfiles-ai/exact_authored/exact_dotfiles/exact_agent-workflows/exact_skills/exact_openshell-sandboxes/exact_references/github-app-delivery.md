# GitHub App delivery

See [GitHub App token brokerage](https://github.com/mkobit/dotfiles/blob/main/docs/designs/sandbox-github-app.md) for the runtime-neutral key custody, scoping, and merge-separation design, and [Enroll a GitHub App key](https://github.com/mkobit/dotfiles/blob/main/docs/openshell-bootstrap.md#enroll-a-github-app-key) for Gateway secret setup.

## Key custody and provider refresh

- Manage the Gateway workspace secret (`github-app-key`) on the host with native `openshell secret` commands.
- Never copy `~/.config/github-apps/*.pem` or human signing keys into a worker guest.
- Configure the Gateway's built-in `github_app_installation` refresh strategy (`refresh_before: "300s"`, `max_lifetime: "3600s"`) scoped to the single target `repository_ids` and minimal permissions (`contents`, `pull_requests`, `checks`).
- The guest receives only a placeholder `GITHUB_TOKEN`; the Gateway substitutes the real bearer token on allowlisted L7 endpoints.

For a task shorter than one hour, a provider that holds one minted token is sufficient and leaves no writer on the Gateway:

```sh
GITHUB_TOKEN=$(github-app-mint-token --repo "$repo" --profile author) openshell provider create --name "github-$task" --type "$profile" --credential GITHUB_TOKEN
```

Delete this provider after the task.

## L7 policy and merge separation

- Default to read-only Git access (`src/openshell/policies/dotfiles/github-read-only.yaml`).
- Attach `src/openshell/policies/dotfiles/github-push.yaml` or a per-repository authoring policy only when push or PR creation is authorized for the task.
- Keep merge routes disabled in worker policies unless that exact PR's merge is explicitly authorized.
- Publish final branch commits through the GitHub API when GitHub-managed `Verified` App signatures are required.

## Audit logs before teardown

`openshell logs <sandbox> --source sandbox` returns `sandbox not found` after `openshell sandbox delete`.
Capture any required sandbox logs before deleting the guest.
