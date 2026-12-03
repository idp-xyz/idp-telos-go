"""tools/erase_subject.py against a fake of the four erasure APIs (docs/adr/h6-erasure-design.md section 3): four eyes, idempotency keys, resume, no subject in the state, failures reported."""
import importlib.util
import io
import json
import os
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("erase_subject", ROOT / "tools/erase_subject.py")
es = importlib.util.module_from_spec(spec)
sys.modules["erase_subject"] = es
spec.loader.exec_module(es)

SUBJECT = "6b1f0c52-subject-under-test"


class Fake:
    def __init__(self):
        self.erasures = {}     # (component, tenant, subject) -> record
        self.posts = []        # (component, key, who)
        self.down = set()      # components that refuse connections' worth: answer 503
        self.fail = set()      # components whose erasure ends failed
        self.polls = 0
        self.history = []
        self.subjects = {}
        self.zero = set()   # components whose erasure touched no row
        self.active_key = set()   # components that refuse a request or an approval with 409 SUBJECT_HAS_ACTIVE_KEY


def handler(fake):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _reply(self, code, body=None):
            raw = json.dumps(body).encode() if body is not None else b""
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _who(self):
            tok = (self.headers.get("Authorization") or "").removeprefix("Bearer ")
            parts = tok.split(":")          # tok:<component>:<tenant>:<who>
            return parts[1:] if parts[0] == "tok" and len(parts) == 4 else None

        def do_POST(self):
            comp = self.path.split("/")[1]
            who = self._who()
            if comp in fake.down:
                return self._reply(503, {"error": {"code": "UNAVAILABLE", "message": "down"}})
            if not who or who[0] != comp:
                return self._reply(403, {"error": {"code": "FORBIDDEN", "message": "not an eraser of this component"}})
            tenant = who[1]
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(n)) if n else {}
            if comp in fake.active_key:
                return self._reply(409, {"error": {"code": "SUBJECT_HAS_ACTIVE_KEY", "message": "an API key of the subject is still in a Release"}})
            if self.path.endswith("/approve"):
                eid = self.path.split("/")[-2]
                rec = next((r for r in fake.erasures.values() if r["erasureId"] == eid and r["tenant"] == tenant), None)
                if rec is None:
                    return self._reply(404, {"error": {"code": "NOT_FOUND", "message": "no such erasure"}})
                if rec["requestedBy"] == who[2]:
                    return self._reply(409, {"error": {"code": "CONFLICT", "message": "the requester cannot approve"}})
                rec["status"] = "pending"
                return self._reply(200, rec)
            key = self.headers.get("Idempotency-Key")
            if not key:
                return self._reply(422, {"error": {"code": "INVALID", "message": "Idempotency-Key is required"}})
            fake.posts.append((comp, key, who[2]))
            fake.subjects[comp] = body['subject']
            k = (comp, tenant, body["subject"])
            if k in fake.erasures and fake.erasures[k]["status"] != "failed":   # a failed erasure is final: a new request takes over
                return self._reply(200, fake.erasures[k])
            if k in fake.erasures:
                fake.history.append(fake.erasures[k])
            fake.erasures[k] = {"erasureId": f"{comp}-{tenant}-{len(fake.erasures)}", "tenant": tenant, "status": "awaiting_approval", "requestedBy": who[2], "domains": {}}
            return self._reply(201, fake.erasures[k])

        def do_GET(self):
            comp = self.path.split("/")[1]
            who = self._who()
            if not who or who[0] != comp:
                return self._reply(403, {"error": {"code": "FORBIDDEN", "message": "no"}})
            eid = self.path.split("/")[-1]
            rec = next((r for r in fake.erasures.values() if r["erasureId"] == eid and r["tenant"] == who[1]), None)
            if rec is None:
                return self._reply(404, {"error": {"code": "NOT_FOUND", "message": "no such erasure"}})
            fake.polls += 1
            if rec["status"] == "pending" and fake.polls > 4:
                if comp in fake.fail:
                    rec["status"], rec["domains"] = "failed", {"content": {"status": "failed", "error": "the object store refused the delete"}, "verify": {"status": "pending"}}
                else:
                    rec["status"] = "verified"
                    rows = 0 if comp in fake.zero else 3
                    rec["domains"] = {"content": {"status": "done", "rows": rows}, "verify": {"status": "done", "rows": 5}}
            return self._reply(200, rec)
    return H


class EraseSubjectTest(unittest.TestCase):
    def setUp(self):
        self.fake = Fake()
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), handler(self.fake))
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.srv.server_address[1]}"
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        self.tmp.cleanup()

    def config(self, who, tenants=("t1",), name=None):
        cfg = {"endpoints": {c: f"{self.base}/{c}" for c in es.COMPONENTS},
               "tenants": [{"tenant": t, "tokens": {c: f"tok:{c}:{t}:{who}" for c in es.COMPONENTS}} for t in tenants]}
        p = self.dir / (name or f"cfg-{who}.json")
        fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(cfg, f)
        return str(p)

    def run_tool(self, argv, stdin=None):
        out = io.StringIO()
        old = sys.stdin
        sys.stdin = io.StringIO(stdin or "")
        try:
            code = es.main(argv + ["--interval", "0.01", "--timeout", "10"], out)
        finally:
            sys.stdin = old
        return code, out.getvalue()

    def test_four_eyes_flow_verifies_everything_and_the_state_holds_no_subject(self):
        state = str(self.dir / "state.json")
        code, out = self.run_tool(["--config", self.config("eli"), "--state", state], SUBJECT + "\n")
        self.assertEqual(code, 0, out)
        raw = Path(state).read_text()
        self.assertNotIn(SUBJECT, raw)
        self.assertNotIn(SUBJECT, out)
        st = json.loads(raw)
        self.assertEqual(sorted(st["tenants"]["t1"]), sorted(es.COMPONENTS))
        self.assertTrue(all(c["erasureId"] and c["key"] for c in st["tenants"]["t1"].values()))
        self.assertEqual(oct(os.stat(state).st_mode & 0o777), "0o600")
        self.assertTrue(all(r["status"] == "awaiting_approval" for r in self.fake.erasures.values()), "nothing is approved by the requester")
        code, out = self.run_tool(["--config", self.config("eva"), "--approve", state])
        self.assertEqual(code, 0, out)
        self.assertIn("every erasure is verified", out)
        self.assertEqual({r["status"] for r in self.fake.erasures.values()}, {"verified"})

    def test_the_requester_cannot_approve_his_own_request(self):
        state = str(self.dir / "state.json")
        self.assertEqual(self.run_tool(["--config", self.config("eli"), "--state", state], SUBJECT)[0], 0)
        code, out = self.run_tool(["--config", self.config("eli"), "--approve", state])
        self.assertEqual(code, 2, out)
        self.assertIn("approval REFUSED", out)
        self.assertEqual({r["status"] for r in self.fake.erasures.values()}, {"awaiting_approval"})

    def test_a_run_that_stopped_resumes_with_the_same_keys(self):
        state = str(self.dir / "state.json")
        self.fake.down.add("mcp")
        code, out = self.run_tool(["--config", self.config("eli"), "--state", state], SUBJECT)
        self.assertEqual(code, 2, out)
        self.assertIn("REFUSED", out)
        first = json.loads(Path(state).read_text())
        self.assertTrue(first["tenants"]["t1"]["mcp"]["key"])
        self.assertNotIn("erasureId", first["tenants"]["t1"]["mcp"])
        self.fake.down.clear()
        code, out = self.run_tool(["--config", self.config("eli"), "--state", state], SUBJECT)
        self.assertEqual(code, 0, out)
        second = json.loads(Path(state).read_text())
        for c in es.COMPONENTS:
            self.assertEqual(first["tenants"]["t1"][c]["key"], second["tenants"]["t1"][c]["key"], c)
        self.assertEqual(len(self.fake.erasures), 4, "no erasure was created twice")
        mcp_keys = [k for comp, k, _ in self.fake.posts if comp == "mcp"]
        self.assertEqual(len(set(mcp_keys)), 1, "the retry used the same Idempotency-Key")

    def test_a_crash_between_the_request_and_the_state_write_returns_the_same_erasure(self):
        """the key is on disk before the request: a second run that never saw the answer gets the existing erasure (200), not a second one"""
        state = str(self.dir / "state.json")
        self.assertEqual(self.run_tool(["--config", self.config("eli"), "--state", state], SUBJECT)[0], 0)
        st = json.loads(Path(state).read_text())
        for c in es.COMPONENTS:
            del st["tenants"]["t1"][c]["erasureId"]     # as if the answers were lost
        es.save_state(state, st)
        code, out = self.run_tool(["--config", self.config("eli"), "--state", state], SUBJECT)
        self.assertEqual(code, 0, out)
        self.assertEqual(len(self.fake.erasures), 4)

    def test_a_failed_erasure_is_reported_with_its_domains(self):
        state = str(self.dir / "state.json")
        self.fake.fail.add("cmi")
        self.run_tool(["--config", self.config("eli"), "--state", state], SUBJECT)
        code, out = self.run_tool(["--config", self.config("eva"), "--approve", state])
        self.assertEqual(code, 1, out)
        self.assertIn("FAILED for good", out)
        self.assertIn("cmi domain content: the object store refused the delete", out)
        self.assertNotIn(SUBJECT, out)

    def test_a_failed_erasure_is_final_and_a_new_state_file_takes_over(self):
        state = str(self.dir / "state.json")
        self.fake.fail.add("cmi")
        self.run_tool(["--config", self.config("eli"), "--state", state], SUBJECT)
        code, out = self.run_tool(["--config", self.config("eva"), "--approve", state])
        self.assertEqual(code, 1, out)
        self.assertIn("FAILED for good", out)
        self.assertIn("NEW state file", out)
        # the same state file again: the failed one is not requested again, and says so
        code, out = self.run_tool(["--config", self.config("eli"), "--state", state], SUBJECT)
        self.assertIn("FAILED for good", out)
        self.assertEqual(len([r for r in self.fake.erasures.values() if r["erasureId"].startswith("cmi")]), 1)
        # the cause is fixed: a NEW state file creates new erasures (the failed record stays as the record) and they verify
        self.fake.fail.clear()
        new_state = str(self.dir / "state2.json")
        code, out = self.run_tool(["--config", self.config("eli"), "--state", new_state], SUBJECT)
        self.assertEqual(code, 0, out)
        self.assertEqual(len(self.fake.history), 1, "the failed erasure was replaced, not reused")
        code, out = self.run_tool(["--config", self.config("eva"), "--approve", new_state])
        self.assertEqual(code, 0, out)
        self.assertIn("every erasure is verified", out)

    def test_an_active_api_key_is_reported_plainly_on_request_and_on_approval(self):
        state = str(self.dir / "state.json")
        self.fake.active_key.add("mcp")
        code, out = self.run_tool(["--config", self.config("eli"), "--state", state], SUBJECT)
        self.assertEqual(code, 2, out)
        self.assertIn("SUBJECT_HAS_ACTIVE_KEY", out)
        self.assertIn("Publish and deploy a Release without the person's keys", out)
        self.assertNotIn(SUBJECT, out)
        self.fake.active_key.clear()
        self.run_tool(["--config", self.config("eli"), "--state", state], SUBJECT)
        self.fake.active_key.add("mcp")
        code, out = self.run_tool(["--config", self.config("eva"), "--approve", state])
        self.assertEqual(code, 2, out)
        self.assertIn("Publish and deploy a Release without the person's keys", out)

    def test_reserved_subjects_are_refused_before_any_request(self):
        refused = ["", "  ", "(none)", "[erased]", "erased-1", "Erased-1", "DELETED-x", "a\x00b", "a\nb", "a\u0085b", "a\x7fb", "\u00e9" * 513]
        for bad in refused:
            code, _ = self.run_tool(["--config", self.config("eli"), "--state", str(self.dir / "s.json")], bad + "\n")
            self.assertEqual(code, 2, repr(bad)[:40])
        self.assertEqual(self.fake.posts, [], "nothing was sent")
        for good in ["\u00e9" * 512, "erased", "alice-erased-1", "ops", "6b1f0c52-0000-4000-8000-000000000001"]:
            self.assertEqual(es.check_subject(good), good.strip(), repr(good)[:30])
        with self.assertRaises(es.Usage):
            es.check_subject(b"\xff\xfe")

    def test_a_component_that_knows_the_person_by_another_name_gets_its_own_subject(self):
        state = str(self.dir / "state.json")
        code, out = self.run_tool(["--config", self.config("eli"), "--state", state], f"default={SUBJECT}\nworkspace=frank\n")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.fake.subjects["workspace"], "frank")
        self.assertEqual({self.fake.subjects[c] for c in ("host", "cmi", "mcp")}, {SUBJECT})
        raw = Path(state).read_text()
        self.assertNotIn(SUBJECT, raw)
        self.assertNotIn("frank", raw)
        code, _ = self.run_tool(["--config", self.config("eli"), "--state", str(self.dir / "s2.json")], "workspace=erased-1\ndefault=x\n")
        self.assertEqual(code, 2, "a reserved value in any line is refused")

    def test_a_verified_erasure_that_touched_no_row_is_a_warning_and_exit_2(self):
        state = str(self.dir / "state.json")
        self.fake.zero.add("workspace")
        self.run_tool(["--config", self.config("eli"), "--state", state], f"default={SUBJECT}\nmcp=another\n")
        code, out = self.run_tool(["--config", self.config("eva"), "--approve", state])
        self.assertEqual(code, 2, out)
        self.assertIn("WARNING", out)
        self.assertIn("workspace: verified, but its domains together touched 0 rows", out)
        self.assertIn("the default line", out)
        self.assertNotIn("cmi: verified, but", out)
        self.assertNotIn(SUBJECT, out)
        self.assertNotIn("another", Path(state).read_text())

    def test_every_tenant_is_done_in_turn(self):
        state = str(self.dir / "state.json")
        code, out = self.run_tool(["--config", self.config("eli", tenants=("t1", "t2")), "--state", state], SUBJECT)
        self.assertEqual(code, 0, out)
        self.assertEqual(len(self.fake.erasures), 8)
        code, out = self.run_tool(["--config", self.config("eva", tenants=("t1", "t2")), "--approve", state])
        self.assertEqual(code, 0, out)

    def test_another_tenants_eraser_cannot_see_the_erasure(self):
        state = str(self.dir / "state.json")
        self.run_tool(["--config", self.config("eli"), "--state", state], SUBJECT)
        st = json.loads(Path(state).read_text())
        eid = st["tenants"]["t1"]["cmi"]["erasureId"]
        code, body = es.Client().call("GET", f"{self.base}/cmi/api/v1/erasures/{eid}", "tok:cmi:other-tenant:eli")
        self.assertEqual(code, 404)

    def test_a_configuration_others_can_read_is_refused(self):
        cfg = self.config("eli")
        os.chmod(cfg, 0o644)
        code, out = self.run_tool(["--config", cfg, "--state", str(self.dir / "s.json")], SUBJECT)
        self.assertEqual(code, 2)
        self.assertEqual(self.fake.posts, [])

    def test_the_subject_is_read_from_a_private_file_and_never_from_the_arguments(self):
        sub = self.dir / "subject.txt"
        sub.write_text(SUBJECT + "\n")
        os.chmod(sub, 0o644)
        code, _ = self.run_tool(["--config", self.config("eli"), "--state", str(self.dir / "s.json"), "--subject-file", str(sub)])
        self.assertEqual(code, 2, "a subject file others can read is refused")
        os.chmod(sub, 0o600)
        code, _ = self.run_tool(["--config", self.config("eli"), "--state", str(self.dir / "s.json"), "--subject-file", str(sub)])
        self.assertEqual(code, 0)
        with self.assertRaises(SystemExit):
            es.main(["--config", self.config("eli"), "--subject", SUBJECT])   # there is no such option
        self.assertEqual(self.run_tool(["--config", self.config("eli"), "--state", str(self.dir / "s2.json")], "")[0], 2, "no subject, no request")


if __name__ == "__main__":
    unittest.main()
