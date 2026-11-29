"""Release safety boundaries; provider calls are mocked, never real mutations."""
import copy
import unittest
from unittest.mock import Mock

from scripts.validate_deploy_config import ConfigError, validate, validate_render, validate_vercel
from scripts.deploy_render import RenderDeployer, DeploymentError

SHA = "a" * 40


def configuration():
    return {
        "GITHUB_REF": "refs/heads/main", "GITHUB_SHA": SHA,
        "GITHUB_REPOSITORY": "RoktimTaye/LumaLab", "DEPLOYMENTS_ENABLED": "true",
        "RELEASE_TARGET": "staging", "RELEASE_SHA": SHA,
        "DATABASE_URL": "postgresql://reader:private@ep-stage-pooler.us-east-2.aws.neon.tech/catalog?sslmode=require",
        "DATABASE_DIRECT_URL": "postgresql://owner:private@ep-stage.us-east-2.aws.neon.tech/catalog?sslmode=require",
        "NEON_ENDPOINT_ID": "ep-stage", "NEON_STAGING_ENDPOINT": "ep-stage",
        "NEON_PRODUCTION_ENDPOINT": "ep-prod", "RENDER_API_KEY": "private", "VERCEL_TOKEN": "private",
        "RENDER_SERVICE_ID": "srv-stage", "API_BASE_URL": "https://api-stage.onrender.com",
        "FRONTEND_BASE_URL": "https://site-stage.vercel.app", "VERCEL_ORG_ID": "user-owner",
        "VERCEL_PROJECT_ID": "prj-stage", "RENDER_STAGING_SERVICE_ID": "srv-stage",
        "RENDER_PRODUCTION_SERVICE_ID": "srv-prod", "VERCEL_STAGING_PROJECT_ID": "prj-stage",
        "VERCEL_PRODUCTION_PROJECT_ID": "prj-prod",
    }


def service():
    return {"id": "srv-stage", "name": "lumalab-api-staging", "type": "web_service",
            "repo": "https://github.com/RoktimTaye/LumaLab", "branch": "main", "rootDir": "",
            "autoDeployTrigger": "off", "suspended": "not_suspended", "serviceDetails": {
                "plan": "free", "runtime": "docker", "numInstances": 1,
                "url": "https://api-stage.onrender.com", "healthCheckPath": "/api/v1/health",
                "envSpecificDetails": {"dockerfilePath": "deploy/Dockerfile.api", "dockerContext": ".",
                                       "dockerCommand": ""}}}


class ConfigTests(unittest.TestCase):
    def test_valid_target(self):
        self.assertEqual(validate(configuration())["target"], "staging")

    def test_wrong_targets_fail_closed_without_secrets_in_errors(self):
        cases = {
            "GITHUB_REF": "refs/heads/feature", "RELEASE_TARGET": "preview",
            "RELEASE_SHA": "b" * 40, "DEPLOYMENTS_ENABLED": "false", "VERCEL_TOKEN": "",
            "NEON_PRODUCTION_ENDPOINT": "ep-stage", "NEON_ENDPOINT_ID": "ep-prod",
            "RENDER_SERVICE_ID": "srv-prod", "VERCEL_PROJECT_ID": "prj-prod",
            "RENDER_PRODUCTION_SERVICE_ID": "srv-stage", "VERCEL_PRODUCTION_PROJECT_ID": "prj-stage",
            "API_BASE_URL": "https://api-stage.onrender.com/api",
            "FRONTEND_BASE_URL": "https://user:private@site-stage.vercel.app",
            "DATABASE_DIRECT_URL": "postgresql://owner:private@ep-prod.neon.tech/catalog?sslmode=require",
            "DATABASE_URL": "postgresql://reader:private@ep-stage-pooler.neon.tech/catalog?sslmode=disable",
        }
        for key, value in cases.items():
            with self.subTest(key=key):
                env = configuration() | {key: value}
                with self.assertRaises(ConfigError) as caught:
                    validate(env)
                self.assertNotIn("private", str(caught.exception))

    def test_invalid_origin_variations(self):
        for value in ["http://api.onrender.com", "https://api.onrender.com/", "https://api.onrender.com?q=x",
                      "https://api.onrender.com#x", "https://api.onrender.com:443", "https://evil.test"]:
            with self.subTest(value=value), self.assertRaises(ConfigError):
                validate(configuration() | {"API_BASE_URL": value})

    def test_database_role_database_and_hostname_separation(self):
        for url in ["postgresql://owner:private@ep-stage-pooler.neon.tech/catalog?sslmode=require",
                    "postgresql://reader:private@ep-stage-pooler.neon.tech/other?sslmode=require",
                    "postgresql://reader:private@ep-stage-pooler.evil.test/catalog?sslmode=require"]:
            with self.subTest(url=url), self.assertRaises(ConfigError):
                validate(configuration() | {"DATABASE_URL": url})

    def test_libpq_query_overrides_cannot_redirect_connection_or_change_role(self):
        # libpq lets query parameters override the URI authority and username.
        for query in ['host=ep-prod.neon.tech', 'hostaddr=127.0.0.1', 'user=owner', 'dbname=production',
                      'service=production', 'options=-csearch_path%3Dprivate', 'sslmode=disable',
                      'sslmode=require', 'channel_binding=disable']:
            env = configuration()
            env['DATABASE_URL'] += '&' + query
            with self.subTest(query=query), self.assertRaises(ConfigError):
                validate(env)

    def test_provider_service_must_match_before_migration(self):
        config = validate(configuration())
        validate_render(service(), config)
        for key, value in [("id", "srv-prod"), ("branch", "feature"), ("repo", "https://github.com/other/repo"),
                           ("autoDeployTrigger", "commit"), ("suspended", "suspended")]:
            with self.subTest(key=key), self.assertRaises(ConfigError):
                validate_render(service() | {key: value}, config)
        for key, value in [("plan", "starter"), ("runtime", "python"), ("numInstances", 2),
                           ("url", "https://prod.onrender.com")]:
            data = copy.deepcopy(service())
            data["serviceDetails"][key] = value
            with self.subTest(key=key), self.assertRaises(ConfigError):
                validate_render(data, config)

    def test_vercel_project_and_plan_are_verified(self):
        project = {"id": "prj-stage", "accountId": "user-owner", "framework": "vite", "rootDirectory": "frontend"}
        config = validate(configuration())
        validate_vercel(project, {"plan": "hobby"}, config)
        for changed in [project | {"id": "prj-prod"}, project | {"rootDirectory": "frontend/frontend"}]:
            with self.assertRaises(ConfigError):
                validate_vercel(changed, {"plan": "hobby"}, config)
        with self.assertRaises(ConfigError):
            validate_vercel(project, {"plan": "pro"}, config)


def deploy(identity="dep-candidate", status="live", sha=SHA):
    return {"id": identity, "status": status, "commit": {"id": sha}, "createdAt": "2026-11-29T00:00:01Z"}


class RenderTests(unittest.TestCase):
    def controller(self, responses):
        request = Mock(side_effect=responses)
        return RenderDeployer(request, sleep=lambda _: None, poll_seconds=0, attempts=3), request

    def test_exact_commit_and_deploy_are_required(self):
        runner, request = self.controller([deploy(), deploy()])
        result = runner.run("srv-stage", SHA, [])
        self.assertEqual(result["id"], "dep-candidate")
        self.assertEqual(request.call_args_list[0].args[2], {"commitId": SHA, "clearCache": "do_not_clear"})
        for bad in [deploy(sha="b" * 40), deploy(identity="dep-other")]:
            runner, _ = self.controller([deploy(), bad])
            with self.assertRaises(DeploymentError):
                runner.run("srv-stage", SHA, [])

    def test_ambiguous_post_reconciles_without_second_mutation(self):
        runner, request = self.controller([TimeoutError(), [{"deploy": deploy(status="build_in_progress")}], deploy()])
        self.assertEqual(runner.run("srv-stage", SHA, [])["id"], "dep-candidate")
        self.assertEqual(sum(call.args[0] == "POST" for call in request.call_args_list), 1)

    def test_ambiguous_or_missing_reconciliation_stops(self):
        for found in [[], [{"deploy": deploy()}, {"deploy": deploy("dep-second")}]]:
            runner, request = self.controller([TimeoutError(), found, found, found])
            with self.assertRaises(DeploymentError):
                runner.run("srv-stage", SHA, [])
            self.assertEqual(sum(call.args[0] == "POST" for call in request.call_args_list), 1)

    def test_terminal_unknown_and_timeout_are_failures(self):
        for status in ["build_failed", "update_failed", "pre_deploy_failed", "canceled", "deactivated", "unknown"]:
            runner, _ = self.controller([deploy(), deploy(status=status)])
            with self.subTest(status=status), self.assertRaises(DeploymentError):
                runner.run("srv-stage", SHA, [])
        runner, _ = self.controller([deploy()] + [deploy(status="queued")] * 3)
        with self.assertRaises(DeploymentError):
            runner.run("srv-stage", SHA, [])

    def test_rerun_reuses_live_or_pending_candidate(self):
        runner, request = self.controller([deploy()])
        runner.run("srv-stage", SHA, [deploy(status="queued")])
        self.assertFalse(any(call.args[0] == "POST" for call in request.call_args_list))

    def test_first_deployment_has_no_rollback_and_failed_history_requires_review(self):
        runner, _ = self.controller([deploy(), deploy()])
        runner.run("srv-stage", SHA, [])
        self.assertIsNone(runner.previous)
        runner, request = self.controller([])
        with self.assertRaises(DeploymentError):
            runner.run("srv-stage", SHA, [deploy(status="build_failed")])
        request.assert_not_called()


if __name__ == "__main__":
    unittest.main()
