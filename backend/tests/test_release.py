import json
import unittest
from unittest.mock import patch

from fastapi import FastAPI
from app.routes.release import router
from test_hardening import request


class ReleaseTests(unittest.TestCase):
    def test_identity_is_runtime_commit_or_null_and_not_cached(self):
        app = FastAPI()
        app.include_router(router, prefix="/api/v1")
        for sha, expected in [("a" * 40, "a" * 40), ("private-invalid-value", None)]:
            with patch.dict("os.environ", {"RENDER_GIT_COMMIT": sha}):
                status, headers, body = request(app, "/api/v1/release")
            self.assertEqual(status, 200)
            self.assertEqual(json.loads(body), {"commit": expected})
            self.assertEqual(headers[b"cache-control"], b"no-store")
