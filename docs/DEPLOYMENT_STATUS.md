# Deployment setup status

Recorded 2026-11-29 (Asia/Kolkata). Setup is incomplete; no live release or rollback
has been verified. Credentials are stored in Neon, Railway variables, and encrypted
GitHub Environment secrets. This file contains only resource identifiers.

## Neon

Project: `shy-field-11180671` (`LumaLab`), confirmed Free plan.
Database: `lumalab`. Schema owner: `lumalab_owner`. Application: `lumalab_app`.

| Environment | Branch | Branch ID | Endpoint ID (without pooler suffix) |
| --- | --- | --- | --- |
| production | main (existing default) | br-sweet-salad-b38p818v | ep-rough-star-b31iuuje |
| staging | staging (child of main) | br-orange-base-b3ffav0m | ep-jolly-sunset-b3s1zh5r |

Both computes use 0.25 CU with the plan-default idle suspension setting. The existing
development branch was retained. Both application roles have CONNECT, public-schema
USAGE, and default SELECT grants on future tables created by lumalab_owner. The
versioned preset migration also grants SELECT to lumalab_app. Both databases currently
have no application tables: the first gated release must migrate, seed, and verify
catalogue reads. No migrations were run during this setup.

## Railway

Project: `b729930d-6535-4b06-be9c-c825151b5ac8` (`LumaLab`).
Workspace: `b2c7c76e-de8e-4516-b9c5-070634794495`.

| Environment | Environment ID | Service ID | HTTPS origin |
| --- | --- | --- | --- |
| staging | 47ab34b5-ae53-4184-9f02-5f4751c42805 | 2cd46db6-684a-4293-996a-f198588c8a07 | https://lumalab-staging-staging.up.railway.app |
| production | fc3ddba9-1ec0-4595-aa56-a7ca2431a546 | ed9160a4-bd4b-48eb-b040-c6c9fb65dd89 | https://lumalab-production.up.railway.app |

Each environment contains one empty application service and no Railway database.
Both have one replica in Singapore, sleep enabled, a 0.5 GB memory / 1 vCPU limit,
healthcheck `/api/v1/health` with a 300-second timeout, and no start-command override.
Domains route to port 8000. Both services contain:

- DATABASE_URL: that branch's pooled lumalab_app connection URL.
- DATABASE_POOL_MAX_SIZE: 2.
- DATABASE_TIMEOUT_SECONDS: 15.
- TEMP_IMAGE_DIR: /tmp/lumalab/images.
- ALLOWED_ORIGINS: [].

DATABASE_DIRECT_URL is absent. No source is attached, so GitHub autodeploy and image
auto-updates are not active. No deployment exists yet; domains do not serve the app.

Railway currently labels the workspace **Limited Trial**, not Free. Its Plans page
offers account verification for full network access. Project Tokens is blocked with
“Your account needs to be verified to create project tokens.” The user elected to
leave verification pending. No paid plan, payment method, upgrade, or paid add-on
was enabled. A Free-plan transition and billing/overage controls remain unverified;
do not claim the workspace is already on Free. Accept quota exhaustion rather than
upgrading, purchasing credits, or keeping services awake.

## GitHub

Repository: `RoktimTaye/LumaLab`.

Both `staging` and `production` Environments exist, allow only the `main` branch
(no tag rules), and have required reviewers and wait timers disabled.
Each has all four variables: RAILWAY_PROJECT_ID, RAILWAY_ENVIRONMENT_ID,
RAILWAY_SERVICE_ID, and RELEASE_BASE_URL, using the values above.
Each has encrypted DATABASE_URL and DATABASE_DIRECT_URL secrets. The pooled URL
uses the same Neon endpoint, database, and application role as Railway.

Repository variables NEON_STAGING_ENDPOINT and NEON_PRODUCTION_ENDPOINT contain
the distinct endpoint IDs above. LUMALAB_RELEASE_ENABLED remains unset.
Neither Environment has RAILWAY_TOKEN yet, because Railway token creation is blocked.

## Remaining release work

1. Complete Railway verification without accepting a paid plan. Confirm Free-plan
   eligibility, no paid upgrades/overages, and retained service sleep.
2. Create separate staging and production environment-scoped project tokens and
   save each directly into its matching GitHub Environment RAILWAY_TOKEN secret.
3. Confirm the intended release changes are pushed to main. Then set repository
   variable LUMALAB_RELEASE_ENABLED=true and manually dispatch Release on main.
4. After image publication, inspect the lumalab GHCR package. If private, make it
   Public and rerun the workflow. Do not weaken QA, scan, or smoke gates.
5. Verify QA, image scanning, staging smoke, production smoke, and catalogue reads.
6. After a successful first release establishes a previous deployment, perform a
   controlled staging smoke failure and verify restoration of the previous commit.
   The first deployment has no previous release; application rollback never undoes
   database migrations. Deployments invalidate active image-editing sessions.

The existing release safeguards passed all 11 local unittest cases during setup.
Local main initially matched remote main at 55ea23bfda5782c63d637993d856724881f3a45f.
