"""Exact-deploy Render controller. A POST with an uncertain outcome is never repeated."""
import time
from datetime import datetime, timezone
from urllib.parse import urlencode

try:
    from .provider_http import ProviderError
except ImportError:
    from provider_http import ProviderError

PENDING = {"created", "queued", "build_in_progress", "pre_deploy_in_progress", "update_in_progress"}
FAILED = {"build_failed", "pre_deploy_failed", "update_failed", "canceled", "deactivated"}


class DeploymentError(RuntimeError):
    pass


def identity(deploy):
    return {"id": deploy["id"], "commit": deploy.get("commit", {}).get("id"), "status": deploy.get("status")}


class RenderDeployer:
    def __init__(self, request, sleep=time.sleep, poll_seconds=10, attempts=90, record=lambda **_: None):
        self.request, self.sleep = request, sleep
        self.poll_seconds, self.attempts, self.record = poll_seconds, attempts, record
        self.previous = None

    def run(self, service, sha, history):
        deadline = time.monotonic() + 900
        path = "/services/" + service + "/deploys"
        live = [d for d in history if d.get("status") == "live"]
        self.previous = identity(live[0]) if live else None
        self.record(previous_render=self.previous)
        matches = [d for d in history if d.get("commit", {}).get("id") == sha]
        if len(matches) > 1:
            raise DeploymentError("Multiple existing candidate deploys; review required")
        if matches:
            candidate = matches[0]
            if candidate.get("status") not in PENDING | {"live"}:
                raise DeploymentError("Prior candidate failed; compatibility review required before rerun")
        else:
            # Exclude every ID already present. createdAfter further constrains reconciliation on real requests.
            known = {d["id"] for d in history}
            started = datetime.now(timezone.utc).isoformat()
            try:
                candidate = self.request("POST", path, {"commitId": sha, "clearCache": "do_not_clear"})
                if not isinstance(candidate, dict) or not candidate.get("id"):
                    raise ValueError("Missing deployment identity")
            except ProviderError as error:
                # A 5xx may follow an accepted mutation; other HTTP errors fail immediately.
                if error.status < 500:
                    raise
                candidate = self.reconcile(path, sha, known, started, deadline)
            except (TimeoutError, ValueError):
                candidate = self.reconcile(path, sha, known, started, deadline)
        deploy_id = candidate.get("id", "")
        if not deploy_id.startswith("dep-") or not all(c.isalnum() or c == "-" for c in deploy_id):
            raise DeploymentError("Invalid Render deployment identity")
        self.record(candidate_render={"id": deploy_id, "commit": sha, "status": "accepted"})
        # A deadline includes HTTP request/backoff time, not only the polling sleeps.
        for _ in range(self.attempts):
            if time.monotonic() >= deadline:
                break
            current = self.request("GET", path + "/" + deploy_id, deadline=deadline)
            if current.get("id") != deploy_id or current.get("commit", {}).get("id") != sha:
                raise DeploymentError("Render candidate identity mismatch")
            status = current.get("status")
            self.record(candidate_render=identity(current))
            if status == "live":
                return current
            if status not in PENDING:
                raise DeploymentError("Render failed or returned an unknown state")
            self.sleep(min(self.poll_seconds, max(0, deadline - time.monotonic())))
        raise DeploymentError("Render deployment deadline exceeded")

    def reconcile(self, path, sha, known, started, deadline):
        for _ in range(3):
            self.sleep(10)
            entries = self.request("GET", path + "?" + urlencode({"limit": 100, "createdAfter": started}), deadline=deadline)
            if len(entries) >= 100:
                raise DeploymentError("Render reconciliation history truncated; inspect provider")
            found = [entry["deploy"] for entry in entries
                     if entry["deploy"]["id"] not in known and entry["deploy"].get("commit", {}).get("id") == sha]
            if len(found) == 1:
                return found[0]
            if len(found) > 1:
                break
        raise DeploymentError("Render POST outcome ambiguous; inspect provider before retrying")
