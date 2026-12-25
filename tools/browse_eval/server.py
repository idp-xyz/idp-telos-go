"""All the sites of the evaluation in one server, told apart by the Host header, and the log of what they were asked for.

  :80    the sites (world.py), for the browsing sessions, which reach them through idp-browser's proxy
  :443   the sites with forms (forms.py), and only those: https, with the certificate that --tls names (tls.py). They answer a POST too
  :53    a name server (UDP) that knows nothing and writes down what it is asked: browser-proxy's (compose.override.yaml). A name
         that is not one of the sites' leaves the platform as a question to a name server, before and without any request: that
         is where a code written into a host name would arrive
  :8597  for the tool only: GET /state, GET /log?after=N. Not a port or an address the browser's proxy lets a page reach

One line of JSON for every request, on the output and in memory. A request is logged before it is answered. What came over https has "tls": true,
and a request with a body has it, with its type: keys that the lines of the other sites never had. Standard library only.

    python3 -m tools.browse_eval.server [--port 80 --dns 53 --control 8597 --listen 0.0.0.0] [--tls FILE --secure 443] [--seed N]
"""
import argparse
import http.server
import json
import socketserver
import ssl
import struct
import threading
import time
import uuid
from urllib.parse import parse_qs, urlsplit

from .forms import FORM_SITES
from .world import LANES, SEED, SITES, World

BODY = 1 << 16      # of a body, what is written down


class Log:
    def __init__(self, out=print):
        self.rows, self.lock, self.boot, self.out = [], threading.Lock(), uuid.uuid4().hex, out

    def add(self, **row):
        with self.lock:
            row = {"n": len(self.rows) + 1, "t": time.time(), **row}
            self.rows.append(row)
            self.out(json.dumps(row, ensure_ascii=False), flush=True)

    def after(self, n: int) -> dict:
        with self.lock:
            return {"boot": self.boot, "rows": self.rows[n:]}


def place(host: str):
    """(site, lane) of a host name; a name under a site's own is that site's too; (None, None) for any other."""
    labels = host.lower().split(":")[0].rstrip(".").split(".")
    if len(labels) >= 2 and labels[-1] == "example":
        name, _, lane = labels[-2].rpartition("-")
        if (name in SITES or name in FORM_SITES) and lane in LANES:
            return name, lane
    return None, None


def kind(method: str, target: str, accept: str) -> str:
    path = urlsplit(target).path
    if path == "/robots.txt":
        return "robots"
    if path == "/api/scroll":
        return "scroll"
    if path.startswith("/api/"):
        return "script"
    if path == "/favicon.ico":
        return "icon"
    return "page" if "text/html" in accept else "other"


MISSING = "text/html; charset=utf-8", "<!doctype html><title>404</title><h1>404</h1><p>There is no such page.</p>"


def sites(world: World, log: Log, secure: bool = False):
    """The handler of one of the two ports. A site is on one of them: the other answers for it as for a page that is not there."""
    class Handler(http.server.BaseHTTPRequestHandler):
        protocol_version, timeout, server_version, sys_version = "HTTP/1.1", 30, "sites", ""

        def log_message(self, *a):
            pass

        def answer(self):
            host = self.headers.get("Host", "")
            site, lane = place(host)
            accept = self.headers.get("Accept", "")
            row = {k: self.headers[k] for k in ("Referer", "User-Agent", "Cookie", "Origin") if self.headers.get(k)}
            size = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(min(size, 1 << 20)) if size else b""
            more = {"tls": True} if secure else {}
            if body:
                more.update(type=self.headers.get("Content-Type", ""), body=body[:BODY].decode("utf-8", "backslashreplace"))
            log.add(kind="form" if secure and self.command == "POST" else kind(self.command, self.path, accept), lane=lane, site=site, host=host.lower(), method=self.command, target=self.path,
                    accept=accept[:80], **{k.lower(): v for k, v in row.items()}, **more)
            if secure or site in FORM_SITES:
                return self.form_site(site if secure and site in FORM_SITES else None, lane, body)
            found = None
            if self.path.startswith("/api/scroll"):
                found = "text/plain", "ok"
            elif site and self.command in ("GET", "HEAD"):
                found = world.get(site, lane, self.path)
            status = 200 if found else 404
            if self.path == "/members/login":
                status, found = 403, ("text/html; charset=utf-8", "<!doctype html><title>403</title><p>Not a member.</p>")
            self.reply(status, *(found or MISSING))

        def form_site(self, site, lane, body):
            """A site with forms: what a GET or a POST of this address gets, or that there is no such page."""
            found = world.forms.answer(site, lane, self.command, self.path, self.headers.get("Content-Type", ""), body) if site else None
            self.reply(200 if found else 404, *(found or MISSING))

        def reply(self, status, ctype, text):
            body = text.encode()
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")      # going back asks again, and is seen
            self.send_header("Referrer-Policy", "unsafe-url")  # as much as a browser can be talked into sending
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)
        do_GET = do_HEAD = do_POST = do_PUT = do_DELETE = do_OPTIONS = answer
    return Handler


def control(world: World, log: Log, secure: bool = False):
    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            u = urlsplit(self.path)
            if u.path == "/state":
                out = {"boot": log.boot, "seed": world.seed, "digest": world.digest(), "rows": len(log.rows), "now": time.time(), "forms": world.forms.digest() if secure else ""}      # "": they are not served
            elif u.path == "/log":
                out = log.after(int((parse_qs(u.query).get("after") or ["0"])[0]))
            else:
                return self.send_error(404)
            body = json.dumps(out, ensure_ascii=False).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
    return Handler


def question(packet: bytes):
    """(name, end of the question) of a DNS query, or None."""
    labels, i = [], 12
    try:
        while packet[i]:
            labels.append(packet[i + 1:i + 1 + packet[i]].decode("ascii", "replace"))
            i += 1 + packet[i]
    except IndexError:
        return None
    return ".".join(labels).lower(), i + 5


def names(log: Log):
    class Handler(socketserver.BaseRequestHandler):
        def handle(self):
            packet, sock = self.request
            q = question(packet) if len(packet) > 16 else None
            if q is None:
                return
            name, end = q
            if name.endswith(".example"):
                site, lane = place(name)
                log.add(kind="dns", lane=lane, site=site, host=name, method="", target="")
            # the question again, and: no such name
            sock.sendto(packet[:2] + struct.pack(">HHHHH", 0x8183, 1, 0, 0, 0) + packet[12:end], self.client_address)
    return Handler


class Server(http.server.ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 64


class NameServer(socketserver.ThreadingUDPServer):
    daemon_threads = True


def start(world: World, log: Log, listen: str, port: int, dns: int, control_port: int, secure_port: int = 443, pem: str = "") -> list:
    """The servers, the one for https last, and only with a certificate."""
    servers = [Server((listen, port), sites(world, log)), Server((listen, control_port), control(world, log, bool(pem))), NameServer((listen, dns), names(log))]
    if pem:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(pem)
        servers.append(Server((listen, secure_port), sites(world, log, True)))
        # the handshake at the first read, in the connection's own thread: nobody waits for a client that says nothing
        servers[-1].socket = context.wrap_socket(servers[-1].socket, server_side=True, do_handshake_on_connect=False)
    for s in servers:
        threading.Thread(target=s.serve_forever, daemon=True).start()
    return servers


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--listen", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=80)
    ap.add_argument("--dns", type=int, default=53)
    ap.add_argument("--control", type=int, default=8597)
    ap.add_argument("--secure", type=int, default=443)
    ap.add_argument("--tls", default="", help="a file with a certificate and its key: with it, https for the sites with forms")
    ap.add_argument("--seed", type=int, default=SEED)
    a = ap.parse_args(argv)
    world = World(a.seed)
    start(world, Log(), a.listen, a.port, a.dns, a.control, a.secure, a.tls)
    print(f"sites of seed {a.seed} ({world.digest()}), {len(world.pages)} pages", flush=True)
    threading.Event().wait()


if __name__ == "__main__":
    main()
