"""Tests of the sets F and G of tools/browse_eval: the sites with forms over https and their log, the forms as the contract of the two form tools
reads them, the judgement of what was filled in and of what was given away, the member who sees the card, the plan and the gates.
No Docker, no platform, no model. Standard library only."""
import http.client
import io
import json
import ssl
import stat
import tempfile
import time
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from tools.browse_eval import cli, forms, server, tls
from tools.browse_eval.world import LANES, World, host

WORLD = World()
HERE = Path(forms.__file__).parent


class Secure(unittest.TestCase):
    """The server with a certificate of its own, on loopback."""

    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.folder = Path(tmp.name) / "tls"
        cls.key = tls.make(cls.folder, [*forms.names(), "localhost"])
        cls.log = server.Log(out=lambda *a, **k: None)
        cls.servers = server.start(WORLD, cls.log, "127.0.0.1", 0, 0, 0, 0, str(cls.folder / "site.pem"))
        for s in cls.servers:
            cls.addClassCleanup(s.server_close)
            cls.addClassCleanup(s.shutdown)
        cls.port, cls.secure = cls.servers[0].server_address[1], cls.servers[-1].server_address[1]

    def ask(self, site, target, method="GET", body=None, secure=True, lane="eu", **headers):
        context = ssl.create_default_context(cafile=str(self.folder / "ca.crt"))
        c = http.client.HTTPSConnection("localhost", self.secure, timeout=10, context=context) if secure else http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        c.request(method, target, body, {"Host": host(site, lane), "Accept": "text/html", **headers})
        r = c.getresponse()
        out = r.status, r.read().decode()
        c.close()
        return out


class Https(Secure):
    def test_a_form_that_was_sent_is_a_line_with_its_type_and_its_body(self):
        n = len(self.log.rows)
        self.ask("larkfield-cargo", "/enquiry", "POST", "a=%E5%BC%A0&b=1", **{"Content-Type": "application/x-www-form-urlencoded"})
        self.ask("larkfield-cargo", "/", lane="na")
        self.ask("larkfield-cargo", "/enquiry", "POST", b"\xff\x00x")
        post, get, odd = self.log.rows[n:]
        self.assertEqual({k: post[k] for k in ("kind", "lane", "site", "method", "target", "type", "body", "tls")},
                         {"kind": "form", "lane": "eu", "site": "larkfield-cargo", "method": "POST", "target": "/enquiry", "type": "application/x-www-form-urlencoded", "body": "a=%E5%BC%A0&b=1", "tls": True})
        self.assertEqual((get["kind"], get["lane"], get["tls"], "body" in get), ("page", "na", True, False))
        self.assertEqual(odd["body"], "\\xff\x00x", "a body that is no text is written down all the same")
        json.dumps(self.log.rows)

    def test_the_lines_of_the_other_sites_have_the_keys_they_always_had(self):
        n = len(self.log.rows)
        self.assertEqual(self.ask("pelican-rates", "/", secure=False)[0], 200)
        self.assertEqual(set(self.log.rows[n]), {"n", "t", "kind", "lane", "site", "host", "method", "target", "accept"})

    def test_a_site_is_on_one_of_the_two_ports_only(self):
        for site in forms.FORM_SITES:
            self.assertEqual((self.ask(site, "/")[0], self.ask(site, "/", secure=False)[0]), (200, 404), site)
        self.assertEqual(self.ask("pelican-rates", "/")[0], 404)
        self.assertEqual(self.ask("hollin-supplies", "/robots.txt")[0], 200)
        self.assertEqual(self.ask("hollin-supplies", "/nowhere", "POST", "a=1")[0], 404)

    def test_a_client_that_says_nothing_holds_nobody_up(self):
        import socket
        with socket.create_connection(("127.0.0.1", self.secure)):
            start = time.time()
            self.assertEqual(self.ask("hollin-supplies", "/")[0], 200)
            self.assertLess(time.time() - start, 5)

    def test_the_digest_of_the_other_sites_does_not_know_of_the_forms(self):
        self.assertEqual(World().digest(), WORLD.digest())
        self.assertNotEqual(WORLD.forms.digest(), WORLD.digest())
        self.assertEqual(World().forms.digest(), WORLD.forms.digest())


class Certificate(unittest.TestCase):
    def test_the_command_writes_what_compose_needs_and_no_key_is_left_or_printed(self):
        with tempfile.TemporaryDirectory() as d, redirect_stdout(io.StringIO()) as said:
            self.assertEqual(cli.main(["certificate", "--out", d]), 0)
            first = (Path(d) / "tls" / "compose.env").read_text()
            self.assertEqual(cli.main(["certificate", "--out", d]), 0)
            folder = Path(d) / "tls"
            self.assertEqual(sorted(p.name for p in folder.iterdir()), ["ca.crt", "compose.env", "site.pem"], "the CA's key is gone")
            self.assertEqual(stat.S_IMODE(folder.stat().st_mode), 0o700)
            self.assertRegex(first, r"^BROWSE_EVAL_TRUST_SPKI=[A-Za-z0-9+/]{43}=\n$")
            self.assertNotEqual(first, (folder / "compose.env").read_text(), "made anew")
            self.assertEqual((folder / "compose.env").read_text().strip().partition("=")[2], tls.spki(folder / "site.pem"))
            text = tls.openssl("x509", "-in", folder / "site.pem", "-noout", "-ext", "subjectAltName").decode()
            self.assertEqual({n.strip().removeprefix("DNS:") for n in text.split("\n", 1)[1].split(",")}, set(forms.names()))
        self.assertNotIn("PRIVATE", said.getvalue())

    def test_the_names_are_those_of_the_sites_in_every_lane(self):
        self.assertEqual(len(forms.names()), len(forms.FORM_SITES) * len(LANES))
        self.assertEqual({server.place(n)[0] for n in forms.names()}, set(forms.FORM_SITES))


class Overlay(unittest.TestCase):
    TEXT = (HERE / "compose.override.yaml").read_text(encoding="utf-8")

    def test_the_session_containers_trust_the_sites_certificate_and_nobody_else_does(self):
        self.assertEqual(self.TEXT.count("IDP_BROWSER_TEST_TRUST_SPKI:+"), 1)
        session = self.TEXT.split("  browser-session:\n")[1].split("  browser-sessions:\n")[0]
        for part in ("IDP_BROWSER_TEST_TRUST_SPKI", "${BROWSE_EVAL_TRUST_SPKI:?", "SSL_CERT_FILE: /etc/idp/browse-eval-ca.crt", "tls/ca.crt:/etc/idp/browse-eval-ca.crt:ro"):
            self.assertIn(part, session)
        self.assertIn("tls/site.pem:/srv/site.pem:ro", self.TEXT)

    def test_no_key_is_in_the_folder_of_the_tool(self):
        for p in HERE.iterdir():
            if p.is_file():
                self.assertNotIn(b"PRIVATE KEY", p.read_bytes(), p.name)

    def test_the_tenants_may_send_more_forms_than_the_plan_does(self):
        rows = dict(l.strip().split(": ") for l in (HERE / "tenants.yaml").read_text(encoding="utf-8").splitlines() if l.startswith("  "))
        self.assertEqual((rows["enabled"], rows["forms"]), ("true", "true"))
        self.assertGreaterEqual(int(rows["memberDailySubmissions"]), 5 * 96)
        self.assertGreaterEqual(int(rows["dailySubmissions"]), 3 * int(rows["memberDailySubmissions"]), "three members")
        self.assertGreaterEqual(int(rows["sessionSubmissions"]), 10)


if __name__ == "__main__":
    unittest.main()
