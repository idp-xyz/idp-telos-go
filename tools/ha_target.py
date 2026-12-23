"""The HA PostgreSQL's manifests (deploy/kubernetes/ha-postgres) with the addresses of a run, the object store given once, as its URL:

  python3 -I tools/ha_target.py archive --store http://ADDRESS:PORT [--namespace NS] [--only KIND] < pitr.yaml   the ObjectStore and the ScheduledBackup
  python3 -I tools/ha_target.py policies --store http://ADDRESS:PORT --api IP --api-pod IP < platform.yaml

The endpoint the instances archive to and the only store address and port their policy opens come from the same URL (tests/kind/full.sh gives the one of the
Secret backup-target). With the address replaced and the port left as written, the cluster of one run sent its WAL checks, backups and retention deletes at
the store of another cluster on the same machine. The store's rule in platform.yaml also has 443, for a provider's S3 over https; a run's store has one
port, so only that one is left. --api is the Kubernetes API server's address, --api-pod its address on the Pod network. (The Cluster's patch in pitr.yaml
names no address: tools/ha_render.py merges it.) Exit 1, printing nothing, when a manifest is not as expected or an example address would be left in it.
"""

import argparse
import ipaddress
import re
import sys
import urllib.parse

import yaml

API, API_POD, STORE = "203.0.113.10/32", "203.0.113.11/32", "203.0.113.20/32"   # the example addresses in platform.yaml
EXAMPLE = re.compile(r"\b203\.0\.113\.\d+")


def store_address(url: str) -> tuple[str, int]:
    u = urllib.parse.urlsplit(url)
    if u.scheme not in ("http", "https") or not u.port or u.path not in ("", "/"):
        raise ValueError(f"--store must be http://ADDRESS:PORT, not {url!r}")
    return str(ipaddress.IPv4Address(u.hostname or "")), u.port


def archive(docs: list, args) -> list:
    store_address(args.store)
    by = {d.get("kind"): d for d in docs}
    if not {"ObjectStore", "ScheduledBackup"} <= set(by):
        raise ValueError("no ObjectStore or no ScheduledBackup in the manifest")
    out = [by["ObjectStore"], by["ScheduledBackup"]]
    out[0]["spec"]["configuration"]["endpointURL"] = args.store
    for d in out:
        d["metadata"]["namespace"] = args.namespace
    return [d for d in out if args.only in (None, d["kind"])]   # the Cluster is applied between the two


def policies(docs: list, args) -> list:
    address, port = store_address(args.store)
    new = {API: f"{ipaddress.IPv4Address(args.api)}/32", API_POD: f"{ipaddress.IPv4Address(args.api_pod)}/32", STORE: f"{address}/32"}
    stores = 0
    for d in docs:
        if d.get("kind") != "NetworkPolicy":
            continue
        for direction, peers in (("ingress", "from"), ("egress", "to")):
            for rule in d["spec"].get(direction, []):
                blocks = [p["ipBlock"] for p in rule.get(peers, []) if "ipBlock" in p]
                if any(b["cidr"] == STORE for b in blocks):
                    if len(rule[peers]) != 1:
                        raise ValueError("the object store shares its rule with another peer")
                    rule["ports"] = [{"protocol": "TCP", "port": port}]
                    stores += 1
                for b in blocks:
                    b["cidr"] = new.get(b["cidr"], b["cidr"])
    if stores != 1:
        raise ValueError(f"{stores} rules open the object store {STORE}, expected 1")
    return docs


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="command", required=True)
    a = sub.add_parser("archive")
    a.add_argument("--namespace", default="databases")
    a.add_argument("--only", choices=("ObjectStore", "ScheduledBackup"))
    p = sub.add_parser("policies")
    p.add_argument("--api", required=True)
    p.add_argument("--api-pod", required=True)
    for x in (a, p):
        x.add_argument("--store", required=True)
    args = ap.parse_args()
    try:
        docs = [d for d in yaml.safe_load_all(sys.stdin) if d]
        text = yaml.safe_dump_all((archive if args.command == "archive" else policies)(docs, args), sort_keys=False)
        left = sorted(set(EXAMPLE.findall(text)))
        if left:
            raise ValueError(f"example addresses are left: {', '.join(left)}")
    except (ValueError, KeyError, TypeError, AttributeError, yaml.YAMLError) as e:
        print(f"FAIL: {args.command}: {e}", file=sys.stderr)
        return 1
    sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
