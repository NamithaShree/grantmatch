"""Unit and API tests for GrantMatch MVP."""

from __future__ import annotations

import json
import tempfile
import threading
import unittest
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

from backend.db import init_db, list_schemes, list_sources
from backend.matcher import extract_profile_from_vision, match_schemes
from backend.server import GrantMatchHandler


class GrantMatchTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmpdir.name) / "test.db"
        init_db(self.db_path)

    def tearDown(self) -> None:
        self.tmpdir.cleanup()

    def test_seed_is_idempotent(self) -> None:
        init_db(self.db_path)
        schemes = list_schemes(self.db_path)
        sources = list_sources(self.db_path)
        self.assertEqual(len(schemes), 16)
        self.assertEqual(len(sources), 6)

    def test_vision_extraction_detects_karnataka_agritech_prototype(self) -> None:
        inferred = extract_profile_from_vision(
            "Building a crop disease AI app for farmers in Bengaluru, Karnataka at prototype stage."
        )
        self.assertEqual(inferred["state"], "Karnataka")
        self.assertEqual(inferred["stage"], "Prototype")
        self.assertIn(inferred["sector"], ("AgriTech", "AI / DeepTech"))

    def test_state_and_dpiit_gates(self) -> None:
        schemes = list_schemes(self.db_path)
        res = match_schemes(
            schemes=schemes,
            vision="Prototype AI startup in Karnataka seeking seed grant",
            sector="AI / DeepTech",
            stage="Prototype",
            state="Karnataka",
            dpiit_status="Yes",
        )
        by_id = {item["id"]: item for item in res["results"]}
        self.assertEqual(by_id["karnataka-elevate"]["verdict"], "Potential Match")
        self.assertEqual(by_id["sisfs"]["verdict"], "Potential Match")

        # When outside Karnataka, Karnataka Elevate must be Not Eligible
        res_other = match_schemes(
            schemes=schemes,
            vision="Prototype AI startup seeking seed grant",
            sector="AI / DeepTech",
            stage="Prototype",
            state="All India",
            dpiit_status="No",
        )
        by_id_other = {item["id"]: item for item in res_other["results"]}
        self.assertEqual(by_id_other["karnataka-elevate"]["verdict"], "More Info Needed")
        self.assertEqual(by_id_other["sisfs"]["verdict"], "More Info Needed")

    def test_http_endpoints(self) -> None:
        GrantMatchHandler.db_path = self.db_path
        server = ThreadingHTTPServer(("127.0.0.1", 0), GrantMatchHandler)
        port = server.server_port
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health") as resp:
                self.assertEqual(resp.status, 200)
                self.assertEqual(json.loads(resp.read())["status"], "ok")

            req = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/match",
                data=json.dumps({
                    "vision": "AI prototype for farmers in Bengaluru Karnataka seeking Rs 20 lakh grant",
                    "dpiit_status": "Yes",
                }).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req) as resp:
                self.assertEqual(resp.status, 200)
                payload = json.loads(resp.read())
                self.assertGreater(payload["counts"]["potential_match"], 0)
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    unittest.main()

