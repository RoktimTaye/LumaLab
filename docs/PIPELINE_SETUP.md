# LumaLab: fresh free deployment and release pipeline

This guide replaces the old Railway pipeline. Target stack: React/Vite on Cloudflare Pages, FastAPI in a Docker container on Render Free, Neon Postgres, GitHub Actions, and Playwright CLI. It covers a fresh `QA → staging → production` release path and keeps the staging and production data stores separate.

**Cost and reliability:** this can run at $0 while each provider's current free limits and your usage allow it. No provider promises lifetime free hosting. Render says its Free web services are not for production; they sleep after 15 idle minutes, take about a minute to wake, lose local files when stopped, and share 750 active service-hours across a workspace. A cold API and temporary image loss on restart are expected. Do not use this plan for important user data or uptime commitments. See [Render Free limits](https://render.com/docs/free), [Cloudflare Pages limits](https://developers.cloudflare.com/pages/platform/limits/), [Neon Free pricing](https://neon.com/pricing), and [GitHub Actions billing](https://docs.github.com/en/billing/concepts/product-billing/github-actions).

## 1. Clean start

The Railway-only release controller has been removed from the working tree. Keep the application code, Neon migration runner, existing CI checks, API-only Dockerfile, free-tier image limits, and split-host Playwright smoke suite. Do not delete old production data or stop an old service until the replacement passes verification and you have decided how to handle its data.

Before publishing this cleanup, review the Git changes. The GitHub remote is not changed by editing this checkout. After review, commit the cleanup and this guide; then push it to the public repository.

In GitHub, remove the old repository variable `LUMALAB_RELEASE_ENABLED`, old `LUMALAB_DEPLOYMENT_TARGET`, Railway deployment secrets, and obsolete `staging`/`production` environment values that contain Railway tokens or URLs. Keep environments if desired, but replace their contents with only the new provider-specific values below. In Antigravity, disable and delete any scheduled Railway release automation. The current local Antigravity skill/prompt for Railway has also been removed.

## 2. Provider setup

Use the public default branch `main`. Keep the repository public to avoid GitHub Actions' private-repository minute/storage quotas. Standard GitHub-hosted runners are free for public repositories. Do not use self-hosted runners, larger runners, paid scanners, or paid build add-ons.

### Neon: two isolated branches

Use the existing Neon project. Create a `staging` branch and keep the current production branch as `production`. Confirm the branches have distinct endpoint IDs. For each branch, store two TLS-enabled connection strings:

| Name | Purpose |
| --- | --- |
| `DATABASE_URL` | Pooled URL (`-pooler`) with a least-privilege application role. This is used by FastAPI at runtime. |
| `DATABASE_DIRECT_URL` | Direct, non-pooler URL for the schema owner; used only by the CI migration and seed jobs. |

Never copy production data into public test logs or test fixtures. Do not configure `DATABASE_DIRECT_URL` on either running Render service. The app startup path can run bootstrap migrations when that variable is present; migrations should instead be a deliberate CI step before deploying the matching app build.

### Render: two API services

Create a Render Blueprint from the repository `render.yaml`. It declares **two separate Free web services**, `lumalab-api-staging` and `lumalab-api-production`, each linked to `main` and built with `deploy/Dockerfile.api` from repository-root context. Apply the Blueprint and confirm both services show the Free plan. Do not provision a Render database, persistent disk, worker, or paid add-on.

For both services, turn off provider auto-deploys. GitHub must trigger a specific commit only after QA. Configure `/api/v1/health` as the health check and leave the Docker start command and single Uvicorn worker unchanged. Set these service values:

| Render setting | Staging | Production |
| --- | --- | --- |
| `DATABASE_URL` | Neon staging pooled URL | Neon production pooled URL |
| `ALLOWED_ORIGINS` | JSON list containing the exact staging Pages origin | JSON list containing the exact production Pages origin |
| Resource profile | Keep all values from `render.yaml` | Keep all values from `render.yaml` |
| `DATABASE_DIRECT_URL` | Leave unset | Leave unset |

Record each service's deploy hook URL, service ID, and public `onrender.com` origin privately. The deploy hook URL and Render API key are secrets.

### Cloudflare Pages: staging and production sites

Create two Pages projects using Git integration, for example `lumalab-staging` and `lumalab-production`. Configure each with:

- Root directory: `frontend`
- Build command: `npm ci && npm run build`
- Build output: `dist`
- Node.js: `22`
- `VITE_RESOURCE_PROFILE=free`

After the projects exist, disable automatic production and preview deployments in both projects so a push cannot bypass QA. Use Wrangler in GitHub Actions to upload the commit that passed tests. Cloudflare does not let a Git-integrated project switch later to Direct Upload, but it does allow Wrangler deployments after automatic builds are disabled; see [Cloudflare Git integration](https://developers.cloudflare.com/pages/configuration/git-integration/). Make the staging and production Pages domains stable before setting their corresponding Render `ALLOWED_ORIGINS` values. Configure each project's SPA fallback so `/studio` serves the React app.

Vite embeds `VITE_API_BASE_URL` at build time. The value is the API origin only, such as `https://lumalab-api-staging.onrender.com`, with no `/api` suffix. The client adds `/api/v1/...` itself. Do not put credentials in any `VITE_*` value; frontend build variables are public.

## 3. GitHub environments and secrets

Create GitHub Environments with these exact names: `staging` and `production`. Restrict both to the `main` branch. Add the values in each environment:

| Secret or variable | Staging | Production |
| --- | --- | --- |
| Secret `DATABASE_URL` | Staging Neon pooled URL | Production Neon pooled URL |
| Secret `DATABASE_DIRECT_URL` | Staging Neon direct owner URL | Production Neon direct owner URL |
| Secret `RENDER_DEPLOY_HOOK_URL` | Staging service hook | Production service hook |
| Secret `RENDER_API_KEY` | Render API key used to poll a specific deploy ID | Same key, or a separate key if available |
| Variable `RENDER_SERVICE_ID` | Staging service ID | Production service ID |
| Variable `API_BASE_URL` | Staging `onrender.com` origin | Production `onrender.com` origin |
| Variable `PAGES_PROJECT_NAME` | `lumalab-staging` | `lumalab-production` |
| Variable `PAGES_BASE_URL` | Staging `pages.dev` origin | Production `pages.dev` origin |
| Variable `VITE_API_BASE_URL` | Same as staging API origin | Same as production API origin |
| Variable `ALLOWED_ORIGINS` | Exact staging Pages origin as JSON | Exact production Pages origin as JSON |
| Secret `CLOUDFLARE_API_TOKEN` | Token with only Cloudflare Pages deployment permission | Same permissions for production deployment |
| Variable `CLOUDFLARE_ACCOUNT_ID` | Cloudflare account ID | Same account ID |

Create a Cloudflare API token with only the Pages deployment permission required for Wrangler. Never print secrets, dump the environment, put them in `.env.example`, or upload a workflow artifact containing them. Keep `.env.example` for public build values only.

For completely automatic production after the staging gates, leave required reviewers off. For a human release approval, configure a production reviewer; that adds a deliberate pause. GitHub environment secrets/protection are available for public repositories. Do not give untrusted pull-request workflows access to deployment secrets.

## 4. Pipeline to create

The intended minimal workflow set is:

| File | Trigger / job |
| --- | --- |
| `.github/workflows/verify.yml` | Pull requests to `main`, pushes to non-`main` branches, and calls from the release workflow: backend tests, frontend unit/build/API contract checks, and isolated Playwright tests. No hosting secrets. |
| `.github/workflows/release.yml` | Push to `main` after merge: calls `verify`, then stages the exact commit, then promotes that same commit to production. Also allow manual dispatch from `main`. |

The old `verify.yml` already contains the QA checks and can be retained. The Railway `release.yml` and `deploy-environment.yml` have been removed; create a new provider-neutral release workflow only after the account settings above are known. Do not add Antigravity, Firecrawl, Nimble, or Data as runtime pipeline dependencies. Those plugins do not deploy these services; GitHub Actions, provider CLIs/APIs, and Playwright CLI do.

Implement `release.yml` in this strict order, with `needs:` dependencies so a failed job blocks every later job:

1. **Verify** — rerun the reusable QA workflow for the exact merge commit. Keep this job independent of cloud secrets.
2. **Migrate staging** — from `backend/`, run `uv sync --locked`, then `uv run --locked python -m app.db.migrate` and `uv run --locked python -m app.db.seed` with staging `DATABASE_DIRECT_URL`. Fail if its endpoint matches production's endpoint. Never run reset/fixture cleanup commands here.
3. **Deploy staging API** — call the staging Render hook with the exact Git SHA (`ref`), capture its deploy ID, and poll that ID through Render's API until it is live or fails/times out. Do not accept an old healthy deployment as evidence that the new commit deployed. Render documents deploy hooks and commit-specific deployment in its [Deploy Hooks guide](https://render.com/docs/deploy-hooks).
4. **Check staging API** — require `/api/v1/health` to return `200` and `{"status":"ready"}`. Run the API/preset/schema checks in `frontend/tests/release/smoke.spec.ts`.
5. **Publish staging frontend** — install the pinned Wrangler CLI, build with staging `VITE_API_BASE_URL` and `VITE_RESOURCE_PROFILE=free`, then deploy `frontend/dist` to the staging Pages project. Use no fork-provided code or secrets.
6. **Browser staging gate** — set `RELEASE_BASE_URL` to the staging Pages URL and `RELEASE_API_BASE_URL` to the staging API URL, then run the Playwright CLI smoke suite. It must upload a tiny generated image, edit/export it, verify the JPEG, and delete only its own image session.
7. **Migrate production** — only after staging passes, run the same locked migration and seed commands with production `DATABASE_DIRECT_URL`. Migrations must be backward-compatible and safe to run once. Treat database rollback as a separate recovery plan; never automatically restore or delete production data.
8. **Deploy production API** — trigger and poll the exact Render production deploy. Wait for the production health check and verify the intended commit/deploy ID.
9. **Publish production frontend** — build for the production API URL, deploy to the production Pages project, then run the same Playwright release smoke tests against both public origins.
10. **Report and recover** — record commit SHA, Render deploy IDs, Cloudflare deployment IDs, migration result, and smoke-test status in the GitHub job summary. On failure, stop the sequence and notify. Roll back app/frontend artifacts only after confirming database compatibility; do not automatically reverse SQL migrations.

Use `concurrency` to serialize releases. Put timeouts on each job and each deployment poll. A bounded retry may retry a clearly transient read-only health request; never blindly repeat a migration or deploy mutation after a timeout until its current state is checked. Fail closed when the deployment ID, identity, test, or quota check is missing. Do not build an infinite retry loop: a failing condition should stop the release and identify the needed repair.

## 5. Branch and repository controls

Protect `main`: require pull requests, require the `Verify / checks` status, dismiss stale approvals, and block force pushes/deletion. Keep deployment jobs limited to `main`. Set workflow permissions to `contents: read` by default and elevate only the job that needs a deployment token. Pin GitHub Actions and Wrangler versions. Enable Dependabot for GitHub Actions and npm/uv dependencies. Run a free container scan on the API image as a separate QA gate if desired; never let scanner outages count as a clean scan.

The PR workflow should never receive Render, Neon production, or Cloudflare secrets. Do not allow untrusted fork PRs to invoke deployments, environment workflows, or `pull_request_target` code execution. The live smoke tests are for the controlled staging/production workflow only. The normal `frontend/tests/e2e` fixtures call `/__test/reset`; they must run only against the isolated local test API.

## 6. Free-tier resource profile

The API service declaration in `render.yaml` is one Free service with 5 MB uploads, 2 MP images, a 2048 px side limit, and 1024 px previews. The current UI profile displays and enforces these restrictions when `VITE_RESOURCE_PROFILE=free`. These limits reduce memory pressure; they do not promise capacity for concurrent users. Temporary image sessions are held in memory/ephemeral storage and disappear after sleep/restart. Do not use keep-alive requests to defeat sleep.

Render Free currently provides 512 MB RAM and 0.1 CPU, sleeps after 15 idle minutes, and the workspace receives 750 running service-hours/month shared by its free services. Two always-on APIs would exceed that shared allowance; sleeping services do not consume those hours while stopped. External Neon traffic, bandwidth, build minutes and provider abuse controls can also constrain operation. Cloudflare Pages currently has a 500 builds/month Free limit. Neon currently lists 100 CU-hours and 1 GB per Free project. Recheck each provider's limits before setup and monthly; plans can change.

## 7. First release checklist

1. Commit the cleanup and this guide; push to GitHub after reviewing the diff.
2. Create/verify staging and production Neon branches and connection strings.
3. Create two Render Free API services and two Cloudflare Pages projects. Confirm all four are Free and auto-deploy is off.
4. Create GitHub `staging` and `production` environments and enter only the values listed above.
5. Create the new `release.yml` and review every permission, `if:` condition, secret scope, poll timeout, and database target check.
6. Open a small PR. Confirm QA runs and that no deployment secret is available to the PR job.
7. Merge after required QA passes. Confirm staging migrations, API deploy, frontend deploy, and Playwright checks happen in order; production must remain untouched if staging fails.
8. After staging passes, confirm the production jobs deploy that same commit and pass health + browser smoke checks.
9. Check both URLs and provider usage. Only then stop/delete old Railway services and delete stale Railway secrets/variables. Verify Railway shows no billable resources remaining.
10. Save the tested deploy IDs and rollback procedure in a private password manager/runbook, not the public repository.

## 8. Antigravity's role

Use Antigravity's automation section as a **failure assistant**, not as the deploy authority. A useful scheduled task can inspect the latest failed `Verify` or `Release` run, summarize the failed gate, and propose a focused patch on a branch. Require a pull request and the normal checks for every fix. Do not give the agent production credentials, permission to skip a failing gate, direct push/merge authority, or an instruction to keep changing code until the pipeline turns green. Deployment authorization belongs to the reviewed GitHub workflow.

The repository does not yet contain the new provider-neutral `release.yml`. Do not create Render or Cloudflare credentials until you are ready to implement and review that workflow; merely connecting provider Git integration would deploy independently and bypass the required QA → staging → production sequence.
