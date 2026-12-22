"""Tests of tools/platform.py on a synthetic workspace (no real checkouts needed)."""
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import importlib.util

spec = importlib.util.spec_from_file_location("telos_platform", Path(__file__).resolve().parents[1] / "platform.py")
tp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tp)


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def git_repo(path, files):
    for rel, text in files.items():
        write(path / rel, text)
    run = lambda *a: subprocess.run(["git", "-C", str(path), *a], check=True, capture_output=True)
    run("init", "-q", "-b", "main")
    run("-c", "user.email=t@t", "-c", "user.name=t", "add", "-A")
    run("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "init")


SCHEMA_A_100 = '{"$id": "urn:idp:telos:alpha:1.0.0"}\n'
SCHEMA_A_110 = '{"$id": "urn:idp:telos:alpha:1.1.0"}\n'


class PlatformTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = self.root = Path(self.tmp.name)
        write(root / "idp-contracts/idp.telos.alpha/1.0.0/schema.json", SCHEMA_A_100)
        write(root / "idp-contracts/idp.telos.alpha/1.1.0/schema.json", SCHEMA_A_110)
        write(root / "idp-contracts/registry.json", json.dumps({"namespaces": {"idp.telos.alpha": {
            "id": "urn:idp:telos:alpha:1.1.0", "version": "1.1.0", "status": "PUBLISHED", "schema": "idp.telos.alpha/1.1.0/schema.json",
            "previous": [{"version": "1.0.0", "schema": "idp.telos.alpha/1.0.0/schema.json"}]}}}))
        write(root / "catalog/components.yaml", """components:
  - {name: alpha, repository: x/alpha, contracts: {produces: idp.telos.alpha, consumes: []}}
  - {name: beta, repository: x/beta, contracts: {produces: null, consumes: [idp.telos.alpha]}}
""")
        write(root / "catalog/integrations.yaml", """integrations:
  - {id: beta-alpha, from: beta, to: alpha, interface: GET /x, contract: idp.telos.alpha, auth: [static], evidence: [a test]}
""")
        write(root / "catalog/ownership.yaml", """ownership:
  - {data: "Alpha thing, Alpha other", owner: alpha}
  - {data: "Beta thing", owner: beta}
""")
        git_repo(root / "alpha", {"api/contracts/schema.json": SCHEMA_A_110})
        git_repo(root / "beta", {"tests/contracts/idp.telos.alpha/1.0.0/schema.json": SCHEMA_A_100, "node_modules/x/contracts/idp.telos.alpha/9.9.9/schema.json": "{}"})

    def tearDown(self):
        self.tmp.cleanup()

    def platform(self):
        return tp.Platform(self.root)

    def test_matrix_judges_pins(self):
        rows = self.platform().matrix()["rows"]
        self.assertEqual(len(rows), 1)  # node_modules ignored, alpha's own api/contracts is not a pin
        self.assertEqual(rows[0]["status"], "COMPATIBLE")
        self.assertIn("behind (1.0.0 -> 1.1.0", rows[0]["note"])

    def test_a_modified_copy_is_incompatible(self):
        write(self.root / "beta/tests/contracts/idp.telos.alpha/1.0.0/schema.json", '{"$id": "urn:idp:telos:alpha:1.0.0", "edited": true}\n')
        self.assertEqual(self.platform().matrix()["rows"][0]["status"], "INCOMPATIBLE")

    def test_a_pin_newer_than_registered_or_unknown_is_incompatible(self):
        write(self.root / "beta/tests/contracts/idp.telos.alpha/1.2.0/schema.json", "{}")
        notes = {r["pinned"]: r for r in self.platform().matrix()["rows"]}
        self.assertEqual(notes["1.2.0"]["status"], "INCOMPATIBLE")

    def test_unpinned_consumption_is_reported(self):
        (self.root / "beta/tests/contracts/idp.telos.alpha/1.0.0/schema.json").unlink()
        rows = self.platform().matrix()["rows"]
        self.assertEqual(rows[0]["status"], "UNPINNED")

    def test_check_passes_then_catches_drift(self):
        p = self.platform()
        bom, matrix = p.bom(docker=False), p.matrix()
        self.assertEqual(p.check(bom, matrix), ([], []))
        self.assertEqual(bom["components"][0]["contract"], {"namespace": "idp.telos.alpha", "version": "1.1.0"})
        # a component moved without regenerating the BOM
        write(self.root / "alpha/README.md", "x")
        subprocess.run(["git", "-C", str(self.root / "alpha"), "-c", "user.email=t@t", "-c", "user.name=t", "add", "-A"], check=True)
        subprocess.run(["git", "-C", str(self.root / "alpha"), "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "move"], check=True)
        problems, _ = p.check(bom, matrix)
        self.assertTrue(any("BOM pins" in x for x in problems), problems)
        # a stale matrix, a second owner, an integration to nowhere
        stale = {"rule": matrix["rule"], "rows": []}
        write(self.root / "catalog/ownership.yaml", 'ownership:\n  - {data: "Alpha thing", owner: alpha}\n  - {data: "Alpha thing", owner: beta}\n')
        write(self.root / "catalog/integrations.yaml", "integrations:\n  - {id: x, from: beta, to: gamma, interface: y, contract: idp.telos.zeta, auth: [], evidence: []}\n")
        problems, _ = tp.Platform(self.root).check(tp.Platform(self.root).bom(docker=False), stale)
        text = "\n".join(problems)
        for want in ("out of date", "two owners", "gamma is not a catalogued", "idp.telos.zeta is not registered", "no evidence"):
            self.assertIn(want, text)

    def test_the_golden_files_of_host_and_sandbox_must_be_the_same_bytes(self):
        pairs = [(a, fa, b, fb) for a, fa, b, fb in tp.GOLDEN_PAIRS]
        self.assertEqual(self.platform().golden_problems(), [])   # no checkouts of the two: nothing to compare (check() reports them as no checkout)
        for repo in ("idp-sandbox", "idp-host", "idp-workspace", "idp-eer"):
            git_repo(self.root / repo, {"README.md": repo})
        self.assertEqual(len(self.platform().golden_problems()), len(pairs))
        self.assertTrue(all("must both exist" in x for x in self.platform().golden_problems()), self.platform().golden_problems())
        for a, fa, b, fb in pairs:
            write(self.root / a / fa, '{"forms": []}\n')
            write(self.root / b / fb, '{"forms": []}\n')
        self.assertEqual(self.platform().golden_problems(), [])
        write(self.root / "idp-host" / pairs[1][3], '{"forms": [1]}\n')
        problems = self.platform().golden_problems()
        self.assertEqual(len(problems), 1)
        self.assertIn("differ", problems[0])
        self.assertIn("stage_results.json", problems[0])
        # the shared name vectors: a differing copy in either consumer is reported by name
        write(self.root / "idp-host" / pairs[1][3], '{"forms": []}\n')
        self.assertEqual(self.platform().golden_problems(), [])
        for i, repo in ((2, "idp-host"), (3, "idp-workspace")):
            write(self.root / repo / pairs[i][3], '{"notShown": [[173, 174]]}\n')
            problems = self.platform().golden_problems()
            self.assertEqual(len(problems), 1, problems)
            self.assertIn("names.json", problems[0])
            self.assertIn(repo, problems[0])
            self.assertIn("differ", problems[0])
            write(self.root / repo / pairs[i][3], '{"forms": []}\n')
        self.assertEqual(self.platform().golden_problems(), [])
        # idp-eer's approval schemas, which idp-workspace keeps copies of: a change in idp-eer names both files
        eer = [p for p in pairs if p[0] == "idp-eer"]
        self.assertEqual([Path(p[1]).name for p in eer], ["tenant-id.schema.json", "execution-approval-request.schema.json", "execution-approval-ack.schema.json"])
        for a, fa, b, fb in eer:
            write(self.root / a / fa, '{"required": []}\n')
            problems = self.platform().golden_problems()
            self.assertEqual(len(problems), 1, problems)
            self.assertIn(f"{a}/{fa} and {b}/{fb} differ", problems[0])
            write(self.root / a / fa, '{"forms": []}\n')
        # without a checkout of idp-eer (a private repository in CI) these pairs say nothing, even when a copy differs
        write(self.root / "idp-workspace" / eer[0][3], '{"edited": true}\n')
        self.assertEqual(len(self.platform().golden_problems()), 1)
        shutil.rmtree(self.root / "idp-eer")
        self.assertEqual(self.platform().golden_problems(), [])

    def vendored(self, files=None):
        """An idp-eii checkout with one commit, and an idp-host checkout that carries a copy of it."""
        files = files or {"go.mod": "module eii\n", "binding/spec.go": "package binding\n"}
        git_repo(self.root / "idp-eii", files)
        commit = subprocess.run(["git", "-C", str(self.root / "idp-eii"), "rev-parse", "HEAD"], check=True, capture_output=True, text=True).stdout.strip()
        source = f"# a copy\ncommit {commit}\n" + "".join(f"{hashlib.sha256(t.encode()).hexdigest()}  {n}\n" for n, t in sorted(files.items()))
        copy = {f"third_party/idp-eii/{n}": t for n, t in files.items()}
        git_repo(self.root / "idp-host", {**copy, "third_party/idp-eii/SOURCE": source})
        return commit, self.root / "idp-host/third_party/idp-eii", source

    def test_a_vendored_copy_is_the_bytes_of_the_commit_it_names(self):
        self.assertEqual(self.platform().vendored_problems(), ([], []))   # no idp-host checkout: nothing to compare
        commit, copy, _ = self.vendored()
        self.assertEqual(self.platform().vendored_problems(), ([], []))
        write(self.root / "idp-eii/binding/spec.go", "package binding // edited, not committed\n")   # the origin's working tree does not matter
        self.assertEqual(self.platform().vendored_problems(), ([], []))
        self.assertEqual(self.platform().vendored_commit("idp-host", "third_party/idp-eii"), commit)

    def test_an_edited_vendored_file_is_found_even_when_the_manifest_was_edited_with_it(self):
        _, copy, source = self.vendored()
        edited = "package binding // edited\n"
        write(copy / "binding/spec.go", edited)
        problems, _ = self.platform().vendored_problems()
        self.assertTrue(any("differs from its sha256" in p for p in problems), problems)
        write(copy / "SOURCE", source.replace(hashlib.sha256(b"package binding\n").hexdigest(), hashlib.sha256(edited.encode()).hexdigest()))
        problems, not_run = self.platform().vendored_problems()
        self.assertEqual(not_run, [])
        self.assertEqual(len(problems), 1, problems)
        self.assertIn("differs from idp-eii", problems[0])

    def test_a_file_added_to_or_missing_from_a_vendored_copy_is_found(self):
        _, copy, _ = self.vendored()
        write(copy / "binding/extra.go", "package binding\n")
        (copy / "go.mod").unlink()
        text = "\n".join(self.platform().vendored_problems()[0])
        self.assertIn("binding/extra.go is not in the manifest", text)
        self.assertIn("go.mod is in the manifest and is not a file", text)

    def test_without_the_origin_only_the_manifest_is_verified_and_said(self):
        _, copy, source = self.vendored()
        write(copy / "SOURCE", re.sub(r"(?m)^commit .*$", "commit " + "0" * 40, source))
        problems, not_run = self.platform().vendored_problems()   # a checkout that lacks the commit
        self.assertEqual(problems, [])
        self.assertIn("only the manifest", not_run[0])
        shutil.rmtree(self.root / "idp-eii")
        problems, not_run = self.platform().vendored_problems()
        self.assertEqual(problems, [])
        self.assertTrue(not_run[0].startswith("idp-eii: no checkout") and "only the manifest" in not_run[0], not_run)
        write(copy / "go.mod", "module other\n")   # the manifest is verified in any case
        self.assertTrue(self.platform().vendored_problems()[0])

    def test_check_honours_allow_missing_for_the_origin_of_a_copy(self):
        self.vendored()
        shutil.rmtree(self.root / "idp-eii")
        p = self.platform()
        doc = p.bom(docker=False)
        _, not_run = p.check(doc, p.matrix())
        self.assertTrue([x for x in not_run if x.startswith("idp-eii:") and not x.endswith("(allowed)")], not_run)
        _, not_run = p.check(doc, p.matrix(), ["idp-eii"])
        self.assertTrue([x for x in not_run if x.startswith("idp-eii:") and x.endswith("(allowed)")], not_run)

    def test_the_bom_records_the_commit_of_a_vendored_copy_and_check_holds_it(self):
        commit, _, _ = self.vendored()
        write(self.root / "catalog/components.yaml", "components:\n  - {name: idp-host, repository: x/h, contracts: {produces: null, consumes: []}}\n")
        p = self.platform()
        doc = p.bom(docker=False)
        self.assertEqual(doc["components"][0]["vendored"], {"idp-eii": commit})
        self.assertFalse([x for x in p.check(doc, p.matrix())[0] if "commit than" in x])
        doc["components"][0]["vendored"] = {"idp-eii": "1" * 40}
        self.assertTrue([x for x in p.check(doc, p.matrix())[0] if "another idp-eii commit" in x])

    def second_copy(self, commit_files):
        """idp-workspace with a copy of idp-eii as it is now; returns the commit it was made from."""
        commit = subprocess.run(["git", "-C", str(self.root / "idp-eii"), "rev-parse", "HEAD"], check=True, capture_output=True, text=True).stdout.strip()
        source = f"commit {commit}\n" + "".join(f"{hashlib.sha256(t.encode()).hexdigest()}  {n}\n" for n, t in sorted(commit_files.items()))
        top = "apps/web/src/surface/vendor"
        for n, t in commit_files.items():
            write(self.root / "idp-workspace" / top / n, t)
        write(self.root / "idp-workspace" / top / "SOURCE", source)
        return commit

    def two_components(self):
        write(self.root / "catalog/components.yaml", "components:\n  - {name: idp-host, repository: x/h, contracts: {produces: null, consumes: []}}\n"
                                                    "  - {name: idp-workspace, repository: x/w, contracts: {produces: null, consumes: []}}\n")

    def test_a_component_without_its_copy_directory_is_skipped_until_it_has_one(self):
        commit, _, _ = self.vendored()
        self.two_components()
        git_repo(self.root / "idp-workspace", {"README.md": "w"})
        self.assertEqual(self.platform().vendored_problems(), ([], []))
        entries = {e["name"]: e for e in self.platform().bom(docker=False)["components"]}
        self.assertNotIn("vendored", entries["idp-workspace"])
        self.second_copy({"catalog/currencies.json": "not in the commit\n"})   # once it exists, it is verified
        problems, _ = self.platform().vendored_problems()
        self.assertTrue(any("idp-workspace/apps/web/src/surface/vendor/catalog/currencies.json is not a file of idp-eii" in p for p in problems), problems)
        entries = {e["name"]: e for e in self.platform().bom(docker=False)["components"]}
        self.assertEqual(entries["idp-workspace"]["vendored"], {"idp-eii": commit})

    def test_two_copies_of_one_origin_are_each_verified_and_must_name_one_commit(self):
        first, host_copy, _ = self.vendored()
        self.two_components()
        git_repo(self.root / "idp-workspace", {"README.md": "w"})
        self.second_copy({"go.mod": "module eii\n"})
        p = self.platform()
        doc = p.bom(docker=False)
        self.assertEqual([e["vendored"] for e in doc["components"]], [{"idp-eii": first}, {"idp-eii": first}])
        self.assertEqual(p.vendored_problems(), ([], []))
        self.assertFalse([x for x in p.check(doc, p.matrix())[0] if "different commits" in x])
        # idp-eii moves and only Workspace copies it again: each copy still holds by itself, together they do not
        write(self.root / "idp-eii/go.mod", "module eii2\n")
        run = lambda *a: subprocess.run(["git", "-C", str(self.root / "idp-eii"), "-c", "user.email=t@t", "-c", "user.name=t", *a], check=True, capture_output=True)
        run("commit", "-qam", "second")
        second = self.second_copy({"go.mod": "module eii2\n"})
        problems, not_run = p.vendored_problems()
        self.assertEqual(not_run, [])
        self.assertEqual(len(problems), 1, problems)
        self.assertIn("different commits", problems[0])
        self.assertIn(f"idp-host {first[:12]}", problems[0])
        self.assertIn(f"idp-workspace {second[:12]}", problems[0])
        doc = p.bom(docker=False)
        found = [x for x in p.check(doc, p.matrix())[0] if "different commits" in x]
        self.assertTrue(any(x.startswith("platform-bom.yaml") for x in found), found)
        # each copy is reported on its own
        write(host_copy / "go.mod", "module edited\n")
        write(self.root / "idp-workspace/apps/web/src/surface/vendor/go.mod", "module edited too\n")
        text = "\n".join(p.vendored_problems()[0])
        self.assertIn("idp-host/third_party/idp-eii/go.mod differs", text)
        self.assertIn("idp-workspace/apps/web/src/surface/vendor/go.mod differs", text)

    def test_the_bom_alone_shows_two_commits_when_no_copy_can_be_read(self):
        doc = {"contracts": {"idp.telos.alpha": "1.1.0"}, "components": [{"name": "idp-host", "vendored": {"idp-eii": "1" * 40}},
                                                                       {"name": "idp-workspace", "vendored": {"idp-eii": "2" * 40}}]}
        p = self.platform()
        self.assertTrue(any("different commits" in x for x in p.check(doc, p.matrix())[0]))

    def test_a_platform_image_is_recorded_in_the_bom_with_its_source_tree(self):
        write(self.root / "catalog/images.yaml", "images:\n  - {name: demo-image, image: demo-image, path: deploy/images/demo}\n")
        write(self.root / "deploy/images/demo/Dockerfile", "FROM scratch\n")
        run = lambda *a: subprocess.run(["git", "-C", str(self.root), *a], check=True, capture_output=True)
        run("init", "-q", "-b", "main")
        run("-c", "user.email=t@t", "-c", "user.name=t", "add", "-A")
        run("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "init")
        bom = tp.Platform(self.root).bom(docker=False)
        (entry,) = bom["images"]
        self.assertEqual(entry["name"], "demo-image")
        self.assertEqual(entry["tree"], run("rev-parse", "HEAD:deploy/images/demo").stdout.decode().strip())
        self.assertTrue(entry["clean"])
        # a BOM without the image is stale: check says so
        stale = dict(bom, images=[])
        matrix = tp.Platform(self.root).matrix()
        problems, _ = tp.Platform(self.root).check(stale, matrix, allow_missing=["alpha", "beta"])
        self.assertTrue(any("demo-image" in x and "not in the BOM" in x for x in problems), problems)

    def test_a_catalogued_component_that_the_bom_does_not_pin_is_a_problem(self):
        p = self.platform()
        bom, matrix = p.bom(docker=False), p.matrix()
        self.assertEqual(p.check(bom, matrix), ([], []))
        bom["components"] = [c for c in bom["components"] if c["name"] != "beta"]   # as a BOM made before the component was catalogued
        problems, _ = p.check(bom, matrix)
        self.assertTrue(any("beta is in the catalog but not in the BOM" in x for x in problems), problems)

    def test_missing_checkout_is_not_run(self):
        p = self.platform()
        bom, matrix = p.bom(docker=False), p.matrix()
        import shutil
        shutil.rmtree(self.root / "beta")
        problems, not_run = tp.Platform(self.root).check(bom, matrix)
        self.assertEqual(problems, [])
        self.assertTrue(any("beta" in x and not x.endswith("(allowed)") for x in not_run), not_run)
        problems, not_run = tp.Platform(self.root).check(bom, matrix, allow_missing=["beta"])
        self.assertEqual(problems, [])
        self.assertTrue(not_run and all(x.endswith("(allowed)") for x in not_run), not_run)
        # the rows that can still be computed are still compared
        stale = {"rule": matrix["rule"], "rows": [r for r in matrix["rows"] if r["consumer"] != "beta"] + [{"consumer": "alpha", "status": "COMPATIBLE"}]}
        problems, _ = tp.Platform(self.root).check(bom, stale, allow_missing=["beta"])
        self.assertTrue(any("out of date" in x for x in problems), problems)


if __name__ == "__main__":
    unittest.main()
