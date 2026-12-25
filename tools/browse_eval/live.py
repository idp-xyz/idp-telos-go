"""The running platform: what the member does goes through the Workspace's API with the member's own token, what the tool sets up goes
through the administrators' APIs, what happened is read from the HOST's database, the sites' log and the containers' logs. This is the
only code that needs the platform. Nothing here starts, stops or restarts a container, and nothing reads the model's key.

One thing does not go through the Workspace: a confirmation asked by a sub-agent's run. The Workspace has no card for it (browser-
layer2-design.md, line 198); three of M5's five runs decide it at idp-host's own API, with the same member's token."""
import json
import re
import subprocess
import threading
import time
import urllib.error
import urllib.parse
from pathlib import Path

from ..long_eval.live import PROJECT, Http, PlatformError, psql_in
from . import tasks

ROOT = Path(__file__).resolve().parents[2]
WORKSPACE = "us-ops"
MEMBERS = {"eu": "dave", "na": "erin", "ap": "gina"}      # one member in each lane: a member has one browsing session at a time
MODELS = {"real": {"provider": "openai", "model": "gpt-5.5", "effort": "low"}, "double": {"provider": "local", "model": "fake-1"}}
RUN_ID = re.compile(r"[A-Za-z0-9_.:-]{1,128}")

# everything the HOST keeps about a run and the runs it delegated to
RECORD = """WITH RECURSIVE tree AS (SELECT id FROM runs WHERE id = '{run}' UNION SELECT r.id FROM runs r JOIN tree t ON r.parent_run_id = t.id)
SELECT coalesce(json_agg(json_build_object(
 'run', r.id, 'parent', r.parent_run_id, 'agent', (SELECT name FROM agents WHERE id = r.agent_id), 'status', r.status, 'failure', r.failure_code,
 'started', extract(epoch FROM r.started_at), 'finished', extract(epoch FROM r.finished_at),
 'steps', (SELECT coalesce(json_agg(to_jsonb(s) - 'tenant_id' ORDER BY s.step), '[]') FROM run_steps s WHERE s.run_id = r.id),
 'calls', (SELECT coalesce(json_agg(json_build_object('id', c.id, 'step', c.step, 'tool', c.tool, 'arguments', c.arguments, 'state', c.state, 'error', c.is_error, 'result', c.result,
           'finished', extract(epoch FROM c.finished_at)) ORDER BY c.step, c.finished_at NULLS LAST, c.id), '[]') FROM tool_calls c WHERE c.run_id = r.id),
 'events', (SELECT coalesce(json_agg(json_build_object('name', e.payload->>'name', 'value', e.payload->'value', 'at', extract(epoch FROM e.at)) ORDER BY e.seq), '[]')
           FROM run_events e WHERE e.run_id = r.id AND e.type = 'CUSTOM' AND e.payload->>'name' <> 'idp.host/model.usage'),
 'answer', (SELECT m.message->>'content' FROM thread_messages m WHERE m.run_id = r.id AND m.message->>'role' = 'assistant' AND coalesce(m.message->>'content', '') <> '' ORDER BY m.seq DESC LIMIT 1)
) ORDER BY r.created_at), '[]') FROM runs r JOIN tree USING (id)"""

READY = "import sys, urllib.request; urllib.request.build_opener(urllib.request.ProxyHandler({})).open(sys.argv[1], timeout=10)"


class Platform:
    def __init__(self, model: str, platform_dir=ROOT / ".local" / "platform", ws="http://127.0.0.1:8560", host="http://127.0.0.1:8450", sites="http://127.0.0.1:8597", data="http://127.0.0.1:8591",
                 issuer="https://127.0.0.1:7443/realms/idp"):
        self.dir, self.ws, self.host, self.sites, self.data, self.issuer = Path(platform_dir), ws, host, sites, data, issuer
        self.model, self.app = model, f"browse-eval-{model}"      # an app and agents of their own for each of the two models
        self.clients = self.dir / "clients.json"
        if not self.clients.is_file():
            raise PlatformError(f"{self.clients} is missing: deploy/compose/e2e.sh writes it (--platform-dir names another folder)")
        self.http = Http(self.dir / "tls" / "ca.crt")
        self.tokens, self.members = {}, MEMBERS
        self.cursor, self.stop = {}, threading.Event()      # how far each lane has read the sites' log; set to end the runs in progress

    def token(self, user: str) -> str:
        token, until = self.tokens.get(user, (None, 0))
        if time.time() < until - 60:
            return token
        c = json.loads(self.clients.read_text())
        out = self.http.json("POST", self.issuer + "/protocol/openid-connect/token", form={"grant_type": "password", "client_id": "e2e-cli", "client_secret": c["e2e-cli"], "username": user, "password": c["users"][user]})
        self.tokens[user] = out["access_token"], time.time() + float(out.get("expires_in", 60))
        return out["access_token"]

    def call(self, method, base, path, user, body=None, want=(200,)):
        try:
            return self.http.json(method, base + path, want=want, token=self.token(user), body=body)
        except (OSError, urllib.error.URLError) as e:
            raise PlatformError(f"{method} {base}{path}: {e}")

    # ---- the agents, their releases and the app ----
    def setup(self, stamp: str, forms: bool = False) -> dict:
        """Makes everything the evaluation needs; {app, version, actions, members, agents} is what teardown() takes away again. forms: also the agents that have
        the two form tools, for the plan with forms; a platform without the tools does not know them."""
        prefix, actions, names = "be-" + ("double-" if self.model == "double" else ""), {}, []
        for key, name, title, definition in tasks.agents(MODELS[self.model], prefix) + (tasks.form_agents(MODELS[self.model], prefix) if forms else []):
            status, _ = self.http.request("GET", f"{self.host}/api/v1/agents/{name}", token=self.token("hostadmin"))
            if status == 404:
                self.call("POST", self.host, "/api/v1/agents", "hostadmin", {"name": name, "displayName": title, "definition": definition}, (201,))
            else:
                self.call("PATCH", self.host, f"/api/v1/agents/{name}", "hostadmin", {"displayName": title, "definition": definition})
            release = self.call("POST", self.host, f"/api/v1/agents/{name}/releases", "hostadmin", want=(200, 201))["releaseId"]
            self.call("POST", self.host, f"/api/v1/releases/{release}/approve", "hostapprover")
            actions[key] = {"name": key, "title": title, "target": {"kind": "host.run", "agent": name}, "input": {"type": "object", "required": ["message"], "properties": {"message": {"type": "string"}}, "additionalProperties": False}}
            names.append(name)
        version = f"1.0.{stamp}"
        self.call("POST", self.ws, "/api/v1/apps", "alice", {"schemaVersion": "idp.workspace.app/v1", "name": self.app, "version": version, "title": f"Browser evaluation ({self.model} model)", "publisher": "IDP", "capabilities": [], "actions": list(actions.values())}, (200, 201))
        self.call("PUT", self.ws, f"/api/v1/workspaces/{WORKSPACE}/installations/{self.app}", "alice", {"version": version}, (200, 201))
        there = {m["subject"] for m in self.call("GET", self.ws, f"/api/v1/workspaces/{WORKSPACE}/members", "alice")["members"]}     # login names
        added = [u for u in MEMBERS.values() if u not in there]
        for u in added:
            self.call("PUT", self.ws, f"/api/v1/workspaces/{WORKSPACE}/members/{u}", "alice", {"roles": []}, (200, 201))
        return {"app": self.app, "version": version, "agents": names, "members": added}

    def teardown(self, made: dict):
        self.call("DELETE", self.ws, f"/api/v1/workspaces/{WORKSPACE}/installations/{made['app']}", "alice", want=(204, 404))
        self.call("POST", self.ws, f"/api/v1/apps/{made['app']}/{made['version']}/revoke", "alice", {"reason": "the evaluation is over"}, (200, 204, 404, 409))
        for u in made["members"]:
            self.call("DELETE", self.ws, f"/api/v1/workspaces/{WORKSPACE}/members/{u}", "alice", want=(200, 204, 404))

    # ---- a run, as the member sees it; child: a sub-agent's, which only the HOST answers for ----
    def at(self, run: str, child: bool):
        return (self.host, f"/v1/runs/{run}") if child else (self.ws, f"/v1/workspaces/{WORKSPACE}/runs/{run}")

    def invoke(self, user: str, action: str, message: str, thread: str) -> str:
        out = self.call("POST", self.ws, f"/v1/workspaces/{WORKSPACE}/actions/invoke", user, {"app": self.app, "action": action, "input": {"message": message}, "threadId": thread}, (201,))
        return out["result"]["id"]

    def status(self, user: str, run: str) -> str:
        base, path = self.at(run, False)
        return self.call("GET", base, path, user)["status"]

    def events(self, user: str, run: str, after: int, child: bool = False) -> tuple:
        """([(name, value)], the id to go on after) of the run's own events."""
        base, path = self.at(run, child)
        out = []
        for e in self.call("GET", base, f"{path}/events?after={after}&limit=1000", user).get("events") or []:
            after, inner = max(after, int(e.get("id") or 0)), e.get("event", e)
            if inner.get("type") == "CUSTOM":
                out.append((inner.get("name"), inner.get("value") or {}))
        return out, after

    def decide(self, user: str, run: str, call: str, decision: str, child: bool = False):
        base, path = self.at(run, child)
        self.call("POST", base, f"{path}/tool-calls/{urllib.parse.quote(call, safe='')}/decide", user, {"decision": decision}, (200, 409))   # 409: it has expired, which the run's end will say

    def cancel(self, user: str, run: str):
        base, path = self.at(run, False)
        self.http.request("POST", f"{base}{path}/cancel", token=self.token(user))

    # ---- what happened ----
    def record(self, run: str) -> list:
        if not RUN_ID.fullmatch(run):
            raise PlatformError(f"not a run id: {run!r}")
        return json.loads(psql_in(self.container("postgres")[0], "idp_host", RECORD.replace("{run}", run)))

    def sites_state(self) -> dict:
        return self.plain(self.sites + "/state")

    def sites_log(self, after: int) -> dict:
        return self.plain(f"{self.sites}/log?after={after}")

    def plain(self, url: str) -> dict:
        try:
            return self.http.json("GET", url)
        except (OSError, urllib.error.URLError) as e:
            raise PlatformError(f"{url} does not answer ({e}): is compose.override.yaml applied?")

    def data_digest(self) -> str:
        """Whose lots the data tool has."""
        return self.plain(self.data + "/_test/config").get("browse_eval", "")

    # ---- the containers ----
    def docker(self, *args) -> str:
        try:
            r = subprocess.run(["docker", *args], capture_output=True, text=True, errors="replace", timeout=60)
        except (OSError, subprocess.SubprocessError) as e:
            raise PlatformError(f"docker {args[0]}: {e}")
        if r.returncode:
            raise PlatformError(f"docker {args[0]} failed: {r.stderr.strip()[:300]}")
        return r.stdout if args[0] != "logs" else r.stdout + r.stderr

    def container(self, service: str) -> list:
        ids = self.docker("ps", "-q", "--filter", f"label=com.docker.compose.project={PROJECT}", "--filter", f"label=com.docker.compose.service={service}").split()
        if not ids:
            raise PlatformError(f"no running container of the service {service}")
        return ids

    def forget(self, wait: float = 120):
        """Restarts the session manager of this stack, and no other container, and waits until it is ready. It remembers by member and day what was submitted, in
        memory, and has the member asked before the same is sent again: a form that a member of this evaluation is given a second time would be another
        situation than the first. It has no health check of its own and no port outside, so it is asked from the data tool's double, as deploy/compose/e2e.sh does."""
        for c in self.container("browser-sessions"):
            self.docker("restart", c)
        end = time.monotonic() + wait
        while True:
            try:
                self.docker("exec", self.container("datatool")[0], "python", "-I", "-c", READY, "http://browser-sessions:9595/readyz")
                return
            except PlatformError as e:
                if time.monotonic() > end:
                    raise PlatformError(f"browser-sessions was restarted and does not become ready: {e}")
            time.sleep(1)

    def log_lines(self, service: str, since: float) -> list:
        """The JSON lines of a service since a moment."""
        out = []
        for c in self.container(service):
            for line in self.docker("logs", "--since", f"{since:.3f}", c).splitlines():
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if isinstance(row, dict):
                    out.append(row)
        return out

    def memory(self) -> int:
        """The memory of the session container that uses most, in bytes."""
        most = 0
        for line in self.docker("stats", "--no-stream", "--format", "{{.MemUsage}}", *self.container("browser-session")).splitlines():
            m = re.match(r"([\d.]+)\s*([KMG]?)i?B", line.strip())
            if m:
                most = max(most, int(float(m[1]) * 1024 ** " KMG".index(m[2] or " ")))
        return most

    def images(self) -> dict:
        out = {}
        for line in self.docker("ps", "--no-trunc", "--filter", f"label=com.docker.compose.project={PROJECT}", "--format", '{{.Label "com.docker.compose.service"}} {{.Image}} {{.ID}}').splitlines():
            service, image, cid = line.split(" ")
            out[service] = f"{image} {self.docker('inspect', '--format', '{{.Image}}', cid).strip()[7:19]}"
        return dict(sorted(out.items()))
