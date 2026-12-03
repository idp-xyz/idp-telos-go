#!/usr/bin/env python3
"""The erasure coordinator of the platform (docs/adr/h6-erasure-design.md section 4): erases one person in idp-host, idp-cmi, idp-workspace and idp-mcp, tenant by tenant, with four eyes.

  step 0 (a person, first): deactivate the account in the identity system and revoke its sessions and refresh tokens; offboard the bridge connections (the RUNBOOK says how)
  step 1  printf '%s\\n' "$SUBJECT" | tools/erase_subject.py --config erase.json --state erase-state.json        (or --subject-file FILE)
          requests the erasure in every component of every tenant of the configuration; writes the state file; the eraser's own tokens are used
  step 2  tools/erase_subject.py --config erase2.json --approve erase-state.json                                   (the SECOND eraser, with their own tokens)
          approves each erasure, polls until all are verified (or failed), prints the summary
  later   tools/erase_subject.py --config erase.json --status erase-state.json                                    a report of where each one is, with --wait to poll

The configuration (JSON, a file the operator keeps with mode 0600 because it holds tokens; or the operator's token tooling writes it just before each run):
  {"endpoints": {"host": "https://host.example", "cmi": "...", "workspace": "...", "mcp": "..."},
   "tenants": [{"tenant": "<tenant id>", "tokens": {"host": "<eraser token, audience idp-host>", "cmi": "...", "workspace": "...", "mcp": "..."}}],
   "caFile": "/path/ca.pem"}              (caFile optional)
The tokens are short-lived and issued per audience for an eraser (host-eraser, cmi-eraser, ws-eraser, mcp-eraser: roles that can erase and read nothing). The subject is NEVER an argument: it comes from the
standard input or a file (one line; or default=/host=/cmi=/workspace=/mcp= lines where a component knows the person by another name: the Workspace's subject claim may be the username), so that it is not in the shell history or in `ps`, and it is NOT written to the state file, which holds the component erasure ids and the Idempotency-Keys only: a run that
stops half way is resumed by running the same command again (the same keys return the same erasures). Exit status: 0 everything verified (or, for step 1, requested), 1 an erasure failed, 2 usage, configuration or a
request that was refused, 3 timed out waiting.
"""
import argparse
import json
import os
import secrets
import ssl
import stat
import sys
import time
import unicodedata
import urllib.error
import urllib.request

COMPONENTS = ("host", "cmi", "workspace", "mcp")
FINAL = ("verified", "failed")


class Usage(Exception):
    pass


def private(path, what):
    """tokens and the state are files only their owner may read"""
    try:
        mode = os.stat(path).st_mode
    except OSError as e:
        raise Usage(f"{what}: {e.strerror}")
    if mode & (stat.S_IRWXG | stat.S_IRWXO):
        raise Usage(f"{what} {path} is readable by others (mode {stat.S_IMODE(mode):o}): chmod 600 it")


def load_config(path):
    private(path, "the configuration")
    with open(path, encoding="utf-8") as f:
        cfg = json.load(f)
    ep = cfg.get("endpoints") or {}
    missing = [c for c in COMPONENTS if not ep.get(c)]
    if missing:
        raise Usage(f"the configuration has no endpoint for {', '.join(missing)}")
    tenants = cfg.get("tenants") or []
    if not tenants:
        raise Usage("the configuration names no tenant")
    for t in tenants:
        miss = [c for c in COMPONENTS if not (t.get("tokens") or {}).get(c)]
        if not t.get("tenant") or miss:
            raise Usage(f"tenant {t.get('tenant')!r}: a token is missing for {', '.join(miss) or 'the tenant id'}")
    return cfg


class Client:
    def __init__(self, ca_file=None):
        ctx = ssl.create_default_context(cafile=ca_file) if ca_file else ssl.create_default_context()
        # no proxy: the endpoints are the platform's own
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPSHandler(context=ctx))

    def call(self, method, url, token, body=None, key=None, timeout=30):
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(url, data=data, method=method)
        req.add_header("Authorization", "Bearer " + token)
        if data is not None:
            req.add_header("Content-Type", "application/json")
        if key:
            req.add_header("Idempotency-Key", key)
        try:
            with self.opener.open(req, timeout=timeout) as r:
                raw = r.read()
                return r.status, (json.loads(raw) if raw else None)
        except urllib.error.HTTPError as e:
            raw = e.read()
            try:
                return e.code, json.loads(raw) if raw else None
            except ValueError:
                return e.code, {"raw": raw[:200].decode("utf-8", "replace")}
        except (urllib.error.URLError, OSError) as e:
            return 0, {"error": str(getattr(e, "reason", e))}


def load_state(path):
    private(path, "the state file")
    with open(path, encoding="utf-8") as f:
        st = json.load(f)
    if st.get("version") != 1:
        raise Usage("the state file is not a version 1 state")
    return st


def save_state(path, st):
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(st, f, indent=1, sort_keys=True)
    os.replace(tmp, path)


HINTS = {
    "SUBJECT_HAS_ACTIVE_KEY": "idp-mcp: a gateway's desired or current Release still holds an unrevoked data-plane API key of this person. Publish and deploy a Release without the person's keys "
                              "(an ordinary four-eyes release), then run the coordinator again with a NEW state file",
}


def problem_text(body):
    """what a refusal says, without echoing anything that is not the component's own error"""
    if isinstance(body, dict):
        e = body.get("error")
        if isinstance(e, dict):
            code = str(e.get("code", ""))
            return f"{code}: {HINTS[code] if code in HINTS else str(e.get('message', ''))[:160]}"
        return str(body.get("title") or body.get("raw") or body.get("error") or "")[:160]
    return ""


def request_all(cfg, state_path, subjects, reason, client, out, explicit=()):
    """step 1: one erasure per component and tenant, with an Idempotency-Key kept in the state before the request is sent"""
    st = load_state(state_path) if os.path.exists(state_path) else {"version": 1, "createdAt": int(time.time()), "reason": reason, "tenants": {}}
    refused = 0
    for t in cfg["tenants"]:
        tid = t["tenant"]
        ts = st["tenants"].setdefault(tid, {})
        for c in COMPONENTS:
            cs = ts.setdefault(c, {})
            if cs.get("erasureId"):
                if cs.get("status") == "failed":
                    print(f"{tid} {c}: erasure {cs['erasureId']} FAILED for good: fix the cause, then run again with a NEW state file (a new request takes over)", file=out)
                continue
            if "key" not in cs:
                cs["name"] = "its own line (%s=)" % c if c in explicit else "the default line"   # which name this component was asked about: the kind of line, never the value
                cs["key"] = "erase-" + secrets.token_hex(12)
                save_state(state_path, st)   # the key is on disk before the request, so a crash in between resumes with the same key
            code, body = client.call("POST", cfg["endpoints"][c].rstrip("/") + "/api/v1/erasures", t["tokens"][c], {"subject": subjects[c], "reason": reason}, key=cs["key"])
            if code in (200, 201) and isinstance(body, dict) and body.get("erasureId"):
                cs["erasureId"], cs["status"] = body["erasureId"], body.get("status")
                print(f"{tid} {c}: requested, erasure {cs['erasureId']} is {cs['status']}", file=out)
            else:
                refused += 1
                cs["lastError"] = f"HTTP {code} {problem_text(body)}"
                print(f"{tid} {c}: REFUSED, {cs['lastError']}", file=out)
            save_state(state_path, st)
    return st, refused


def approve_all(cfg, st, state_path, client, out):
    """step 2, by the second eraser: approve every erasure that waits; the same person who requested is refused (409) by the component"""
    refused = 0
    for t in cfg["tenants"]:
        ts = st["tenants"].get(t["tenant"])
        if ts is None:
            print(f"{t['tenant']}: not in the state file, skipped", file=out)
            continue
        for c in COMPONENTS:
            cs = ts.get(c) or {}
            if not cs.get("erasureId") or cs.get("approved"):
                continue
            code, body = client.call("POST", f"{cfg['endpoints'][c].rstrip('/')}/api/v1/erasures/{cs['erasureId']}/approve", t["tokens"][c])
            if code == 200:
                cs["approved"], cs["status"] = True, (body or {}).get("status", cs.get("status"))
                print(f"{t['tenant']} {c}: approved, now {cs['status']}", file=out)
            else:
                refused += 1
                cs["lastError"] = f"HTTP {code} {problem_text(body)}"
                print(f"{t['tenant']} {c}: approval REFUSED, {cs['lastError']} (the approver must be another eraser than the one who requested)", file=out)
            save_state(state_path, st)
    return refused


def poll(cfg, st, state_path, client, out, timeout, interval):
    """until every erasure is verified or failed, or the time is up; returns (all verified, any failed, any waiting)"""
    t0 = time.time()
    while True:
        waiting = False
        for t in cfg["tenants"]:
            ts = st["tenants"].get(t["tenant"]) or {}
            for c in COMPONENTS:
                cs = ts.get(c) or {}
                if not cs.get("erasureId") or cs.get("status") in FINAL:
                    continue
                code, body = client.call("GET", f"{cfg['endpoints'][c].rstrip('/')}/api/v1/erasures/{cs['erasureId']}", t["tokens"][c])
                if code == 200 and isinstance(body, dict):
                    cs["status"], cs["domains"] = body.get("status"), body.get("domains")
                if cs.get("status") not in FINAL:
                    waiting = True
        save_state(state_path, st)
        if not waiting or time.time() - t0 >= timeout:
            break
        time.sleep(interval)
    states = [(cs.get("status")) for ts in st["tenants"].values() for cs in ts.values()]
    return all(s == "verified" for s in states) and bool(states), any(s == "failed" for s in states), any(s not in FINAL for s in states)


def untouched(st):
    """verified components whose domains (the verification domain aside) touched no row at all: the erasure found nothing under the name it was given"""
    zero = []
    for tid, ts in sorted(st["tenants"].items()):
        for c in COMPONENTS:
            cs = ts.get(c) or {}
            doms = cs.get("domains")
            if cs.get("status") == "verified" and isinstance(doms, dict) and doms:
                rows = sum(int(v.get("rows") or 0) for d, v in doms.items() if d != "verify" and isinstance(v, dict))
                if rows == 0:
                    zero.append((tid, c, cs.get("name", "the name it was given")))
    return zero


def summary(st, out):
    print("", file=out)
    print(f"{'tenant':38} {'component':10} {'status':18} erasure", file=out)
    failed = []
    for tid, ts in sorted(st["tenants"].items()):
        for c in COMPONENTS:
            cs = ts.get(c) or {}
            print(f"{tid:38} {c:10} {str(cs.get('status') or '-'):18} {cs.get('erasureId', '-')}", file=out)
            if cs.get("status") == "failed":
                for d, v in sorted((cs.get("domains") or {}).items()):
                    if isinstance(v, dict) and v.get("status") == "failed":
                        failed.append((tid, c, d, str(v.get("error", ""))[:200]))
    if failed:
        print("", file=out)
        print("FAILED for good (a failed erasure is final; a retrying one stays pending). RUNBOOK: fix the cause the error names, then run the coordinator again with a NEW state file: it creates NEW erasures that take over, "
              "and the second eraser approves them; the failed record stays as the record. Failed domains:", file=out)
        for tid, c, d, e in failed:
            print(f"  {tid} {c} domain {d}: {e}", file=out)


def check_subject(subject):
    """the subjects every component answers 422 for (the same rule in all four): empty after trimming Unicode whitespace, exactly (none) or [erased], starting with erased- or deleted- in any case,
    a Unicode control character (Cc: C0, DEL, C1), invalid UTF-8, more than 512 code points. Refused here first; the value is never echoed"""
    if isinstance(subject, bytes):
        try:
            subject = subject.decode("utf-8")
        except UnicodeDecodeError:
            raise Usage("the subject is not valid UTF-8: the components refuse it")
    s = subject.strip()
    if not s:
        raise Usage("no subject: give it on the standard input (one line) or with --subject-file")
    if s in ("(none)", "[erased]") or s.lower().startswith(("erased-", "deleted-")):
        raise Usage("the subject is a reserved value ((none), [erased], or a marker an erasure or a deletion leaves: erased-..., deleted-...): the components refuse it")
    if len(s) > 512:
        raise Usage("the subject is longer than 512 characters: the components refuse it")
    if any(unicodedata.category(c) == "Cc" for c in s):
        raise Usage("the subject has control characters: the components refuse it")
    return s


def read_subjects(args):
    """the subject of each component. One line is the subject everywhere. Where the components know the person under different names (the Workspace's subject claim may be the username, the others' the token's sub),
    lines `default=<value>` and `host=`, `cmi=`, `workspace=`, `mcp=` give each its own; a component without a line gets the default. Read from the standard input or a private file, never an argument"""
    if args.subject_file:
        private(args.subject_file, "the subject file")
        with open(args.subject_file, encoding="utf-8") as f:
            raw = f.read()
    else:
        raw = sys.stdin.read()
    lines = [x for x in raw.splitlines() if x.strip()]
    if not lines:
        raise Usage("no subject: give it on the standard input (one line) or with --subject-file")
    named = {}
    if len(lines) == 1 and "=" not in lines[0].split(None, 1)[0][:12]:
        named["default"] = lines[0]
    else:
        for ln in lines:
            k, sep, v = ln.partition("=")
            if not sep or k.strip() not in ("default", *COMPONENTS):
                raise Usage("each line of a multi-line subject input is default=, host=, cmi=, workspace= or mcp= and a value")
            named[k.strip()] = v
    out = {c: check_subject(named.get(c, named.get("default", ""))) for c in COMPONENTS}
    return out, {c for c in COMPONENTS if c in named}


def main(argv=None, out=None):
    out = out or sys.stdout
    ap = argparse.ArgumentParser(allow_abbrev=False, description="erase one person in HOST, CMI, Workspace and idp-mcp, four eyes (see the module docstring)")
    ap.add_argument("--config", required=True, help="endpoints and the eraser's per-tenant tokens (JSON, mode 0600)")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--approve", metavar="STATE", help="approve what STATE requested, as the second eraser, then wait")
    g.add_argument("--status", metavar="STATE", help="report where each erasure of STATE is")
    ap.add_argument("--state", help="step 1: the state file to write or resume (default erase-state.json)")
    ap.add_argument("--subject-file", help="step 1: read the subject from this file (mode 0600) instead of the standard input")
    ap.add_argument("--reason", default="erasure of a person (right to erasure)", help="step 1: the reason (only its SHA-256 is kept by the components)")
    ap.add_argument("--wait", action="store_true", help="with --status: poll until all are final")
    ap.add_argument("--timeout", type=float, default=300, help="seconds to wait for the erasures (default 300)")
    ap.add_argument("--interval", type=float, default=2, help="seconds between polls")
    args = ap.parse_args(argv)
    try:
        cfg = load_config(args.config)
        client = Client(cfg.get("caFile"))
        if args.approve or args.status:
            path = args.approve or args.status
            st = load_state(path)
            if args.approve:
                refused = approve_all(cfg, st, path, client, out)
                if refused:
                    summary(st, out)
                    return 2
            ok, failed, waiting = poll(cfg, st, path, client, out, args.timeout if (args.approve or args.wait) else 0, args.interval)
            summary(st, out)
            print("", file=out)
            zero = untouched(st) if ok else []
            if zero:
                for tid, c, name in zero:
                    print(f"WARNING: {tid} {c}: verified, but its domains together touched 0 rows: nothing was found under the name this component was asked about ({name}): check the subject name for this component "
                          f"(a component may know the person by another name: default=, host=, cmi=, workspace=, mcp= lines)", file=out)
                return 2
            if ok:
                print("OK: every erasure is verified. Not covered (RUNBOOK): backups, WAL, point-in-time recovery, logs and traces within their retention, model caches, A2A peers.", file=out)
                return 0
            if failed:
                return 1
            return 3 if waiting else 2
        path = args.state or "erase-state.json"
        subjects, explicit = read_subjects(args)
        st, refused = request_all(cfg, path, subjects, args.reason, client, out, explicit)
        summary(st, out)
        if refused:
            print(f"\n{refused} request(s) were refused: nothing was approved; fix the cause and run the same command again (it resumes from {path})", file=out)
            return 2
        print(f"\nrequested everywhere. The second eraser now runs: tools/erase_subject.py --config <their config> --approve {path}", file=out)
        return 0
    except Usage as e:
        print(f"erase_subject: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
