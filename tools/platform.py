"""IDP TELOS platform integration tool (docs/adr/ADR-0001-platform-integration.md T3, T4).

  python tools/platform.py bom     [--root DIR]   regenerate releases/platform-bom.yaml from the side-by-side checkouts
  python tools/platform.py matrix  [--root DIR]   regenerate releases/compatibility-matrix.yaml from the pinned contract copies
  python tools/platform.py check   [--root DIR]   verify catalog, BOM and matrix; exit 0 passed, 1 failed, 2 something could not run

DIR is the workspace root (default: this repository). Component repositories are expected as
DIR/<name> (the side-by-side clone layout). A missing checkout is NOT_RUN, never a pass.
"""
import argparse
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parents[1]
PIN = re.compile(r"(?:^|/)contracts/(idp\.telos\.[a-z]+)/(\d+\.\d+\.\d+)/schema\.json$")
SKIP_DIRS = {"node_modules", ".git", ".venv", "build", "dist", ".local"}


def load_yaml(path):
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def dump_yaml(path, header, data):
    body = yaml.safe_dump(data, sort_keys=False, allow_unicode=True, width=200)
    path.write_text(header + body, encoding="utf-8")


def version_tuple(v):
    return tuple(int(x) for x in v.split("."))


class Platform:
    def __init__(self, root):
        self.root = Path(root)
        self.registry = json.loads((self.root / "idp-contracts/registry.json").read_text(encoding="utf-8"))
        self.components = load_yaml(self.root / "catalog/components.yaml")["components"]
        self.integrations = load_yaml(self.root / "catalog/integrations.yaml")["integrations"]
        self.ownership = load_yaml(self.root / "catalog/ownership.yaml")["ownership"]
        images = self.root / "catalog/images.yaml"   # the images this repository builds itself (deploy/images/*)
        self.images = load_yaml(images)["images"] if images.exists() else []

    def checkout(self, name):
        path = self.root / name
        return path if (path / ".git").exists() else None

    def git(self, repo, *args):
        return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True).stdout.strip()

    def golden_problems(self):
        """The golden files the two repositories share must be byte for byte the same in the two checkouts (a pair whose checkout is missing is reported by check() as no checkout)."""
        problems = []
        for a, fa, b, fb in GOLDEN_PAIRS:
            ra, rb = self.checkout(a), self.checkout(b)
            if ra is None or rb is None:
                continue
            pa, pb = ra / fa, rb / fb
            if not pa.is_file() or not pb.is_file():
                problems.append(f"golden file: {a}/{fa if pa.is_file() else fa + ' (missing)'} and {b}/{fb if pb.is_file() else fb + ' (missing)'} must both exist")
            elif pa.read_bytes() != pb.read_bytes():
                problems.append(f"golden file: {a}/{fa} and {b}/{fb} differ (the two repositories test against different bytes)")
        return problems

    # ---- copies of another repository's sources inside a component (D298) ----
    def vendored_commit(self, component, copy):
        """The commit a vendored copy says it was made from (the `commit <sha>` line of its SOURCE), None when there is no copy or no such line."""
        repo = self.checkout(component)
        source = None if repo is None else repo / copy / "SOURCE"
        if source is None or not source.is_file():
            return None
        m = SOURCE_COMMIT.search(source.read_text(encoding="utf-8"))
        return m.group(1) if m else None

    def vendored_problems(self):
        """(problems, not_run). A vendored copy must be what its manifest (SOURCE: sha256 of every file) says, always; with a checkout of its origin that
        holds the named commit, it must also be byte for byte what that commit holds, read from git objects so that the origin's working tree does not
        matter. Without one, a not_run line says that only the manifest was verified."""
        problems, not_run = [], []
        problems += commit_disagreements("vendored copy", [(component, origin, commit) for component, origin, copy in VENDORED
                                                           for commit in [self.vendored_commit(component, copy)] if commit])
        for component, origin, copy in VENDORED:
            repo = self.checkout(component)
            if repo is None or not (repo / copy).exists():
                continue   # no checkout is reported by check(); a component without the copy has nothing to compare
            where, top = f"{component}/{copy}", repo / copy
            source = top / "SOURCE"
            if not source.is_file():
                problems.append(f"vendored copy: {where} has no SOURCE manifest")
                continue
            text = source.read_text(encoding="utf-8")
            commit = self.vendored_commit(component, copy)
            manifest = {}
            for line in text.splitlines():
                if not line or line.startswith("#") or line.startswith("commit "):
                    continue
                m = SOURCE_LINE.fullmatch(line)
                if not m or m.group(2).startswith("/") or ".." in m.group(2).split("/") or m.group(2) in manifest:
                    problems.append(f"vendored copy: {where}/SOURCE has a line that is not `<sha256>  <path>` of one file of the copy: {line[:100]!r}")
                    continue
                manifest[m.group(2)] = m.group(1)
            if not commit or not manifest:
                problems.append(f"vendored copy: {where}/SOURCE names no commit or no file")
                continue
            present = {p.relative_to(top).as_posix() for p in top.rglob("*") if p.is_symlink() or not p.is_dir()} - {"SOURCE"}
            for name in sorted(present - set(manifest)):
                problems.append(f"vendored copy: {where}/{name} is not in the manifest")
            for name, digest in sorted(manifest.items()):
                path = top / name
                if path.is_symlink() or not path.is_file():
                    problems.append(f"vendored copy: {where}/{name} is in the manifest and is not a file of the copy")
                elif hashlib.sha256(path.read_bytes()).hexdigest() != digest:
                    problems.append(f"vendored copy: {where}/{name} differs from its sha256 in SOURCE")
            upstream = self.checkout(origin)
            if upstream is None or subprocess.run(["git", "-C", str(upstream), "cat-file", "-e", f"{commit}^{{commit}}"], capture_output=True).returncode != 0:
                why = "no checkout" if upstream is None else f"the checkout does not hold commit {commit[:12]}"
                not_run.append(f"{origin}: {why}: only the manifest of {where} was verified, not its bytes against {origin} {commit[:12]}")
                continue
            for name in sorted(manifest):
                blob = subprocess.run(["git", "-C", str(upstream), "cat-file", "blob", f"{commit}:{name}"], capture_output=True)
                if blob.returncode != 0:
                    problems.append(f"vendored copy: {where}/{name} is not a file of {origin} {commit[:12]}")
                elif (top / name).is_file() and blob.stdout != (top / name).read_bytes():
                    problems.append(f"vendored copy: {where}/{name} differs from {origin} {commit[:12]}")
        return problems, not_run

    def registered(self, namespace):
        return self.registry["namespaces"].get(namespace)

    def registered_files(self, namespace):
        """version -> schema path (relative to idp-contracts) for the current and previous versions."""
        n = self.registered(namespace)
        if not n:
            return {}
        out = {n["version"]: n["schema"]}
        for p in n.get("previous", []):
            if p.get("schema"):
                out[p["version"]] = p["schema"]
        return out

    # ---- BOM (T3) ----
    def bom(self, docker=True):
        components = []
        for c in self.components:
            repo = self.checkout(c["name"])
            entry = {"name": c["name"], "repository": c["repository"]}
            if repo is None:
                entry["status"] = "NOT_RUN (no checkout)"
                components.append(entry)
                continue
            entry["commit"] = self.git(repo, "rev-parse", "HEAD")
            entry["clean"] = self.git(repo, "status", "--porcelain", "--untracked-files=no") == ""
            vendored = {origin: commit for component, origin, copy in VENDORED if component == c["name"]
                        for commit in [self.vendored_commit(component, copy)] if commit}
            if vendored:   # a build's SBOM cannot name these commits (the copies are not packages)
                entry["vendored"] = vendored
            produced = c["contracts"]["produces"]
            if produced:
                schema = json.loads((repo / "api/contracts/schema.json").read_text(encoding="utf-8"))
                entry["contract"] = {"namespace": produced, "version": schema["$id"].rsplit(":", 1)[1]}
            if docker and c.get("image") and c.get("platform"):  # only images the platform acceptance built and ran
                digest = self.image_digest(c["image"] + ":dev")
                if digest:
                    entry["image"] = {"reference": c["image"] + ":dev", "id": digest}
                extra = []   # a component with a second image (idp-browser: the renderer and its egress proxy) lists it in the catalog
                for name in c.get("extra_images", []):
                    d = self.image_digest(name + ":dev")
                    if d:
                        extra.append({"reference": name + ":dev", "id": d})
                if extra:
                    entry["extra_images"] = extra
            components.append(entry)
        contracts = {ns: n["version"] for ns, n in sorted(self.registry["namespaces"].items()) if n.get("status") == "PUBLISHED"}
        out = {"platform": "idp-telos", "release": "0.1.0-dev", "contracts": contracts, "components": components}
        if self.images:
            out["images"] = [self.platform_image(i, docker) for i in self.images]
        return out

    def platform_image(self, i, docker):
        """An image built from this repository: its source is the git tree of its directory (the tag it is published under), clean or not."""
        entry = {"name": i["name"], "path": i["path"]}
        try:
            entry["tree"] = self.git(self.root, "rev-parse", f"HEAD:{i['path']}")
            entry["clean"] = self.git(self.root, "status", "--porcelain", "--untracked-files=no", "--", i["path"]) == ""
        except subprocess.CalledProcessError:
            entry["status"] = "NOT_RUN (not a git checkout)"
        if docker:
            digest = self.image_digest(i["image"] + ":dev")
            if digest:
                entry["image"] = {"reference": i["image"] + ":dev", "id": digest}
        return entry

    @staticmethod
    def image_digest(ref):
        try:
            out = subprocess.run(["docker", "image", "inspect", "--format", "{{.Id}}", ref], capture_output=True, text=True, timeout=20)
        except (OSError, subprocess.TimeoutExpired):
            return None
        return out.stdout.strip() if out.returncode == 0 else None

    # ---- compatibility matrix (T3) ----
    def pins(self, name):
        """(namespace, version, path) of contract copies a component pins (its own api/contracts excluded)."""
        repo = self.checkout(name)
        if repo is None:
            return None
        found = []
        for path in sorted(repo.rglob("schema.json")):
            rel = path.relative_to(repo)
            if SKIP_DIRS & set(rel.parts) or rel.parts[:2] == ("api", "contracts"):
                continue
            m = PIN.search(rel.as_posix())
            if m:
                found.append((m.group(1), m.group(2), rel.as_posix(), path))
        return found

    def matrix(self):
        rows = []
        for c in self.components:
            pins = self.pins(c["name"])
            if pins is None:
                rows.append({"consumer": c["name"], "status": "NOT_RUN (no checkout)"})
                continue
            pinned_namespaces = set()
            for namespace, version, rel, path in pins:
                pinned_namespaces.add(namespace)
                rows.append(self.judge(c["name"], namespace, version, rel, path))
            for namespace in c["contracts"]["consumes"]:
                if namespace not in pinned_namespaces:
                    rows.append({"consumer": c["name"], "namespace": namespace, "pinned": None,
                                 "registered": (self.registered(namespace) or {}).get("version"),
                                 "status": "UNPINNED", "note": "consumed without a pinned contract copy; no consumer-side contract test"})
        return {"rule": "compatible = same major, registered >= pinned, the pinned version's schema is in idp-contracts "
                        "(so tools/validate.py proves every later minor additive) and the consumer's copy is byte-identical to it",
                "rows": rows}

    def judge(self, consumer, namespace, version, rel, path):
        row = {"consumer": consumer, "namespace": namespace, "pinned": version, "copy": rel}
        n = self.registered(namespace)
        if not n:
            return {**row, "status": "INCOMPATIBLE", "note": "namespace not registered"}
        row["registered"] = n["version"]
        files = self.registered_files(namespace)
        if version not in files or not (self.root / "idp-contracts" / files[version]).exists():
            return {**row, "status": "INCOMPATIBLE", "note": "pinned version is not in idp-contracts"}
        if version_tuple(version)[0] != version_tuple(n["version"])[0]:
            return {**row, "status": "INCOMPATIBLE", "note": "different major version"}
        if version_tuple(version) > version_tuple(n["version"]):
            return {**row, "status": "INCOMPATIBLE", "note": "pinned version is newer than the registered one"}
        registered_bytes = (self.root / "idp-contracts" / files[version]).read_bytes()
        if hashlib.sha256(path.read_bytes()).digest() != hashlib.sha256(registered_bytes).digest():
            return {**row, "status": "INCOMPATIBLE", "note": "the consumer's copy differs from the registered file of that version"}
        lag = "current" if version == n["version"] else f"behind ({version} -> {n['version']}, additive)"
        return {**row, "status": "COMPATIBLE", "note": lag}

    # ---- check (T4) ----
    def check(self, bom_doc, matrix_doc, allow_missing=()):
        problems, not_run = [], []
        names = {c["name"] for c in self.components} | {"idp-telos-go"}
        for c in self.components:
            p = c["contracts"]["produces"]
            if p and not self.registered(p):
                problems.append(f"{c['name']}: produces {p}, which is not registered")
            for ns in c["contracts"]["consumes"]:
                if not self.registered(ns):
                    problems.append(f"{c['name']}: consumes {ns}, which is not registered")
        producers = {c["contracts"]["produces"] for c in self.components if c["contracts"]["produces"]}
        for ns in self.registry["namespaces"]:
            if ns not in producers:
                problems.append(f"registered namespace {ns} has no producer in the catalog")
        ids = set()
        for i in self.integrations:
            if i["id"] in ids:
                problems.append(f"integration {i['id']} listed twice")
            ids.add(i["id"])
            for end in (i["from"], i["to"]):
                if end not in names:
                    problems.append(f"integration {i['id']}: {end} is not a catalogued component")
            if i.get("contract") and not self.registered(i["contract"]):
                problems.append(f"integration {i['id']}: contract {i['contract']} is not registered")
            if not i.get("evidence"):
                problems.append(f"integration {i['id']}: no evidence")
        owners = {}
        for o in self.ownership:
            if o["owner"] not in names:
                problems.append(f"ownership: {o['owner']} is not a catalogued component")
            for kind in (k.strip() for k in o["data"].split(",")):
                if kind in owners and owners[kind] != o["owner"]:
                    problems.append(f"ownership: {kind} has two owners ({owners[kind]}, {o['owner']})")
                owners[kind] = o["owner"]
        # the BOM pins the platform: checkouts must be at its commits, contracts as registered
        if bom_doc.get("contracts") != {ns: n["version"] for ns, n in sorted(self.registry["namespaces"].items()) if n.get("status") == "PUBLISHED"}:
            problems.append("platform-bom.yaml: contract versions differ from idp-contracts (run tools/platform.py bom)")
        in_bom = {entry["name"] for entry in bom_doc.get("components", [])}
        for c in self.components:  # a component of the catalog that the BOM does not pin would be released without a commit
            if c["name"] not in in_bom:
                problems.append(f"platform-bom.yaml: {c['name']} is in the catalog but not in the BOM (run tools/platform.py bom)")
        in_images = {entry["name"] for entry in bom_doc.get("images", [])}
        for i in self.images:   # an image this repository builds, which the BOM does not record, would be published without a source
            if i["name"] not in in_images:
                problems.append(f"platform-bom.yaml: the image {i['name']} is in catalog/images.yaml but not in the BOM (run tools/platform.py bom)")
        # also from the BOM alone, where a component's checkout is missing
        problems += commit_disagreements("platform-bom.yaml", [(entry["name"], origin, commit) for entry in bom_doc.get("components", [])
                                                               for origin, commit in sorted((entry.get("vendored") or {}).items())])
        for entry in bom_doc.get("components", []):
            repo = self.checkout(entry["name"])
            if repo is None:
                not_run.append(f"{entry['name']}: no checkout")
                continue
            if "commit" not in entry:
                problems.append(f"platform-bom.yaml: {entry['name']} has no commit")
                continue
            head = self.git(repo, "rev-parse", "HEAD")
            if head != entry["commit"]:
                problems.append(f"{entry['name']}: checkout at {head[:12]}, BOM pins {entry['commit'][:12]} (check out the BOM, or regenerate it)")
            if not entry.get("clean", False):
                problems.append(f"platform-bom.yaml: {entry['name']} was not clean when the BOM was made")
            for component, origin, copy in VENDORED:
                if component == entry["name"] and (entry.get("vendored") or {}).get(origin) != self.vendored_commit(component, copy):
                    problems.append(f"platform-bom.yaml: {component} records another {origin} commit than {copy}/SOURCE names (run tools/platform.py bom)")
            want = entry.get("contract")
            if want and (self.registered(want["namespace"]) or {}).get("version") != want["version"]:
                problems.append(f"{entry['name']}: produces {want['namespace']} {want['version']}, registered is different")
        # the committed matrix must be what the checkouts say now, and have no incompatibility
        current = self.matrix()
        for row in current["rows"]:
            if str(row.get("status", "")).startswith("NOT_RUN"):
                not_run.append(f"matrix: {row['consumer']}: no checkout")
            elif row["status"] == "INCOMPATIBLE":
                problems.append(f"matrix: {row['consumer']} pins {row['namespace']} {row.get('pinned')}: {row['note']}")
        missing = {line.split(":")[0] for line in not_run} | {line.split(": ")[1] for line in not_run if line.startswith("matrix: ")}
        if not not_run:
            if matrix_doc != current:
                problems.append("compatibility-matrix.yaml is out of date (run tools/platform.py matrix)")
        else:  # compare the rows that could be computed
            keep = lambda rows: [r for r in rows if r["consumer"] not in missing]
            if keep(matrix_doc.get("rows", [])) != keep(current["rows"]):
                problems.append("compatibility-matrix.yaml is out of date (run tools/platform.py matrix)")
        problems += self.golden_problems()
        # after the matrix: a copy verified by its manifest alone says nothing about the matrix's rows
        vendored_problems, vendored_not_run = self.vendored_problems()
        problems += vendored_problems
        not_run += vendored_not_run
        allowed = [line for line in not_run if any(line.startswith(a + ":") or line.startswith("matrix: " + a + ":") for a in allow_missing)]
        return problems, [line for line in not_run if line not in allowed] + [f"{line} (allowed)" for line in allowed]


# A component that carries a copy of another repository's sources: (component, origin, directory). idp-host compiles idp-eii from third_party/idp-eii
# (ADR-0001 D298) and idp-workspace builds idp-eii's validator and tables from apps/web/src/surface/vendor (ADR-0001 D44): each copy names its commit in
# SOURCE, and the BOM records that commit beside the component's own. Copies of one origin must name one commit: HOST's Go validator and Workspace's
# TypeScript validator judge the same surfaces.
VENDORED = [("idp-host", "idp-eii", "third_party/idp-eii"),
            ("idp-workspace", "idp-eii", "apps/web/src/surface/vendor")]


def commit_disagreements(what, claims):
    """claims: (component, origin, commit). One line for each origin whose copies name more than one commit."""
    by_origin = {}
    for component, origin, commit in claims:
        by_origin.setdefault(origin, {})[component] = commit
    return [f"{what}: the copies of {origin} are of different commits (" + ", ".join(f"{c} {str(h)[:12]}" for c, h in sorted(copies.items())) + "): they must come from one commit"
            for origin, copies in sorted(by_origin.items()) if len(set(copies.values())) > 1]
SOURCE_COMMIT = re.compile(r"^commit ([0-9a-f]{40})$", re.M)
SOURCE_LINE = re.compile(r"([0-9a-f]{64})  (\S+)")


# idp-host and idp-sandbox each keep a copy of two golden files and test against their own: the sandbox's corpus of ordinary files (what HOST's check must never refuse) and its
# staged results (what the HOST must read). The two copies being the same bytes is what makes the two repositories' tests one test (delivered-files design v2, 附二.3).
# The third is the shared name vectors (the file-name rules and the characters that are not shown): the sandbox produces names.json, and idp-host and idp-workspace keep a
# byte-for-byte copy and test their own rules against it (name-vectors-design.md).
# The fourth group is the one operation of idp-eer's own API (eer/v1) that idp-workspace calls, POST /v1/executions/{id}/approval: its request, its acknowledgement and the
# tenant id both refer to. idp-workspace keeps a byte-for-byte copy and holds what it sends and reads against it, so a change of these schemas in idp-eer is red here, as a
# registered contract's would be. The full registration of eer/v1 waits for a second consumer (docs/adr/eer-contract-registration-design.md, section 5).
# Append only: tools/tests/test_platform.py names the earlier pairs by their index.
GOLDEN_PAIRS = [("idp-sandbox", "tests/corpus/forms/corpus_forms.json", "idp-host", "internal/harness/testdata/corpus_forms.json"),
                ("idp-sandbox", "tests/corpus/stage_results.json", "idp-host", "internal/run/testdata/stage_results.json"),
                ("idp-sandbox", "internal/files/testdata/names.json", "idp-host", "internal/harness/testdata/names.json"),
                ("idp-sandbox", "internal/files/testdata/names.json", "idp-workspace", "internal/files/testdata/names.json"),
                ("idp-eer", "contracts/schemas/eer/v1/tenant-id.schema.json", "idp-workspace", "internal/dispatch/testdata/eer-v1/tenant-id.schema.json"),
                ("idp-eer", "contracts/schemas/eer/v1/execution-approval-request.schema.json", "idp-workspace", "internal/dispatch/testdata/eer-v1/execution-approval-request.schema.json"),
                ("idp-eer", "contracts/schemas/eer/v1/execution-approval-ack.schema.json", "idp-workspace", "internal/dispatch/testdata/eer-v1/execution-approval-ack.schema.json")]


HEADERS = {
    "bom": "# Generated by tools/platform.py bom (ADR-0001 T3): the platform release = these component commits.\n"
           "# CI checks the components out at these commits; regenerate after moving a component.\n",
    "matrix": "# Generated by tools/platform.py matrix (ADR-0001 T3) from the contract copies each component pins.\n",
}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("command", choices=["bom", "matrix", "check"])
    ap.add_argument("--root", type=Path, default=HERE)
    ap.add_argument("--no-docker", action="store_true", help="bom: do not record local image ids")
    ap.add_argument("--allow-missing", action="append", default=[], metavar="NAME",
                    help="check: a component that cannot be checked out here (e.g. a private repository in CI) is reported, not failed")
    args = ap.parse_args(argv)
    p = Platform(args.root)
    bom_path, matrix_path = args.root / "releases/platform-bom.yaml", args.root / "releases/compatibility-matrix.yaml"
    if args.command == "bom":
        dump_yaml(bom_path, HEADERS["bom"], p.bom(docker=not args.no_docker))
        print("wrote", bom_path)
        return 0
    if args.command == "matrix":
        dump_yaml(matrix_path, HEADERS["matrix"], p.matrix())
        print("wrote", matrix_path)
        return 0
    problems, not_run = p.check(load_yaml(bom_path), load_yaml(matrix_path), args.allow_missing)
    for line in problems:
        print("FAIL:", line)
    for line in not_run:
        print("NOT_RUN:", line)
    if problems:
        return 1
    if any(not line.endswith("(allowed)") for line in not_run):
        return 2
    print("PASSED: catalog, BOM and compatibility matrix")
    return 0


if __name__ == "__main__":
    sys.exit(main())
