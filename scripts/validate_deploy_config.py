"""Fail closed before migrations. Never include credentials in validation errors."""
import json
import os
import re
from urllib.parse import parse_qs, unquote, urlsplit


class ConfigError(RuntimeError):
    pass


def require(condition, label):
    if not condition:
        raise ConfigError(label)


def origin(value, suffix):
    try:
        parsed = urlsplit(value)
        require(parsed.scheme == "https" and parsed.hostname and parsed.hostname.endswith("." + suffix)
                and not parsed.username and not parsed.password and not parsed.port
                and not parsed.path and not parsed.query and not parsed.fragment
                and value == "https://" + parsed.hostname, "Invalid " + suffix + " origin")
    except ValueError:
        raise ConfigError("Invalid origin") from None
    return value


def database(value, pooled):
    try:
        parsed = urlsplit(value)
        host = parsed.hostname or ""
        endpoint = host.split(".")[0]
        parameters = parse_qs(parsed.query, keep_blank_values=True, strict_parsing=True)
        # libpq query keys such as host/user/dbname override the URI authority.
        # Accept only the two TLS options emitted by Neon, with no duplicates.
        require(set(parameters) <= {"sslmode", "channel_binding"}
                and all(len(values) == 1 for values in parameters.values())
                and parameters.get("channel_binding", ["require"]) == ["require"],
                "Unsupported Neon connection parameters")
        require(parsed.scheme in {"postgres", "postgresql"} and parsed.username and parsed.password
                and host.endswith(".neon.tech") and not parsed.fragment
                and parameters.get("sslmode") in (["require"], ["verify-full"])
                and bool(parsed.path.strip("/")) and (parsed.port in (None, 5432)), "Invalid TLS Neon URL")
        require(endpoint.endswith("-pooler") == pooled, "Neon pooling mode mismatch")
        endpoint = endpoint.removesuffix("-pooler")
        require(re.fullmatch(r"ep-[a-z0-9-]+", endpoint), "Invalid Neon endpoint")
        return endpoint, parsed.path, unquote(parsed.username), host.replace("-pooler.", ".", 1)
    except ValueError:
        raise ConfigError("Invalid Neon URL") from None


def validate(env):
    required = ("GITHUB_REF GITHUB_SHA GITHUB_REPOSITORY DEPLOYMENTS_ENABLED RELEASE_TARGET RELEASE_SHA "
                "DATABASE_URL DATABASE_DIRECT_URL NEON_ENDPOINT_ID NEON_STAGING_ENDPOINT NEON_PRODUCTION_ENDPOINT "
                "RENDER_API_KEY VERCEL_TOKEN RENDER_SERVICE_ID API_BASE_URL FRONTEND_BASE_URL VERCEL_ORG_ID "
                "VERCEL_PROJECT_ID RENDER_STAGING_SERVICE_ID RENDER_PRODUCTION_SERVICE_ID "
                "VERCEL_STAGING_PROJECT_ID VERCEL_PRODUCTION_PROJECT_ID").split()
    for key in required:
        require(bool(env.get(key)), "Missing " + key)
    target = env["RELEASE_TARGET"]
    require(target in {"staging", "production"}, "Invalid deployment target")
    require(env["GITHUB_REF"] == "refs/heads/main", "Deployments require main")
    require(env["DEPLOYMENTS_ENABLED"] == "true", "deployment disabled")
    sha = env["RELEASE_SHA"]
    require(re.fullmatch(r"[0-9a-f]{40}", sha) and sha == env["GITHUB_SHA"], "Candidate commit mismatch")
    for stage, prod, current in [("NEON_STAGING_ENDPOINT", "NEON_PRODUCTION_ENDPOINT", "NEON_ENDPOINT_ID"),
                                ("RENDER_STAGING_SERVICE_ID", "RENDER_PRODUCTION_SERVICE_ID", "RENDER_SERVICE_ID"),
                                ("VERCEL_STAGING_PROJECT_ID", "VERCEL_PRODUCTION_PROJECT_ID", "VERCEL_PROJECT_ID")]:
        require(env[stage] != env[prod], "Staging and production must differ: " + current)
        require(env[current] == env[stage if target == "staging" else prod], "Wrong target: " + current)
    require(re.fullmatch(r"srv-[a-zA-Z0-9-]+", env["RENDER_SERVICE_ID"]), "Invalid Render service ID")
    require(re.fullmatch(r"prj[-_a-zA-Z0-9]+", env["VERCEL_PROJECT_ID"]), "Invalid Vercel project ID")
    pooled = database(env["DATABASE_URL"], True)
    direct = database(env["DATABASE_DIRECT_URL"], False)
    require(pooled[0] == direct[0] == env["NEON_ENDPOINT_ID"] and pooled[1] == direct[1]
            and pooled[3] == direct[3] and pooled[2] != direct[2], "Neon endpoint/database/role mismatch")
    return {"target": target, "commit": sha, "repository": env["GITHUB_REPOSITORY"],
            "service_id": env["RENDER_SERVICE_ID"], "project_id": env["VERCEL_PROJECT_ID"],
            "org_id": env["VERCEL_ORG_ID"], "endpoint_id": env["NEON_ENDPOINT_ID"],
            "api_origin": origin(env["API_BASE_URL"], "onrender.com"),
            "frontend_origin": origin(env["FRONTEND_BASE_URL"], "vercel.app")}


def validate_render(service, config):
    details = service.get("serviceDetails", {})
    docker = details.get("envSpecificDetails", {})
    require(service.get("id") == config["service_id"] and service.get("type") == "web_service",
            "Wrong Render service")
    require(service.get("repo", "").removesuffix(".git").rstrip("/") ==
            "https://github.com/" + config["repository"], "Wrong Render repository")
    require(service.get("branch") == "main" and not service.get("rootDir") and
            service.get("autoDeployTrigger") == "off" and service.get("suspended") == "not_suspended",
            "Render branch/auto-deploy/suspension mismatch")
    require(details.get("plan") == "free" and details.get("runtime") == "docker" and
            details.get("numInstances") == 1 and not details.get("disk"), "Render must use one Free Docker instance")
    require(details.get("url") == config["api_origin"] and details.get("healthCheckPath") == "/api/v1/health",
            "Render URL/health mismatch")
    require(docker.get("dockerfilePath", "").removeprefix("./") == "deploy/Dockerfile.api" and
            docker.get("dockerContext") in (".", "./") and not docker.get("dockerCommand"),
            "Render Docker configuration mismatch")


def validate_runtime(values, config, env):
    require(values.get("DATABASE_URL") == env["DATABASE_URL"] and not values.get("DATABASE_DIRECT_URL"),
            "Runtime database must be the pooled application role only")
    try:
        origins = json.loads(values.get("ALLOWED_ORIGINS", "null"))
    except ValueError:
        origins = None
    require(origins == [config["frontend_origin"]], "Runtime CORS origin mismatch")
    limits = {"DATABASE_POOL_MAX_SIZE": "2", "DATABASE_TIMEOUT_SECONDS": "15", "MAX_UPLOAD_BYTES": "5000000",
              "MAX_IMAGE_PIXELS": "2000000", "MAX_IMAGE_SIDE": "2048", "PREVIEW_MAX_EDGE": "1024",
              "MAX_TEMP_IMAGE_BYTES": "200000000", "TEMP_IMAGE_DIR": "/tmp/lumalab/images"}
    require(all(values.get(k) == v for k, v in limits.items()), "Runtime Free resource limits mismatch")


def validate_vercel(project, account, config):
    require(project.get("id") == config["project_id"] and project.get("accountId") == config["org_id"],
            "Wrong Vercel project/account")
    require(account.get("plan", account.get("billing", {}).get("plan")) == "hobby", "Vercel account must be Hobby")
    require(project.get("framework") == "vite" and project.get("rootDirectory") == "frontend",
            "Vercel must use frontend root and Vite")
    require(not project.get("link"), "Disconnect Vercel Git integration before release")


if __name__ == "__main__":
    try:
        print(json.dumps(validate(os.environ), sort_keys=True))
    except ConfigError as error:
        raise SystemExit(str(error)) from None
