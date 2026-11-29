"""Bounded Railway releases. State contains IDs and image digests, never credentials.

Uses a Railway environment-scoped project token (RAILWAY_TOKEN), not an account
token. Only the source-connect step invokes the separately pinned Railway CLI.
"""

import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlsplit
from urllib.request import Request, urlopen

API = "https://backboard.railway.com/graphql/v2"
FAILURES = {"FAILED", "CRASHED", "REMOVED", "SKIPPED", "CANCELLED"}


def required(name):
    value = os.environ.get(name, "").strip()
    if not value:
        raise RuntimeError(f"Missing configuration: {name}")
    return value


def graphql(query, variables=None):
    request = Request(API, json.dumps({"query": query, "variables": variables or {}}).encode(), {
        "Content-Type": "application/json", "Project-Access-Token": required("RAILWAY_TOKEN"),
    })
    try:
        with urlopen(request, timeout=30) as response:
            result = json.load(response)
    except (HTTPError, URLError, TimeoutError, ValueError):
        raise RuntimeError("Railway API unavailable; inspect the deployment before retrying a mutation.") from None
    if result.get("errors") or "data" not in result:
        # API errors can echo input or secrets. Keep them out of public CI logs.
        raise RuntimeError("Railway rejected the operation; check token scope and current API schema.")
    return result["data"]


def save(path, state):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def output(name, value):
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as handle:
            handle.write(f"{name}={value}\n")


def previous_commit():
    origin = required("RELEASE_BASE_URL")
    parsed = urlsplit(origin)
    if parsed.scheme != "https" or parsed.username or parsed.password or parsed.path not in {"", "/"} or parsed.query or parsed.fragment:
        raise RuntimeError("RELEASE_BASE_URL must be an HTTPS origin.")
    try:
        with urlopen(origin.rstrip("/") + "/release.json", timeout=30) as response:
            commit = json.load(response)["commit"]
    except (HTTPError, URLError, TimeoutError, ValueError, KeyError):
        raise RuntimeError("Cannot establish the previous release identity; release stopped before mutation.") from None
    if not re.fullmatch(r"[a-f0-9]{40}", commit):
        raise RuntimeError("Previous release has no valid commit identity.")
    return commit


def deployment(identifier):
    return graphql("query($id:String!){deployment(id:$id){id status canRollback}}", {"id": identifier})["deployment"]


def wait_for_deployment(identifier, timeout=600):
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        current = deployment(identifier)
        if not current:
            raise RuntimeError("Railway did not return the requested deployment.")
        status = current["status"]
        if status != last:
            print(f"Deployment {identifier}: {status}", flush=True)
            last = status
        if status == "SUCCESS":
            return
        if status in FAILURES:
            raise RuntimeError("Railway deployment failed.")
        time.sleep(10)
    raise RuntimeError("Railway deployment timed out; inspect its status before any retry.")


def target():
    project = required("RAILWAY_PROJECT_ID")
    environment = required("RAILWAY_ENVIRONMENT_ID")
    service = required("RAILWAY_SERVICE_ID")
    scope = graphql("query{projectToken{projectId environmentId}}")['projectToken']
    if not scope or scope["projectId"] != project or scope["environmentId"] != environment:
        raise RuntimeError("Railway token does not match the configured project and environment.")
    # Also proves the service exists in this token's environment before a mutation.
    instance = graphql(
        "query($s:String!,$e:String!){serviceInstance(serviceId:$s,environmentId:$e){latestDeployment{id status}}}",
        {"s": service, "e": environment},
    )["serviceInstance"]
    if not instance:
        raise RuntimeError("Create the Railway service instance before enabling releases.")
    return project, environment, service, instance


def deploy(image, state_path):
    if not re.fullmatch(r"ghcr\.io/[a-z0-9._/-]+@sha256:[a-f0-9]{64}", image):
        raise RuntimeError("Release image must be a GHCR reference pinned by sha256 digest.")
    project, environment, service, instance = target()
    previous = instance.get("latestDeployment")
    if previous and previous["status"] not in {"SUCCESS", "SLEEPING"}:
        raise RuntimeError("Existing deployment is not stable. Resolve it before releasing.")
    state = {"project": project, "environment": environment, "service": service,
             "image": image, "previous": previous["id"] if previous else None,
             "candidate": None, "phase": "prepared",
             "previous_commit": previous_commit() if previous else None}
    save(state_path, state)
    executable = shutil.which("railway")
    if not executable:
        raise RuntimeError("Install the pinned Railway CLI documented in the release workflow.")
    # Persist before mutation: a transport failure may occur after Railway applies it.
    state["phase"] = "source-changing"
    save(state_path, state)
    result = subprocess.run([executable, "service", "source", "connect", "--image", image,
                             "--project", project, "--environment", environment,
                             "--service", service, "--json"], capture_output=True, timeout=90)
    if result.returncode:
        raise RuntimeError("Railway source update failed; consult the saved release state.")
    candidate = graphql(
        "mutation($s:String!,$e:String!){serviceInstanceDeployV2(serviceId:$s,environmentId:$e)}",
        {"s": service, "e": environment},
    )["serviceInstanceDeployV2"]
    if not candidate:
        raise RuntimeError("Railway returned no deployment ID.")
    state.update(candidate=candidate, phase="deploying")
    save(state_path, state)
    wait_for_deployment(candidate)
    state["phase"] = "awaiting-smoke"
    save(state_path, state)


def recover(state_path):
    if not state_path.is_file():
        print("No release mutation was recorded; no rollback attempted.")
        return
    state = json.loads(state_path.read_text(encoding="utf-8"))
    if state["phase"] == "prepared":
        print("No release mutation was started; no rollback needed.")
        return
    project, environment, service, _ = target()
    if (project, environment, service) != (state["project"], state["environment"], state["service"]):
        raise RuntimeError("Recovery target differs from the release state.")
    previous = state["previous"]
    previous_status = deployment(previous) if previous else None
    if not previous_status or not previous_status.get("canRollback"):
        state["phase"] = "manual-recovery-required"
        save(state_path, state)
        raise RuntimeError("No eligible rollback deployment. First release or expired retention requires manual recovery.")
    restored = graphql("mutation($id:String!){deploymentRollback(id:$id){id status}}", {"id": previous})["deploymentRollback"]
    if not restored:
        raise RuntimeError("Railway returned no rollback deployment.")
    state.update(recovery=restored["id"], phase="recovering")
    save(state_path, state)
    wait_for_deployment(restored["id"])
    state["phase"] = "recovered-awaiting-smoke"
    save(state_path, state)
    output("recovered", "true")
    output("previous_sha", state["previous_commit"])


def validate_database(expected):
    endpoints = []
    databases = []
    for name, pooled in (("DATABASE_URL", True), ("DATABASE_DIRECT_URL", False)):
        parsed = urlsplit(required(name))
        host = parsed.hostname or ""
        endpoint = host.split(".")[0]
        if (parsed.scheme not in {"postgres", "postgresql"} or not host.endswith(".neon.tech")
                or not parsed.username or not parsed.password or not parsed.path.strip("/")
                or parse_qs(parsed.query).get("sslmode", [""])[0] not in {"require", "verify-ca", "verify-full"}
                or endpoint.endswith("-pooler") != pooled):
            raise RuntimeError(f"{name} must be the correct Neon TLS {'pooled' if pooled else 'direct'} URL.")
        endpoints.append(host.replace("-pooler.", ".", 1))
        databases.append(parsed.path)
    if endpoints[0] != endpoints[1] or databases[0] != databases[1] or endpoints[0].split(".")[0] != expected:
        raise RuntimeError("Database URLs do not match the expected Neon endpoint and database.")
    print("Neon connection targets validated; credentials were not printed.")


def mark_verified(state_path):
    state = json.loads(state_path.read_text(encoding="utf-8"))
    phases = {"awaiting-smoke": "verified", "recovered-awaiting-smoke": "recovered-verified"}
    if state.get("phase") not in phases:
        raise RuntimeError("Release state is not awaiting smoke verification.")
    state["phase"] = phases[state["phase"]]
    save(state_path, state)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    release = commands.add_parser("deploy")
    release.add_argument("--image", required=True)
    release.add_argument("--state", type=Path, required=True)
    recovery = commands.add_parser("recover")
    recovery.add_argument("--state", type=Path, required=True)
    database = commands.add_parser("check-database")
    database.add_argument("--expected-endpoint", required=True)
    verified = commands.add_parser("mark-verified")
    verified.add_argument("--state", type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.command == "deploy":
            deploy(args.image, args.state)
        elif args.command == "recover":
            recover(args.state)
        elif args.command == "mark-verified":
            mark_verified(args.state)
        else:
            validate_database(args.expected_endpoint)
    except (RuntimeError, OSError, ValueError, subprocess.TimeoutExpired) as error:
        # Only controlled RuntimeError strings are suitable for public logs.
        print(str(error) if isinstance(error, RuntimeError) else "Release operation failed; inspect saved state.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
