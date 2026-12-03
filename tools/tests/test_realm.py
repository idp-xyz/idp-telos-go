"""deploy/keycloak/realm.py: the registry's generic role names stay out of every token that is not the registry's (idp-mcp-registry's admin, operator, reviewer are CLIENT roles, mapped into `roles` only by e2e-mcp)."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
GENERIC = {"admin", "operator", "reviewer"}


class RealmTest(unittest.TestCase):
    TENANT = "11111111-1111-4111-8111-111111111111"

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        d = Path(cls.tmp.name)
        before = sorted(p.name for p in ROOT.iterdir())
        # realm.py OUT_DIR TENANT_ID CLIENTS_FILE: the clients file (user passwords, client secrets) goes inside the temporary directory, and the process runs there
        subprocess.run([sys.executable, str(ROOT / "deploy/keycloak/realm.py"), str(d), cls.TENANT, str(d / "clients.json")], check=True, capture_output=True, cwd=d)
        cls.root_listing = (before, sorted(p.name for p in ROOT.iterdir()))
        cls.dir = d
        cls.realm = json.loads((d / "idp-realm.json").read_text())

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_the_files_are_written_inside_the_temporary_directory_and_nothing_appears_in_the_repository(self):
        self.assertTrue((self.dir / "clients.json").is_file())
        self.assertEqual(self.root_listing[0], self.root_listing[1], "the run left something in the repository root")
        self.assertEqual({u["attributes"]["tenant_id"][0] for u in self.realm["users"] if u["username"] == "bob"}, {self.TENANT})

    def test_no_realm_role_has_a_generic_name(self):
        names = {r["name"] for r in self.realm["roles"]["realm"]}
        self.assertFalse(names & GENERIC, names & GENERIC)

    def test_no_user_holds_a_generic_realm_role_so_no_token_of_the_realm_carries_one_by_the_roles_mapper(self):
        for u in self.realm["users"]:
            self.assertFalse(set(u.get("realmRoles") or []) & GENERIC, u["username"])

    def test_the_registry_roles_are_client_roles_of_the_registry_client(self):
        client_roles = {r["name"] for r in self.realm["roles"]["client"]["idp-mcp-registry"]}
        self.assertEqual(client_roles, GENERIC)
        users = {u["username"]: (u.get("clientRoles") or {}).get("idp-mcp-registry") for u in self.realm["users"]}
        self.assertEqual((users["carol"], users["alice"], users["bob"]), (["admin"], ["operator"], ["reviewer"]))
        self.assertEqual((users["scarol"], users["salice"], users["sbob"]), (["admin"], ["operator"], ["reviewer"]))

    def test_only_e2e_mcp_maps_the_client_roles_into_a_token(self):
        mappers = {c["clientId"]: [m for m in c.get("protocolMappers", []) if m["protocolMapper"] == "oidc-usermodel-client-role-mapper"] for c in self.realm["clients"]}
        for cid, ms in mappers.items():
            if cid == "e2e-mcp":
                self.assertEqual(len(ms), 1)
                self.assertEqual(ms[0]["config"]["usermodel.clientRoleMapping.clientId"], "idp-mcp-registry")
                self.assertEqual(ms[0]["config"]["claim.name"], "roles")
            else:
                self.assertEqual(ms, [], cid)

    def test_the_eraser_role_of_the_registry_stays_a_namespaced_realm_role(self):
        self.assertIn("mcp-eraser", {r["name"] for r in self.realm["roles"]["realm"]})
        users = {u["username"]: set(u.get("realmRoles") or []) for u in self.realm["users"]}
        self.assertIn("mcp-eraser", users["eli"])
        self.assertIn("mcp-eraser", users["eva"])


if __name__ == "__main__":
    unittest.main()
