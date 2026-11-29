"""One GitHub environment, ordered mutations, fail-and-report recovery.

Only invoke from the protected reusable workflow. All CLI/provider output stays
out of uploaded artifacts; the release record contains an explicit allowlist.
"""
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from urllib.parse import quote, urlencode, urlsplit

from .deploy_render import RenderDeployer, identity
from .provider_http import ProviderError, request_json
from .validate_deploy_config import ConfigError, require, validate, validate_render, validate_runtime, validate_vercel

ROOT = Path(__file__).resolve().parents[1]
STATE = ROOT / ".release-state" / "state.json"


def run(command, cwd, env=None, timeout=600):
    try:
        result = subprocess.run(command, cwd=cwd, env=env, text=True, capture_output=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        raise RuntimeError("Release command failed or timed out; inspect provider before rerun") from None
    require(result.returncode == 0, "Release command failed; inspect provider before rerun")
    return result.stdout.strip()


class Target:
    def __init__(self, env):
        self.env = env
        self.config = validate(env)
        self.state = dict(self.config, outcome="in_progress", phase="preflight", recovery="fail-and-report; no automatic rollback",
                          migrations="not_started", seed="not_started", api="not_started", frontend="not_started",
                          browser="not_started")
        self.record()

    def record(self, **values):
        self.state.update(values)
        STATE.parent.mkdir(exist_ok=True)
        STATE.write_text(json.dumps(self.state, indent=2) + "\n", encoding="utf-8")

    def render(self, method, path, data=None, *, deadline=None):
        return request_json(method, "https://api.render.com/v1" + path, data, self.env["RENDER_API_KEY"], deadline=deadline)

    def vercel(self, path):
        separator = "&" if "?" in path else "?"
        # Personal accounts use their token scope; team scopes require teamId.
        scope = self.config["org_id"]
        if scope.startswith("team_"):
            path += separator + urlencode({"teamId": scope})
        return request_json("GET", "https://api.vercel.com" + path, token=self.env["VERCEL_TOKEN"])

    def alias(self):
        try:
            return self.vercel("/v4/aliases/" + urlsplit(self.config["frontend_origin"]).hostname)
        except ProviderError as error:
            if error.status == 404:
                return None
            raise

    def render_history(self):
        history = []
        cursor = None
        seen = set()
        for _ in range(20):
            path = "/services/" + self.config["service_id"] + "/deploys?limit=100"
            if cursor:
                path += "&cursor=" + quote(cursor)
            page = self.render("GET", path)
            history.extend(entry["deploy"] for entry in page)
            if len(page) < 100:
                return history
            cursor = page[-1]["cursor"]
            require(cursor not in seen, "Render history pagination did not advance")
            seen.add(cursor)
        raise ConfigError("Render history search incomplete; inspect before rerun")

    def vercel_history(self):
        history = []
        until = None
        seen = set()
        for _ in range(20):
            parameters = {"projectId": self.config["project_id"], "limit": 100}
            if until is not None:
                parameters["until"] = until
            page = self.vercel("/v7/deployments?" + urlencode(parameters))
            history.extend(page["deployments"])
            pagination = page.get("pagination")
            require(isinstance(pagination, dict) and "next" in pagination, "Vercel history pagination missing")
            until = pagination["next"]
            if until is None:
                return history
            require(until not in seen, "Vercel history pagination did not advance")
            seen.add(until)
        raise ConfigError("Vercel history search incomplete; inspect before rerun")

    def preflight(self):
        c = self.config
        validate_render(self.render("GET", "/services/" + c["service_id"]), c)
        values = {}
        cursor = None
        for _ in range(20):
            page = self.render("GET", "/services/" + c["service_id"] + "/env-vars?limit=100" +
                               ("&cursor=" + quote(cursor) if cursor else ""))
            for item in page:
                values[item["envVar"]["key"]] = item["envVar"]["value"]
            if len(page) < 100:
                break
            cursor = page[-1]["cursor"]
        else:
            raise ConfigError("Render runtime variable pagination exceeded")
        validate_runtime(values, c, self.env)
        project = self.vercel("/v9/projects/" + c["project_id"])
        account = (self.vercel("/v2/teams/" + c["org_id"]) if c["org_id"].startswith("team_")
                   else self.vercel("/v2/user")["user"])
        validate_vercel(project, account, c)
        require(project.get("installCommand") == "npm ci" and project.get("buildCommand") == "npm run build"
                and project.get("outputDirectory") == "dist", "Vercel build settings mismatch")
        require(project.get("nodeVersion") == "22.x", "Vercel must use Node 22")
        previous = self.alias()
        if previous:
            require(previous.get("projectId") == c["project_id"], "Stable Vercel domain belongs to another project")
            deploy_id = previous.get("deploymentId")
            require(bool(deploy_id), "Previous Vercel deployment identity missing")
            deployment = self.vercel("/v13/deployments/" + deploy_id)
            require(deployment.get("projectId") == c["project_id"] and deployment.get("readyState") == "READY",
                    "Previous Vercel deployment not ready")
            # Record public prior metadata only. Old sites may lack release.json;
            # do not pretend that such a deployment is a verified rollback target.
            try:
                metadata = request_json("GET", c["frontend_origin"] + "/release.json")
                compatible_origin = metadata.get("api_origin") == c["api_origin"]
                previous_sha = metadata.get("commit") if compatible_origin else None
            except (ValueError, TimeoutError, ProviderError):
                previous_sha = None
            self.record(previous_vercel={"id": deploy_id, "commit": previous_sha,
                                         "recovery_requires_compatibility_review": True})
        else:
            self.record(previous_vercel=None)
        self.record(preflight="passed")

    def existing_frontend(self):
        c = self.config
        matches = [d for d in self.vercel_history() if d.get("meta", {}).get("releaseSha") == c["commit"]]
        require(len(matches) <= 1, "Multiple Vercel candidates; inspect before retrying")
        if not matches:
            return False
        candidate = matches[0]
        require(candidate.get("state") == "READY", "Existing Vercel candidate pending/failed; inspect before rerun")
        deployed = self.vercel("/v13/deployments/" + candidate["uid"])
        require(deployed.get("projectId") == c["project_id"] and deployed.get("readyState") == "READY"
                and deployed.get("target") == "production", "Wrong existing Vercel candidate")
        alias = self.alias()
        require(alias and alias.get("deploymentId") == deployed["id"], "Existing candidate is not the stable deployment; review required")
        metadata = request_json("GET", c["frontend_origin"] + "/release.json")
        require(metadata == {"commit": c["commit"], "api_origin": c["api_origin"], "resource_profile": "free"},
                "Existing Vercel candidate metadata mismatch")
        self.record(candidate_vercel={"id": deployed["id"], "commit": c["commit"]}, frontend="reused verified candidate")
        return True

    def ready(self):
        deadline = time.monotonic() + 180
        while time.monotonic() < deadline:
            try:
                ready = request_json("GET", self.config["api_origin"] + "/api/v1/health", deadline=deadline)
                release = request_json("GET", self.config["api_origin"] + "/api/v1/release", deadline=deadline)
                if ready == {"status": "ready"} and release.get("commit") == self.config["commit"]:
                    self.record(api="ready; identity verified")
                    return
            except (ValueError, TimeoutError, ProviderError):
                pass
            time.sleep(min(10, max(0, deadline - time.monotonic())))
        raise RuntimeError("API readiness/identity deadline exceeded")

    def frontend(self):
        c = self.config
        cwd = ROOT / "frontend"
        cli = ["vercel"]
        private = {k: v for k, v in self.env.items() if k not in
                   {"DATABASE_URL", "DATABASE_DIRECT_URL", "RENDER_API_KEY"}}
        private.update(VERCEL_ORG_ID=c["org_id"], VERCEL_PROJECT_ID=c["project_id"],
                       VITE_API_BASE_URL=c["api_origin"], VITE_RESOURCE_PROFILE="free")
        auth = ["--token=" + self.env["VERCEL_TOKEN"]]
        run(cli + ["pull", "--yes", "--environment=production"] + auth, cwd, private)
        linked = cwd / ".vercel" / "project.json"
        settings = json.loads(linked.read_text())
        require(settings.get("projectId") == c["project_id"] and settings.get("orgId") == c["org_id"],
                "Pulled Vercel project identity mismatch")
        project_settings = settings.get("projectSettings", {})
        require(project_settings.get("rootDirectory") in ("frontend", None), "Pulled Vercel root mismatch")
        # CLI runs from frontend. Normalize only the private local link, after
        # validating the remote project's repository root in preflight.
        project_settings["rootDirectory"] = None
        settings["projectSettings"] = project_settings
        linked.write_text(json.dumps(settings))
        pulled = cwd / ".vercel" / ".env.production.local"
        require(pulled.is_file(), "Vercel production settings were not pulled")
        lines = [line for line in pulled.read_text().splitlines()
                 if not line.startswith(("VITE_API_BASE_URL=", "VITE_RESOURCE_PROFILE="))]
        pulled.write_text("\n".join(lines) + "\nVITE_API_BASE_URL=" + c["api_origin"] + "\nVITE_RESOURCE_PROFILE=free\n")
        metadata = {"commit": c["commit"], "api_origin": c["api_origin"], "resource_profile": "free"}
        (cwd / "public" / "release.json").write_text(json.dumps(metadata))
        run(cli + ["build", "--prod"] + auth, cwd, private)
        output = cwd / ".vercel" / "output" / "static" / "release.json"
        require(output.is_file() and json.loads(output.read_text()) == metadata, "Vercel prebuilt metadata mismatch")
        self.record(frontend="build_passed; publishing")
        # Never repeat this mutation on timeout. A rerun requires provider review.
        url = run(cli + ["deploy", "--prebuilt", "--prod", "--yes", "--meta", "releaseSha=" + c["commit"]] + auth,
                  cwd, private)
        require(url.startswith("https://") and "\n" not in url and urlsplit(url).hostname.endswith(".vercel.app"),
                "Vercel deployment URL missing; inspect provider before retry")
        deployed = self.vercel("/v13/deployments/" + quote(urlsplit(url).hostname))
        require(deployed.get("projectId") == c["project_id"] and deployed.get("readyState") == "READY"
                and deployed.get("target") == "production" and deployed.get("meta", {}).get("releaseSha") == c["commit"],
                "Vercel deployed identity/state mismatch")
        self.record(candidate_vercel={"id": deployed["id"], "commit": c["commit"]})
        alias = self.alias()
        require(alias and alias.get("deploymentId") == deployed["id"] and alias.get("projectId") == c["project_id"],
                "Stable Vercel domain does not point to candidate")
        require(request_json("GET", c["frontend_origin"] + "/release.json") == metadata, "Stable frontend identity mismatch")
        self.record(frontend="ready; identity and stable alias verified")

    def execute(self):
        self.preflight()
        c = self.config
        # List before migrations so reruns can distinguish failed/pending/live candidates.
        history = self.render_history()
        prior_live = next((identity(d) for d in history if d.get("status") == "live"), None)
        self.record(previous_render=prior_live)
        candidate_history = [d for d in history if d.get("commit", {}).get("id") == c["commit"]]
        require(len(candidate_history) <= 1 and all(d.get("status") in
                {"live", "created", "queued", "build_in_progress", "pre_deploy_in_progress", "update_in_progress"}
                for d in candidate_history), "Existing failed/ambiguous candidate requires compatibility review")
        self.record(migrations="running", phase="migrations")
        run(["uv", "run", "--locked", "python", "-m", "app.db.migrate"], ROOT / "backend", self.env)
        self.record(migrations="passed", seed="running", phase="seed")
        run(["uv", "run", "--locked", "python", "-m", "app.db.seed"], ROOT / "backend", self.env)
        self.record(seed="passed", api="deploying", phase="api")
        RenderDeployer(self.render, record=self.record).run(c["service_id"], c["commit"], history)
        self.ready()
        self.record(phase="frontend")
        if not self.existing_frontend():
            self.frontend()
        self.record(browser="running", phase="browser")
        public_env = {k: v for k, v in os.environ.items() if k not in
                      {"DATABASE_URL", "DATABASE_DIRECT_URL", "RENDER_API_KEY", "VERCEL_TOKEN"}}
        public_env.update(RELEASE_BASE_URL=c["frontend_origin"], RELEASE_API_BASE_URL=c["api_origin"], RELEASE_SHA=c["commit"])
        run(["npx", "--no-install", "playwright", "test", "--config", "playwright.release.config.ts"],
            ROOT / "frontend", public_env, timeout=600)
        self.record(browser="passed", outcome="passed", phase="complete")

    def summary(self):
        path = self.env.get("GITHUB_STEP_SUMMARY")
        if path:
            with open(path, "a", encoding="utf-8") as stream:
                stream.write("### Release result\n\n```json\n" + json.dumps(self.state, indent=2) + "\n```\n")


def main():
    target = None
    try:
        target = Target(dict(os.environ))
        target.execute()
        return 0
    except Exception:
        # No exception text: HTTP/CLI libraries can contain credentials or private responses.
        if target:
            target.record(outcome="failed", failed_at=target.state["phase"])
        print("Release failed. Review the sanitized state and provider status before retrying.", file=sys.stderr)
        return 1
    finally:
        if target:
            target.summary()


if __name__ == "__main__":
    raise SystemExit(main())
