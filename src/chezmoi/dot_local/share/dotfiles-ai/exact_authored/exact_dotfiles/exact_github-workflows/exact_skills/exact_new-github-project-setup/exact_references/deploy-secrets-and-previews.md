# Deploy secrets and PR previews

GitHub lets a workflow on any pushed branch read repository-level secrets.
A build step that runs pull request code with a deploy token in its environment can leak that token.

Use these rules to isolate deploy secrets and preview deployments.

## 1. Environment-scoped deploy secrets

- Store deploy secrets in a GitHub Environment with a custom branch policy that allows only `main`.
- Keep zero repository-level deploy secrets.
- Never ask for or handle a secret value. Give the user the command to run in their own terminal:

```bash
gh secret set SECRET_NAME --env ENV_NAME
```

## 2. Narrow token scope and expiry

- Limit each deploy token to one resource and set an expiry date.
- For Cloudflare Workers, create an account token with **Specified Workers**, **Individual Workers Editor**, scoped to one Worker.
- Do not add the account-wide **Workers Editor** permission.

## 3. Separate build and deploy steps

- Build in a step that receives no deploy token.
- Pass the deploy token only to the deploy step.
- Do not set `build.command` in the Wrangler config, because Wrangler executes it with the token in the environment.
- Use `bunx --no-install` when running local tooling in the deploy step.

## 4. Two-workflow PR previews (`pull_request` + `workflow_run`)

- The `pull_request` workflow builds with no secrets and uploads the output as an artifact.
- A `workflow_run` workflow running from `main` downloads that artifact as data and deploys it.
- The `workflow_run` workflow must never check out or execute pull request code.

## 5. Preview approval gate

Deploy a preview only when one of these holds:

- The PR comes from the owner's branch in the same repository, or
- A maintainer added the `preview-approved` label after the latest push.

## 6. No `pull_request_target`

- Do not use `pull_request_target` (GitHub blocks it by default on public repositories).
- To handle label and close events, use a workflow with no secrets that only signals the event, and trigger the privileged preview workflow from it with `workflow_run`.

## 7. Cloudflare Workers preview config

- For static sites, use `wrangler preview --name pr-N` on the same Worker, with `preview_urls = true` and a `previews` block in the Wrangler config.
- No second Worker or second token is necessary for a static site. Re-evaluate this design if a site stores user data.

## 8. Migration sequence to environments

When moving an existing repository from repository-level deploy secrets to environment-scoped secrets:

1. Create the `main`-only Environment and ask the user to set the new secrets with `gh secret set NAME --env ENV`.
2. Run and verify one deploy using the new Environment.
3. Delete the old repository-level secrets.
4. Revoke the old token.

## Reference files and sources

- Reference implementation: `.github/workflows/preview.yml`, `preview-signal.yml`, and `deploy-web.yml` in `mkobit/ublock-ux-filters`.
- [Cloudflare Workers previews](https://developers.cloudflare.com/workers/previews/)
- [Cloudflare Workers authorization](https://developers.cloudflare.com/workers/authorization/workers/)
- [GitHub `workflow_run` event](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#workflow_run)
