# LumaLab release pipeline

Prepared for React/TypeScript/Vite + FastAPI + Neon PostgreSQL, Docker, Railway
staging/production, and Playwright CLI. See [current setup status](DEPLOYMENT_STATUS.md)
for provisioned resources and the remaining account-verification and release checks.
No scheduled automation has been enabled.

## Execution

`Release` runs on `main` pushes or a manual dispatch on `main`:

1. Reuse `Verify`: backend pytest, frontend unit tests, TypeScript/build,
   generated API contracts and Chromium/Firefox/WebKit browser tests.
2. Once `LUMALAB_RELEASE_ENABLED=true`, build the combined Docker image once,
   scan it with Trivy (HIGH/CRITICAL vulnerabilities and secrets block release),
   publish it to GHCR, and pass its exact digest to both environments.
3. Validate staging Neon URLs, run SQL migrations and seed from that image,
   deploy to staging and wait for the exact Railway deployment ID.
4. Run the deployed Playwright smoke suite against staging.
5. Repeat migration/deploy/smoke against production with the same image digest.
6. On deployment/smoke failure, attempt Railway application rollback and rerun
   smoke checks against the previous recorded commit. The candidate stays failed.

The whole release is serialized. Each job and Railway polling loop has a timeout.
The scanner must also complete successfully; errors or database download failures
are not treated as clean scans. There are no automatic cloud mutation retries.

## Existing application constraints

- The production Dockerfile already combines React assets and FastAPI. Release
  builds now write `/release.json` and label the image with `RELEASE_SHA`.
- The actual readiness endpoint is `/api/v1/health`; it checks PostgreSQL and
  temporary storage. Configure this path on Railway.
- Use one replica and one Uvicorn worker: uploaded-image sessions and processing
  coordination are process-local. Deploy/restart invalidates existing sessions.
- Keep images in ephemeral `/tmp/lumalab/images`. Neon currently stores preset
  catalogue and migration history, not users' photographs.
- The existing development browser fixtures call `/__test/reset`. Run those
  only against `backend/scripts/e2e_server.py` on loopback. The separate
  `frontend/tests/release/` suite imports Playwright directly and cleans only
  its own small image session. No live HAR/video/trace is retained because API
  responses include bearer tokens.

## One-time account configuration

Keep Railway and Neon on their **Free** plans. This is an initial setup; the
subsequent eligible release sequence is automatic.

### Neon

Use the existing Neon project. Create or select separate `staging` and production
branches with different compute endpoint IDs. Do not reset a production branch.
For a catalogue-only database, seeding staging with the built-in presets is enough
to start. For later data-dependent migrations use representative, scrubbed data
or a branch of production; schema-only testing cannot prove data compatibility.

For each environment, get:

- Pooled URL (`-pooler` hostname) for a limited application role: `DATABASE_URL`.
- Direct URL for the schema owner, same endpoint/database: `DATABASE_DIRECT_URL`.

Use TLS (`sslmode=require` or stronger). Retain the existing SQL migration runner
and advisory locking. A pooled connection is unsuitable for this migration path.
No Neon API key is needed for the persistent staging-branch design.

### Railway

Create one project with `staging` and `production` environments, each containing
one app service. Do not provision a second database on Railway.

For each service:

- Use a public Docker image source. CI replaces it with the scanned GHCR digest.
  Do not connect a GitHub source or enable image auto-updates that bypass CI.
- Configure readiness path `/api/v1/health`, timeout 300 seconds, one replica,
  and the Docker image's default start command. The app already listens on `$PORT`.
- Set only its environment's pooled `DATABASE_URL`, `DATABASE_POOL_MAX_SIZE=2`,
  `TEMP_IMAGE_DIR=/tmp/lumalab/images`, and `ALLOWED_ORIGINS=[]` for same-origin use.
  Set `DATABASE_TIMEOUT_SECONDS=15` if cold database resumes need more time.
- Leave `DATABASE_DIRECT_URL` **unset in the runtime service**. CI owns migration
  and seeding; setting this variable would run them again during app startup.
- Do not use `scripts.e2e_server` as a start command.
- Enable serverless/sleep where supported by your Free plan. Generate a free
  Railway domain for each app service; no custom domain purchase is needed.
- Generate an environment-scoped project token for each environment. The script
  validates the token's project/environment before changing a service source.

Pre-create the app service instance but leave it without a successful deployment
for the first pipeline release. If there is a previously deployed legacy image
without a valid `/release.json`, establish its identity before enabling automatic
releases: the script intentionally stops rather than guessing a rollback version.

### GitHub

Create GitHub Environments named exactly `staging` and `production`. To deploy
without a manual reviewer each time, do not configure required reviewers on those
environments. Restrict deployment branches to `main`. Protect changes to workflow
and migration files through your repository's review rules as appropriate.

Repository variables:

| Name | Value |
| --- | --- |
| `LUMALAB_RELEASE_ENABLED` | Leave unset until setup; set `true` to enable cloud jobs |
| `NEON_STAGING_ENDPOINT` | Direct endpoint ID only, e.g. `ep-staging-example` |
| `NEON_PRODUCTION_ENDPOINT` | Different direct endpoint ID, e.g. `ep-production-example` |

Set these variables **inside each GitHub Environment**:

| Name | Meaning |
| --- | --- |
| `RAILWAY_PROJECT_ID` | Railway project UUID |
| `RAILWAY_ENVIRONMENT_ID` | That environment's Railway UUID |
| `RAILWAY_SERVICE_ID` | That environment's app service UUID |
| `RELEASE_BASE_URL` | HTTPS service origin, no path/query or credentials |

Set these secrets **inside each GitHub Environment**, never in source or chat:

| Secret | Meaning |
| --- | --- |
| `RAILWAY_TOKEN` | Environment-scoped Railway project token |
| `DATABASE_URL` | That Neon branch's pooled limited-role URL; same as Railway runtime |
| `DATABASE_DIRECT_URL` | Same branch/database, direct schema-owner URL |

Environment names alone do not isolate a database. Double-check that the
Railway runtime URL and GitHub environment secret reference the same branch, and
that staging never points at production. The script checks direct/pooled URLs
against the declared endpoint before any migration. Do not put secrets in `VITE_*`.

## First release and package visibility

Commit and push these files with the application changes you intend to release.
Nothing here commits or pushes the dirty workspace automatically.

GHCR packages can initially be private even for a public repository. After the
first image publication, set the `lumalab` package's visibility to **Public** in
GitHub package settings. If the first run fails at the unauthenticated image pull,
change visibility and rerun the whole Release workflow on `main`. No database
migration runs before that pull succeeds. Public image contents must not include
credentials; `.dockerignore` excludes environment files.

Railway Free cannot pull private registry images using stored credentials; do
not upgrade to work around package visibility. The image name is lowercased
automatically. It must be deployable on linux/amd64.

Complete one real staging release, a controlled failed smoke/rollback exercise,
and the production smoke checks before treating this as operationally verified.
First-ever deployment has no previous image to roll back to. Expired Railway
retention may also prevent rollback; those cases fail as `manual-recovery-required`.

## Database recovery policy

Automatic application rollback restores a deployment, **not Neon data**. It does
not undo the SQL migrations or catalogue upserts already applied. Review migrations
for backward compatibility (expand/contract; avoid dropping or renaming fields
still required by the old image). The current runner executes migrations in a
transaction, but successful changes remain committed after a later smoke failure.
Neon restore retention on Free is limited and is not a substitute for a tested
backup/recovery plan. Do not automatically restore a production branch and discard
new writes. Destructive/data-transforming migrations need a specific recovery plan.

## Playwright CLI and skills

The repo already has Playwright 1.65.0. For agent-driven browser work, first try:

```powershell
cd frontend
npx --no-install playwright cli --help
npx --no-install playwright cli install --skills=agents
```

The standalone Microsoft CLI is an alternative (`npm install -g
@playwright/cli@<reviewed-version>`). It is not Playwright MCP. Its interactive
browser sessions help diagnose failures; `npx --no-install playwright test` runs
the versioned assertions used for promotion. Do not replace CI with an agent
claiming that a page looks right.

Install the project release skill by copying `deploy/skills/lumalab-release/` into
the repository's `.agents/skills/` directory from Antigravity. The source bundle
is kept under `deploy/` so it is reviewable before installation. The automation
prompt reads the bundle directly, so discovery installation is optional.

Recommended Antigravity additions: Superpowers for systematic debugging/TDD/
verification, Railway for platform operations, and Neon skills for connections
and branches. Each tool's underlying services still consume their own quotas.

Open **Automations → Create with Prompt** in Antigravity and paste
`deploy/ANTIGRAVITY_AUTOMATION.txt`. Its suggested cadence is daily at 02:00
Asia/Kolkata; use Run Now for a one-off supervision pass. Run its permission test,
review the scoped grants, then enable it. Do not enable blanket shell/MCP access.
The workflow handles deployment immediately on pushes; the scheduled agent handles
diagnosis and bounded repairs. This is not a Codex scheduled automation.

For unattended remote repair, configure authorization for a dedicated bot/branch
and your merge policy in Antigravity. The supplied prompt does not infer permission
to merge repairs solely from permission to run local tests. Without that setup it
can leave a tested repair branch, while normal approved `main` releases remain
fully automatic. No automation has been created in Antigravity from this workspace.

## Free-cost operating boundary

Verified against official documentation on 2026-11-29:

- Antigravity Free includes scheduled tasks but has weekly agent quotas.
- Standard GitHub Actions runners are free for public repositories. Avoid paid
  larger runners and cap artifact retention; these workflows use three days for
  release reports. Docker builds run on GitHub, not a paid remote build service.
- Railway Free provides $1 resource usage/month, shared by active services; service
  sleep and quota exhaustion mean this cannot promise always-available production.
  Do not confuse the one-time $5/30-day trial with recurring credit.
- Neon Free has compute/storage/branch limits. Keep staging idle when unused;
  frequent health polls and database activity consume quotas. Do not enable paid
  AI Gateway, Railway Agent, plan upgrades, or overages for this pipeline.
- Strict $0 means accepting sleep, cold starts and unavailable releases when free
  capacity is exhausted. Do not add keep-alive monitors that defeat scale-to-zero.

Sources: [Antigravity pricing](https://antigravity.google/pricing),
[Automations](https://antigravity.google/docs/commands/automation),
[Playwright CLI](https://github.com/microsoft/playwright-cli),
[GitHub Actions billing](https://docs.github.com/en/actions/concepts/billing-and-usage),
[Railway Free](https://docs.railway.com/pricing/free-plan),
[Railway CLI sources](https://docs.railway.com/cli/service),
[Railway API](https://docs.railway.com/integrations/api),
[Railway deployment operations](https://docs.railway.com/integrations/api/manage-deployments),
[Neon pricing](https://neon.com/pricing),
[Neon branching](https://neon.com/docs/introduction/branching),
[Neon pooled/direct connections](https://neon.com/docs/connect/connection-pooling).

## Local validation

```powershell
python -m unittest discover -s scripts/tests -v
cd backend
.venv/Scripts/python.exe -m pytest -q
cd ../frontend
npm test
npm run build
npm run contracts:check
$env:RELEASE_BASE_URL = 'http://127.0.0.1:4173'
npx --no-install playwright test --config playwright.release.config.ts --list
```

Run deployed smoke against an actual built service by setting `RELEASE_BASE_URL`
and `RELEASE_SHA`. Do not run it against a Vite development server to certify
production. Passing local/mocked tests does not verify Railway API permissions,
image pulling, real Neon migrations, cold starts or rollback retention.

Validation completed locally on 2026-11-29: 164 backend tests and 697 subtests,
17 frontend unit tests, production frontend build, API contract check, strict
type-check of the release smoke suite, YAML parsing for all workflows, and both
release smoke tests against built frontend assets with an isolated catalogue and
installed Chrome. Playwright CLI opened Studio successfully. Railway CLI 5.63.0
source-connect options were checked without authentication. Docker's engine was
stopped, so the container build/scan, real Neon migrations, Railway deployment and
rollback still require their first live validation. No cloud deployment or
Antigravity automation was activated.
