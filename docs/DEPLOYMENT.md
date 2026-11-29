# LumaLab deployment and recovery

GitHub Actions is the only release orchestrator. PRs run **Verify** without cloud secrets. A `main` push or manual **Release** from `main` runs QA, staging migrations/seed, the staging Render API, the staging Vercel frontend and a real Chromium gate, then repeats for production using the same `github.sha`. One serialized release finishes before the next starts. Skipped staging never promotes production.

## Deployment status

The repository implementation is prepared on `codex/setup-deployment-pipeline`. Provider resources, credential settings, billing eligibility, branch protection and the first hosted release still require account verification. No live staging or production success is claimed. Keep repository variable `DEPLOYMENTS_ENABLED=false` until setup is complete. A disabled release reports **deployment disabled** and runs QA only.

This is a personal, non-commercial hobby deployment: Vercel Hobby, two Render Free services, Neon Free and standard public-repository Linux runners. Never enable trials, paid add-ons, quota upgrades, purchased domains, paid runners or keepalive jobs. A quota or scanner failure stops the release. The pipeline never changes billing settings. Render Free has no production uptime commitment; sessions disappear on sleep/restart/redeploy. Two services share the workspace's included hours and other allowances.

### Local verification on 2026-11-29

- Backend: 165 tests and 697 subtests passed. Frontend: 18 unit tests passed; default/free builds, generated API contracts and hosted-suite TypeScript checks passed.
- Deployment safety: 26 tests passed, including wrong-target rejection, libpq URL override rejection, history pagination, failed migrations, uncertain POST reconciliation, prior-candidate handling, bounded reads and deadline checks. Actionlint, Blueprint/JSON parsing and diff whitespace checks passed. A separate reviewer confirmed the target-validation and history fixes.
- Final API image built successfully. It runs as 10001 with root-owned application files and writable 0700 temporary storage; frontend output, tests and private environment files are excluded. The final 2 MP constrained run completed at 141.0 MiB peak RSS (manual 3.3 s, natural-v3 12.5 s). These are local sequential measurements, not a hosted SLA.
- **Release blocked by container scan:** available Debian updates were applied and unused system pip/setuptools/wheel removed, resolving the fixable packaging/base findings. The final Trivy scan still reports **53 HIGH/CRITICAL package findings across 13 unique advisories**, all reported without a fixed version. Affected families include util-linux, ACL, ncurses, SQLite, OpenSSL, systemd and Perl. The scan gate remains failing. Refresh the pinned base and rescan when fixes are available, or review a compatible runtime-image migration; do not add ignore rules or `--ignore-unfixed` to pass this release.
- The completed local browser run finished in 18.8 minutes with **65 passed / 10 failed**. Failures are listed below. The earlier screenshot timeout passed in this run. Memory pressure was observed locally (under 600 MB free on an 8 GB machine), but failed assertions remain failures. The late-enhancement fixture used a 500 ms delay that expired before the manual edit; its trace confirmed the response arrived before the action. That fixture now explicitly waits for the edit before releasing the response. No timing budgets or failure thresholds were relaxed.
- After that fixture repair, its focused rerun passed in **Chromium, Firefox and WebKit (3/3)**. The other nine failed cases from the complete run remain unresolved or require revalidation. This focused result does not replace a passing full-suite run.
- No authenticated Vercel/Render build, real Neon migrations, hosted CORS/browser gate, GitHub protection changes or live deployment were executed. No matching local Codex automation registry was present; external scheduler/provider cleanup remains an account check.

Browser failures from that complete run:

| Engine | Check | Observed failure |
| --- | --- | --- |
| Chromium | Late enhancement cannot overwrite manual edits | Fixture response arrived before edit; synchronization repaired afterward |
| Chromium | Geometry export, straighten without crop | Initial export button readiness timed out |
| Chromium | Native tone responsiveness | Input delay 209.9 ms exceeded 16 ms |
| Chromium | Laptop performance | Home readiness 5794 ms exceeded 3000 ms |
| Firefox | Full-resolution 100% detail | Export request/context teardown timed out |
| Firefox | Laptop performance | Slider feedback 347 ms exceeded 100 ms; export also exceeded its budget |
| WebKit | Mobile crop cancellation | Crop trigger did not regain focus |
| WebKit | Tea-garden enhancement | Measured preview difference was zero |
| WebKit | Native tone responsiveness | Input delay 47 ms exceeded 16 ms |
| WebKit | Laptop performance | 12 MP export 10253 ms exceeded 5000 ms |

The full Verify gate is **not passing**. Resolve/revalidate the remaining browser failures and container advisories before enabling deployment. Local resource success and isolated regression passes do not establish release readiness.

## Files and trust boundaries

| File | Responsibility |
| --- | --- |
| `.github/workflows/verify.yml` | Locked backend/frontend checks, API contracts, both frontend profiles, local browser QA, dependency audits, container scan and constrained 2 MP benchmark |
| `.github/workflows/release.yml` | Main-only QA → staging → production, deployment switch and serialized release |
| `.github/workflows/deploy-environment.yml` | Validate inputs before attaching the selected GitHub environment; check out the exact candidate |
| `scripts/validate_deploy_config.py` | Origins, Neon role/endpoint/database separation, cross-target service/project mapping, runtime settings and provider metadata |
| `scripts/deploy_render.py` | Exact commit deploy, bounded polling and uncertain POST reconciliation |
| `scripts/deploy_target.py` | Preflight, state capture, migrations/seed, ordered deployment, identity/readiness, browser gate and scrubbed summaries |
| `deploy/Dockerfile.api`, `render.yaml` | API-only non-root container; two Free services with automatic deployments off |
| `frontend/vercel.json` | Static Vite output, SPA routing and Git deployment disabled |
| `frontend/tests/release/` | Hosted smoke checks with no local reset fixtures or sensitive recordings |

Action revisions, uv/Python base and scanner image are pinned; Vercel CLI is exactly `68.0.0`. Update pins through reviewed PRs and rerun the full gates. CLI version/help checks do not establish authenticated build/deployment compatibility: validate the first linked project build before enabling releases.

## Account setup before enabling releases

1. Keep the existing Neon production branch and data. Create a persistent staging branch in the same Free project, with a distinct endpoint and credentials. A clone can contain production data: keep only safe catalogue/test data in staging. Use TLS on both URLs. Each environment needs a **pooled application-role URL** and a **direct owner-role URL** for the same endpoint and database. The runtime role needs database CONNECT, schema USAGE and SELECT on `public.presets`; validate its privileges through the application's readiness and preset reads. It does not need schema-owner or migration write permissions. Do not reset production or introduce a second migration framework.
2. Create two Vercel projects (`lumalab-staging`, `lumalab-production`, or record the actual IDs). Use a personal Hobby account, Vite, repository Root Directory `frontend`, Node `22.x`, install `npm ci`, build `npm run build`, output `dist`. Both projects use their own **Production** environment. Disconnect Git integration; the controller also requires it disconnected and `git.deploymentEnabled=false` is tracked. Keep the stable public `.vercel.app` domain reachable without deployment protection blocking Playwright. No functions or API upload proxy are needed.
3. Create the two services from `render.yaml`: Free plan, repository branch `main`, root directory unset, repository-root Docker context, `deploy/Dockerfile.api`, default image command, health `/api/v1/health`, one instance, no disks/databases/workers. Confirm auto-deploy is **off** in both services. A provisional initial deployment can fail until the controlled bootstrap applies schema and seed; do not add owner credentials to Render to fix it.
4. In each Render service, privately enter the matching pooled `DATABASE_URL` and `ALLOWED_ORIGINS` as a JSON array containing exactly its stable Vercel origin, for example `["https://YOUR-STAGING.vercel.app"]`. Keep all resource variables from the Blueprint. Do not set `DATABASE_DIRECT_URL`: startup rejects it. Verify ingress proxy trust/client-IP rate limiting before opening public traffic; do not set wildcard forwarded trust without proving ingress isolation.
5. In each Vercel project's Production build settings, set public `VITE_API_BASE_URL` to its Render HTTPS **origin**, with no trailing slash or `/api`, and `VITE_RESOURCE_PROFILE=free`. Vite embeds these values publicly. Never put tokens or database URLs in `VITE_` values. The controller pulls production settings, checks the link, overrides these two values and rebuilds. It runs in `frontend` and normalizes the private pulled local root to avoid `frontend/frontend`; the remote project's root remains `frontend`.
6. Create GitHub environments **staging** and **production**, restricted to `main`. Use environment-scoped deployment credentials only. Production reviewers are optional; omit them for automatic promotion. Require PRs and the stable **Verify** check on `main`; select the actual check shown by the first PR run. Keep default token permission `contents: read` and the repository public.
7. Audit old scheduled deployment automation, provider Git auto-deploys, GitHub integrations, deploy keys, secrets and environments. Disable the obsolete deployment automation before publishing. Revoke/delete only entries confirmed unused. After replacement success, preserve needed data before removing obsolete hosted resources. Local cleanup does not stop cloud services. No such account cleanup has been executed by this implementation.

### GitHub environment settings

Set these entries separately in **each** GitHub environment:

| Name | Kind | Value |
| --- | --- | --- |
| `DATABASE_URL` | Secret | Pooled limited application-role URL |
| `DATABASE_DIRECT_URL` | Secret | Direct owner URL, same environment/database |
| `RENDER_API_KEY` | Secret | Key able to inspect/deploy intended Render service |
| `VERCEL_TOKEN` | Secret | Token scoped to owning account |
| `RENDER_SERVICE_ID` | Variable | Exact `srv-…` target |
| `API_BASE_URL` | Variable | Exact stable `https://….onrender.com` origin |
| `FRONTEND_BASE_URL` | Variable | Exact stable `https://….vercel.app` origin |
| `VERCEL_ORG_ID` | Variable | Owning personal/team account ID |
| `VERCEL_PROJECT_ID` | Variable | Exact `prj_…` project ID |
| `NEON_ENDPOINT_ID` | Variable | Direct `ep-…` ID without `-pooler` |

Repository variables provide non-secret cross-target guardrails:

| Name | Value |
| --- | --- |
| `DEPLOYMENTS_ENABLED` | `false` initially; `true` only after setup review |
| `NEON_STAGING_ENDPOINT`, `NEON_PRODUCTION_ENDPOINT` | Distinct endpoint IDs matching environment URLs |
| `RENDER_STAGING_SERVICE_ID`, `RENDER_PRODUCTION_SERVICE_ID` | Distinct exact service IDs |
| `VERCEL_STAGING_PROJECT_ID`, `VERCEL_PRODUCTION_PROJECT_ID` | Distinct exact project IDs |

The additional service/project mapping variables let the controller reject a swapped target before migrations. Do not override these repository mappings with environment variables of the same names. Never paste credentials into Git, chat, release metadata or artifacts. Private `.env`, `.vercel`, `.release-state`, images, downloads, recordings, virtual environments and build output are ignored.

## What each deployment checks

Preflight verifies HTTPS origins, candidate SHA, main ref, enabled switch, distinct target IDs, TLS Neon URLs, same database/endpoint and different application/owner roles. Render metadata must match repository, branch, API origin, Docker configuration, Free plan, one instance, no disk, no suspension and auto-deploy off. Its private runtime variables must match the pooled URL, exact CORS origin and all Free limits. Vercel must match project/account, Hobby plan, disconnected Git and Vite/root/build settings. Missing or unfamiliar provider data fails closed.

The controller captures the previous live Render deployment and stable Vercel alias before changing applications, recording absent history explicitly. Prior deployment IDs are **recovery candidates requiring compatibility review**, not proof of a healthy application. Histories paginate with a bounded fail-closed cap; a truncated search never proves candidate absence. State is written before and after migrations, seed, API and frontend mutations. Migrations preserve existing checksums, transactions and advisory locks. A migration failure stops both app deployments; a seed failure stops application deployment. Use backward-compatible expand/deploy/contract changes across releases.

Render receives one POST with `commitId` and `clearCache=do_not_clear`. Polling uses the exact returned deploy ID and requires the expected commit and `live` state. Failed, canceled, deactivated and unknown states fail. An uncertain POST is reconciled through recent deployments constrained by service, SHA, new identity and request time. It is never blindly repeated. Ambiguous/missing identity requires operator intervention. Read retries are bounded; auth, plan and quota errors do not trigger upgrades.

The API must pass readiness and `/api/v1/release` identity before publishing the frontend. Render supplies `RENDER_GIT_COMMIT` from its source checkout. Local development returns a null identity. The frontend's generated public `release.json` contains commit, API origin and free profile. The controller verifies the prebuilt file, provider project/READY state/metadata, stable alias deployment ID and served metadata.

The Chromium gate verifies health, identities, preset catalogue, OpenAPI without test-reset paths, home and direct `/studio`, static sample dimensions/content type, free-profile labels, real cross-origin upload/edit/export, JPEG dimensions/bytes, token-scoped deletion and oversized input rejection. It uses synthetic images, one worker and zero retries. Traces, videos, screenshots and HAR are off; a custom reporter emits only counts/status. The owner must still verify actual hosting behavior and capacity; local fixture tests are not hosted release evidence.

## Verification and first release

From repository root:

```powershell
python -B -m unittest discover -s scripts/tests -v
cd backend
uv sync --locked
uv run --locked pytest
cd ../frontend
npm ci
npm test
npm run build
npm run contracts:check
npx --no-install tsc -p tsconfig.release.json
$env:VITE_RESOURCE_PROFILE='free'
npm run build
```

For isolated browser QA, follow [Frontend_doc.md](../Frontend_doc.md#verification), start `backend/scripts/e2e_server.py` on loopback port 8000, and run the existing default Playwright config. Never deploy that server or call its reset endpoint on hosting. CI installs Chromium/Firefox/WebKit, starts the test API, waits for readiness, and stops it on completion. Hosted tests use only `playwright.release.config.ts` with explicit `RELEASE_BASE_URL`, `RELEASE_API_BASE_URL` and full `RELEASE_SHA`.

CI also runs npm audit (high threshold), pip-audit for locked runtime dependencies and Trivy for HIGH/CRITICAL container findings. Scanner execution failures fail the gate. Resolve findings through reviewed dependency/image updates; do not silence failures to release. Build the API image and run the sequential representative workload with `--memory=512m --memory-swap=512m --cpus=0.1 --network=none`. This measures one 2 MP workload, not concurrent capacity. Hosted limits stay 5,000,000 bytes, 2,000,000 pixels, 2048 side, 1024 preview edge and 200,000,000 temporary bytes.

Review the local diff and PR checks, finish account setup above, then merge through the reviewed PR while disabled. Enable `DEPLOYMENTS_ENABLED=true` and dispatch **Release** on `main`. Confirm staging passes before production starts, the same SHA appears in both API/frontend identities, and the public upload/edit/export works. Test staging-gate failure safely before accepting automatic promotion; never deliberately fail production. The first authenticated linked Vercel build, container start/scan, Free-plan resource measurement and actual hosted run must pass before calling the rollout verified.

## Failures, reruns and recovery

Default recovery is **fail-and-report**. A failed candidate remains failed. No automatic SQL reversal, branch reset, database restore or production data deletion occurs. If the API succeeds and the frontend fails, review the old frontend/new API/schema compatibility before recovery. If browser verification fails, compare provider identities and scrubbed summaries before making another mutation.

The GitHub step summary and three-day `release-<target>-<run>-<attempt>` artifact contain only the allowlisted state: SHA, target, origins, IDs, migration/seed progress, readiness, browser result and recovery status. No complete provider response, CLI log, database URL, token, image or trace is uploaded. A failed command's output is withheld because it can contain secrets; use the provider console and the recorded phase/ID to investigate privately.

If Render's provisional initial deployment failed for the same SHA you intend to release, the normal failed-candidate guard still applies. Inspect that failure and use a newly reviewed `main` commit for the first controlled release after setup. Do not delete deployment history or bypass the failed-candidate guard to bootstrap.

For a same-SHA rerun, preflight runs again and migrations revalidate existing history. A single pending/live Render candidate is reused; a failed/ambiguous candidate requires review. A single READY Vercel candidate can be reused only when its stable alias and release metadata still match. Pending/failed/multiple Vercel candidates stop. If the CLI timed out after publishing, inspect the provider first: a fresh retry is not authorization to create another deployment. Do not blindly rerun all jobs following a partial production change. Fixing code creates a new SHA and runs every gate again.

For manual app recovery, choose the prior deployment from the **same** provider project/service, verify the frontend's baked API origin and database compatibility, then use provider rollback controls. Free history can expire. If an artifact is missing, rebuild a reviewed known-good commit compatible with the current schema. First deployment has no prior artifact and requires a repair. After recovery rerun health, identities and browser tests with the recovered SHA; preserve the failed candidate's original outcome.

## Costs and operating checks

Review current eligibility, usage, spend/suspension controls, token expiry and artifact history in each account. Do not change to a paid plan when a free allowance is exhausted. Render Free sleeps after idle time and shares 750 monthly instance-hours across services; two constantly active services exceed that allowance. Neon branches share the Free project's compute/storage allowances. Vercel Hobby permits eligible personal non-commercial projects. Public standard Actions runners have no compute charge, while storage and other usage have separate allowances. Check the account's current settings, especially if a payment method is attached. No billing controls were changed here.

Provider references checked during implementation on 2026-11-29:

- [Render Blueprint settings](https://render.com/docs/blueprint-spec), [Free limits](https://render.com/docs/free), [deploy API](https://api-docs.render.com/reference/create-deploy), [deploy status](https://api-docs.render.com/reference/retrieve-deploy), [OpenAPI schema](https://api-docs.render.com/openapi/render-public-api-1.json).
- [Vercel CLI](https://vercel.com/docs/cli/deploying-from-cli), [Git deployment disable switch](https://vercel.com/docs/project-configuration/git-configuration), [Hobby eligibility](https://vercel.com/docs/plans/hobby), [deployment identity API](https://vercel.com/docs/rest-api/deployments/get-a-deployment-by-id-or-url), [stable alias API](https://vercel.com/docs/rest-api/aliases/get-an-alias).
- [Neon pricing/allowances](https://neon.com/pricing), [GitHub Actions billing](https://docs.github.com/en/billing/concepts/product-billing/github-actions).

Provider documentation and API shapes can change. The first account-backed run is required to validate the configured services, CLI project-root behavior, stable aliases, CORS, roles and quotas.
