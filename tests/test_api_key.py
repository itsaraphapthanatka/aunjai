"""
BUG-045 regression: the MAAC data API must refuse requests without X-API-Key
once MAAC_API_KEY is set, and stay open (unchanged) while it is unset.

Runs without a database: db_handler is replaced by an in-memory fake before
api_server is imported. No pytest in the app image, so this is plain unittest:

    python -m unittest tests.test_api_key -v
"""
import os
import sys
import types
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class _FakeDB:
    def __init__(self):
        self.settings = {"maac_active_env": "production"}

    def get_setting(self, key, default=None):
        return self.settings.get(key, default)

    def get_all_settings(self):
        return dict(self.settings)

    def update_setting(self, key, value):
        self.settings[key] = value

    def get_all_contacts(self, limit=50, offset=0, status=None, tag=None, search=None):
        return {"total": 1, "contacts": [{"id": 1, "display_name": "fake"}]}

    def get_all_tags(self):
        return ["fake-tag"]

    def get_performance_summary(self):
        return []

    def __getattr__(self, name):  # anything else the app touches at import
        return lambda *a, **k: None


_fake_db_module = types.ModuleType("db_handler")
_fake_db_module.DatabaseHandler = _FakeDB
sys.modules["db_handler"] = _fake_db_module

os.environ.pop("MAAC_API_KEY", None)
from fastapi.testclient import TestClient  # noqa: E402

import api_key_auth  # noqa: E402
import api_server  # noqa: E402

# never call CrescLab from a test
for _name in ("sync_all_tags", "sync_all_contacts", "sync_all_events", "sync_performance"):
    setattr(api_server.maac, _name, lambda *a, **k: None)

KEY = "test-key-0123456789abcdef"

GUARDED = [
    ("GET", "/api/contacts?limit=1", None),
    ("GET", "/api/tags", None),
    ("GET", "/api/performance", None),
    ("GET", "/api/settings", None),
    ("POST", "/api/settings", {"some_setting": "x"}),
    ("POST", "/sync/contacts", None),
    ("POST", "/sync/performance/1", None),
]

OPEN = ["/health", "/", "/admin", "/webhook", "/line/webhook"]


class ApiKeyGuardTest(unittest.TestCase):
    def setUp(self):
        self._saved = os.environ.get("MAAC_API_KEY")
        self.client = TestClient(api_server.app)

    def tearDown(self):
        if self._saved is None:
            os.environ.pop("MAAC_API_KEY", None)
        else:
            os.environ["MAAC_API_KEY"] = self._saved

    def _call(self, method, path, body, headers=None):
        return self.client.request(method, path, json=body, headers=headers or {})

    # ── key set: enforce ────────────────────────────────────────────────
    def test_missing_key_is_401(self):
        os.environ["MAAC_API_KEY"] = KEY
        for method, path, body in GUARDED:
            with self.subTest(path=path, method=method):
                r = self._call(method, path, body)
                self.assertEqual(r.status_code, 401, r.text)
                self.assertNotIn("fake", r.text)

    def test_wrong_key_is_401(self):
        os.environ["MAAC_API_KEY"] = KEY
        for method, path, body in GUARDED:
            for bad in ("wrong", KEY[:-1], KEY + "x", " ", "กข"):
                with self.subTest(path=path, bad=bad):
                    r = self._call(method, path, body, {"X-API-Key": bad.encode("utf-8")})
                    self.assertEqual(r.status_code, 401, r.text)

    def test_right_key_is_200(self):
        os.environ["MAAC_API_KEY"] = KEY
        for method, path, body in GUARDED:
            with self.subTest(path=path, method=method):
                r = self._call(method, path, body, {"X-API-Key": KEY})
                self.assertEqual(r.status_code, 200, r.text)

    def test_header_name_is_case_insensitive(self):
        os.environ["MAAC_API_KEY"] = KEY
        r = self._call("GET", "/api/contacts?limit=1", None, {"x-api-key": KEY})
        self.assertEqual(r.status_code, 200)

    def test_settings_post_without_key_changes_nothing(self):
        os.environ["MAAC_API_KEY"] = KEY
        before = dict(api_server.maac.db.settings)
        r = self._call("POST", "/api/settings", {"maac_custom_base_url": "https://evil.example"})
        self.assertEqual(r.status_code, 401)
        self.assertEqual(api_server.maac.db.settings, before)

    def test_open_endpoints_need_no_key(self):
        os.environ["MAAC_API_KEY"] = KEY
        for path in OPEN:
            with self.subTest(path=path):
                r = self.client.get(path)
                self.assertNotEqual(r.status_code, 401, path)

    # ── key unset: behaviour unchanged, warning logged ──────────────────
    def test_unset_key_keeps_api_open_and_warns_once(self):
        os.environ.pop("MAAC_API_KEY", None)
        api_key_auth._warned_unset = False
        with self.assertLogs("MAAC-Web-Middleware", level="WARNING") as logs:
            for method, path, body in GUARDED:
                with self.subTest(path=path, method=method):
                    self.assertEqual(self._call(method, path, body).status_code, 200)
        warnings = [m for m in logs.output if "MAAC_API_KEY is not set" in m]
        self.assertEqual(len(warnings), 1, logs.output)

    def test_blank_key_counts_as_unset(self):
        os.environ["MAAC_API_KEY"] = "   "
        self.assertEqual(self._call("GET", "/api/tags", None).status_code, 200)

    # ── every /api/* and /sync/* route is either guarded or deliberately open ──
    def test_route_inventory(self):
        guarded_paths = {p.split("?")[0] for _, p, _ in GUARDED}
        guarded_templates = {"/sync/performance/{event_id}"} | (guarded_paths - {"/sync/performance/1"})
        deliberately_open_prefixes = ("/api/pinecone/",)  # public video/quiz content, no personal data
        for route in api_server.app.routes:
            path = getattr(route, "path", "")
            if not (path.startswith("/api/") or path.startswith("/sync/")):
                continue
            if path.startswith(deliberately_open_prefixes):
                continue
            with self.subTest(path=path):
                self.assertIn(path, guarded_templates, "new data route without a decision on X-API-Key")
                deps = [d.call for d in route.dependant.dependencies]
                self.assertIn(api_key_auth.require_api_key, deps)


if __name__ == "__main__":
    unittest.main()
