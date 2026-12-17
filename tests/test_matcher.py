"""Unit and API tests for GrantMatch MVP."""

from __future__ import annotations

import json
import tempfile
import threading
import unittest
import urllib.error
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
        self.assertEqual(len(schemes), 22)
        self.assertEqual(len(sources), 12)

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

            # GET / serves HTML UI
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/") as resp:
                self.assertEqual(resp.status, 200)
                self.assertIn(b"GrantMatch", resp.read())

            # GET /api/schemes & /api/sources
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/schemes") as resp:
                self.assertEqual(resp.status, 200)
                self.assertEqual(len(json.loads(resp.read())["items"]), 22)
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/sources") as resp:
                self.assertEqual(resp.status, 200)
                self.assertEqual(len(json.loads(resp.read())["items"]), 12)

            # POST /api/match validation error (<10 chars)
            bad_req = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/match",
                data=json.dumps({"vision": "too short"}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(bad_req)
            self.assertEqual(ctx.exception.code, 400)

            # POST /api/schemes without admin token returns 401
            unauth_create = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/schemes",
                data=json.dumps({"id": "unauth-test"}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with self.assertRaises(urllib.error.HTTPError) as ctx_401:
                urllib.request.urlopen(unauth_create)
            self.assertEqual(ctx_401.exception.code, 401)

            # POST /api/admin/login with wrong password returns 401
            bad_login = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/admin/login",
                data=json.dumps({"username": "admin", "password": "wrong"}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with self.assertRaises(urllib.error.HTTPError) as ctx_bad_login:
                urllib.request.urlopen(bad_login)
            self.assertEqual(ctx_bad_login.exception.code, 401)

            # POST /api/admin/login with valid credentials returns token
            ok_login = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/admin/login",
                data=json.dumps({"username": "admin", "password": "grantmatch123"}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(ok_login) as resp:
                self.assertEqual(resp.status, 200)
                admin_token = json.loads(resp.read())["token"]

            # POST /api/schemes creates a custom scheme when authorized
            create_req = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/schemes",
                data=json.dumps({
                    "id": "test-custom-grant",
                    "name": "Test Custom Grant",
                    "ministry": "Test Ministry",
                    "support_type": "Grant",
                    "funding_range": "Up to Rs 10 Lakh",
                    "summary": "Custom test grant for unit testing.",
                    "eligibility_notes": "Must be a test startup.",
                    "official_url": "https://example.gov.in",
                }).encode("utf-8"),
                headers={"Content-Type": "application/json", "X-Admin-Token": admin_token},
                method="POST",
            )
            with urllib.request.urlopen(create_req) as resp:
                self.assertEqual(resp.status, 201)
                self.assertEqual(json.loads(resp.read())["id"], "test-custom-grant")

            # POST /api/schemes/<id>/verify marks scheme verified
            verify_req = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/schemes/test-custom-grant/verify",
                data=b"{}",
                headers={"Content-Type": "application/json", "X-Admin-Token": admin_token},
                method="POST",
            )
            with urllib.request.urlopen(verify_req) as resp:
                self.assertEqual(resp.status, 200)
                self.assertEqual(json.loads(resp.read())["status"], "verified")

            # Unknown scheme verify returns 404
            missing_verify = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/schemes/does-not-exist/verify",
                data=b"{}",
                headers={"Content-Type": "application/json", "X-Admin-Token": admin_token},
                method="POST",
            )
            with self.assertRaises(urllib.error.HTTPError) as ctx_404:
                urllib.request.urlopen(missing_verify)
            self.assertEqual(ctx_404.exception.code, 404)

            # POST /api/schemes/<id>/opt increments and decrements opted_count
            opt_inc = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/schemes/sisfs/opt",
                data=json.dumps({"delta": 1}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(opt_inc) as resp:
                self.assertEqual(resp.status, 200)
                self.assertEqual(json.loads(resp.read())["opted_count"], 1)

            opt_dec = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/schemes/sisfs/opt",
                data=json.dumps({"delta": -1}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(opt_dec) as resp:
                self.assertEqual(resp.status, 200)
                self.assertEqual(json.loads(resp.read())["opted_count"], 0)
        finally:
            server.shutdown()
            server.server_close()

    def test_vision_extraction_additional_sectors_and_support_filter(self) -> None:
        bio = extract_profile_from_vision(
            "Developing a low-cost diagnostic medical device for clinics at proof of concept stage."
        )
        self.assertIn(bio["sector"], ("HealthTech / BioTech", "Hardware / Manufacturing"))

        saas = extract_profile_from_vision(
            "B2B SaaS workflow software for MSMEs with paying customers and early revenue."
        )
        self.assertEqual(saas["stage"], "Early Revenue")

        schemes = list_schemes(self.db_path)
        grant_only = match_schemes(
            schemes=schemes,
            vision="Prototype AI startup in Karnataka seeking grant",
            support_filter="Grants Only",
        )
        self.assertGreater(len(grant_only["results"]), 0)
        self.assertTrue(all("grant" in item["support_type"].lower() for item in grant_only["results"]))

    def test_non_karnataka_state_marks_karnataka_schemes_not_eligible(self) -> None:
        schemes = list_schemes(self.db_path)
        res = match_schemes(
            schemes=schemes,
            vision="Prototype AI startup in Maharashtra seeking seed grant",
            sector="AI / DeepTech",
            stage="Prototype",
            state="Maharashtra",
            dpiit_status="Yes",
        )
        by_id = {item["id"]: item for item in res["results"]}
        self.assertEqual(by_id["karnataka-elevate"]["verdict"], "Not Eligible")

    def test_followup_questions_generated_and_resolved(self) -> None:
        schemes = list_schemes(self.db_path)
        res = match_schemes(
            schemes=schemes,
            vision="Prototype AI startup seeking seed grant",
            sector="AI / DeepTech",
            stage="Prototype",
            state="All India",
            dpiit_status="Not Sure",
        )
        by_id = {item["id"]: item for item in res["results"]}
        self.assertEqual(by_id["sisfs"]["verdict"], "More Info Needed")
        self.assertTrue(any(q["id"] == "dpiit_status" for q in by_id["sisfs"]["followup_questions"]))
        self.assertEqual(by_id["karnataka-elevate"]["verdict"], "More Info Needed")
        self.assertTrue(any(q["id"] == "state" for q in by_id["karnataka-elevate"]["followup_questions"]))

        # Answering DPIIT=Yes and State=Other State resolves both cleanly
        resolved = match_schemes(
            schemes=schemes,
            vision="Prototype AI startup seeking seed grant",
            sector="AI / DeepTech",
            stage="Prototype",
            state="Other State",
            dpiit_status="Yes",
        )
        by_id_res = {item["id"]: item for item in resolved["results"]}
        self.assertEqual(by_id_res["sisfs"]["verdict"], "Potential Match")
        self.assertEqual(by_id_res["sisfs"]["followup_questions"], [])
        self.assertEqual(by_id_res["karnataka-elevate"]["verdict"], "Not Eligible")
        self.assertEqual(by_id_res["karnataka-elevate"]["followup_questions"], [])

    def test_multi_state_vision_detection(self) -> None:
        self.assertEqual(
            extract_profile_from_vision("SaaS startup based in Pune, Maharashtra")["state"],
            "Maharashtra",
        )
        self.assertEqual(
            extract_profile_from_vision("Hardware prototype in Chennai, Tamil Nadu")["state"],
            "Tamil Nadu",
        )
        self.assertEqual(
            extract_profile_from_vision("AI startup in Hyderabad, Telangana")["state"],
            "Telangana",
        )


if __name__ == "__main__":
    unittest.main()

