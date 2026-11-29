"""Exercise failure boundaries without Docker, Neon, Railway or network calls."""

import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location("release", Path(__file__).parents[1] / "release.py")
release = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release)

DIRECT = "postgresql://owner:secret@ep-stage.us-east-2.aws.neon.tech/app?sslmode=require"
POOLED = "postgresql://app:secret@ep-stage-pooler.us-east-2.aws.neon.tech/app?sslmode=require"
IMAGE = "ghcr.io/roktimtaye/lumalab@sha256:" + "a" * 64


class DatabaseTargets(unittest.TestCase):
    def test_matching_pooled_runtime_and_direct_migration_urls(self):
        with patch.dict(os.environ, {"DATABASE_URL": POOLED, "DATABASE_DIRECT_URL": DIRECT}):
            release.validate_database("ep-stage")

    def test_wrong_branch_database_pooling_and_tls_stop_before_migration(self):
        variants = [
            (POOLED, DIRECT.replace("ep-stage", "ep-production")),
            (POOLED, DIRECT.replace("/app?", "/other?")),
            (DIRECT, DIRECT), (POOLED, POOLED),
            (POOLED.replace("require", "disable"), DIRECT),
        ]
        for pooled, direct in variants:
            with self.subTest(pooled=pooled, direct=direct), patch.dict(os.environ, {
                "DATABASE_URL": pooled, "DATABASE_DIRECT_URL": direct,
            }), self.assertRaises(RuntimeError):
                release.validate_database("ep-stage")
        with patch.dict(os.environ, {"DATABASE_URL": POOLED, "DATABASE_DIRECT_URL": DIRECT}), self.assertRaises(RuntimeError):
            release.validate_database("ep-production")


class ReleaseBoundaries(unittest.TestCase):
    def test_mutable_image_never_contacts_railway(self):
        with patch.object(release, "target") as target, self.assertRaises(RuntimeError):
            release.deploy("ghcr.io/example/app:latest", Path("unused.json"))
        target.assert_not_called()

    def test_wrong_environment_token_never_changes_source(self):
        with patch.dict(os.environ, {
            "RAILWAY_PROJECT_ID": "p", "RAILWAY_ENVIRONMENT_ID": "staging", "RAILWAY_SERVICE_ID": "s",
        }), patch.object(release, "graphql", return_value={"projectToken": {
            "projectId": "p", "environmentId": "production",
        }}), patch.object(release.subprocess, "run") as run, self.assertRaises(RuntimeError):
            release.target()
        run.assert_not_called()

    def test_unstable_previous_deployment_blocks_release(self):
        with patch.object(release, "target", return_value=("p", "e", "s", {
            "latestDeployment": {"id": "old", "status": "DEPLOYING"},
        })), patch.object(release.subprocess, "run") as run, self.assertRaises(RuntimeError):
            release.deploy(IMAGE, Path("unused.json"))
        run.assert_not_called()

    def test_source_failure_keeps_recovery_checkpoint(self):
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory) / "state.json"
            with patch.object(release, "target", return_value=("p", "e", "s", {"latestDeployment": None})), \
                    patch.object(release.shutil, "which", return_value="railway"), \
                    patch.object(release.subprocess, "run", side_effect=OSError("unavailable")), self.assertRaises(OSError):
                release.deploy(IMAGE, state)
            self.assertEqual(json.loads(state.read_text())["phase"], "source-changing")

    def test_failed_candidate_does_not_pass_as_deployed(self):
        with patch.object(release, "deployment", return_value={"status": "FAILED"}), self.assertRaises(RuntimeError):
            release.wait_for_deployment("candidate")

    def test_timeout_does_not_repeat_deployment_mutation(self):
        with patch.object(release, "deployment") as deployment, \
                patch.object(release.time, "monotonic", side_effect=[0, 601]), self.assertRaises(RuntimeError):
            release.wait_for_deployment("candidate")
        deployment.assert_not_called()

    def test_first_release_requires_manual_recovery(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "state.json"
            release.save(path, {"project": "p", "environment": "e", "service": "s", "previous": None, "phase": "deploying"})
            with patch.object(release, "target", return_value=("p", "e", "s", {})), self.assertRaises(RuntimeError):
                release.recover(path)
            self.assertEqual(json.loads(path.read_text())["phase"], "manual-recovery-required")

    def test_recovery_cannot_cross_environments(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "state.json"
            release.save(path, {"project": "p", "environment": "staging", "service": "s", "phase": "deploying"})
            with patch.object(release, "target", return_value=("p", "production", "s", {})), \
                    patch.object(release, "deployment") as deployment, self.assertRaises(RuntimeError):
                release.recover(path)
            deployment.assert_not_called()

    def test_only_smoke_eligible_states_can_be_marked_verified(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "state.json"
            for phase, expected in (("awaiting-smoke", "verified"), ("recovered-awaiting-smoke", "recovered-verified")):
                release.save(path, {"phase": phase})
                release.mark_verified(path)
                self.assertEqual(json.loads(path.read_text())["phase"], expected)
            release.save(path, {"phase": "deploying"})
            with self.assertRaises(RuntimeError):
                release.mark_verified(path)


if __name__ == "__main__":
    unittest.main()
