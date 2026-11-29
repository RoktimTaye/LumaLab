---
name: lumalab-release
description: Operates LumaLab's React/FastAPI Docker release pipeline with Railway staging and production, Neon PostgreSQL, Playwright CLI investigation, and automatic CI gates. Use for LumaLab deployment or release recovery.
---

Read `docs/DEPLOYMENT_PIPELINE.md` and the three workflows before operating a release.

- CI runs pytest, Vitest, build/type checks, contracts and the existing three-browser suite. Those browser fixtures call `/__test/reset`; use them only against the isolated loopback test server.
- Run deployed checks with `frontend/playwright.release.config.ts`. It has no reset fixture, and deletes only its own uploaded photograph. Never point the development suite at Railway.
- For browser investigation use `playwright-cli` or `npx --no-install playwright cli`, not Playwright MCP. Persist a discovered regression as a repeatable test. A successful screenshot is not a passing release gate.
- Preserve one built/scanned image digest through staging and production. Never substitute `latest` or rebuild at promotion. `release.json` identifies the source commit.
- Runtime uses the pooled Neon `DATABASE_URL`. Migrations and seed use `DATABASE_DIRECT_URL` from the same branch/database. Runtime services must not retain the owner connection. Keep the current SQL migration runner; this app does not use Alembic.
- Staging and production must use distinct Neon endpoints and Railway environment-scoped project tokens. Migrate a representative staging database first. Permit only reviewed backward-compatible migrations while application rollback is enabled; application rollback does not undo SQL or preset seed changes.
- LumaLab uses process-local image sessions. Keep one Uvicorn worker and one Railway replica. Deployments invalidate active editing sessions; report that limitation.
- Use `scripts/release.py` for deployment state and recovery. Never blindly repeat a mutation after a transport failure. Inspect the recorded deployment ID. Missing/expired rollback targets are manual-recovery failures, not success.
- Do not echo credentials or publish live-response traces/HARs. Never lower gates, delete failing tests or add arbitrary scanner exclusions to force green.
- Stay on Free plans. Stop on quota exhaustion or unavailable capacity. Never upgrade, enable a paid Railway Agent, buy credits, or use keep-alive polling.

For autonomous repair, work on an isolated branch/worktree without disturbing dirty work. Limit each run to three focused fixes or 45 minutes. Store scrubbed state in `.automation-state/lumalab-release.json`; key attempts by candidate commit and failure signature so a new scheduled run does not reset an exhausted budget. After three failed fixes, record `needs-input` and stop retries until the code or relevant external state changes. Honor existing authorization for pushing/merging; local permission to repair alone does not authorize a remote merge.
