"""Tests of the sandbox rule of tools/k8s_check.py (idp-sandbox D44): the staged files of the two-stage delivery live in the service's memory, so the sandbox Deployment is
one instance that never overlaps itself (replicas 1, strategy Recreate). The render itself needs Go and the network (kustomize); these tests give the rule rendered documents."""
import copy
import sys
import unittest
from pathlib import Path

TOOLS = str(Path(__file__).resolve().parents[1])
sys.path.insert(0, TOOLS)
import k8s_check  # noqa: E402
sys.path.remove(TOOLS)   # tools/platform.py would shadow the standard library's platform for the tests imported after this one

GOOD = {"kind": "Deployment", "metadata": {"name": "idp-sandbox", "namespace": "idp-sandbox"}, "spec": {"replicas": 1, "strategy": {"type": "Recreate"}}}


def problems(*docs):
    return k8s_check.sandbox_single_instance_problems(list(docs), "test")


class SandboxSingleInstance(unittest.TestCase):
    def test_the_shipped_shape_passes(self):
        self.assertEqual(problems(GOOD), [])

    def test_two_replicas_fail(self):
        d = copy.deepcopy(GOOD)
        d["spec"]["replicas"] = 2
        self.assertTrue(any("replicas 2" in p for p in problems(d)))

    def test_no_replicas_field_fails(self):   # an absent field is the cluster's default, 1 today, but the rule wants it written
        d = copy.deepcopy(GOOD)
        del d["spec"]["replicas"]
        self.assertTrue(any("replicas None" in p for p in problems(d)))

    def test_rolling_update_fails(self):
        d = copy.deepcopy(GOOD)
        d["spec"]["strategy"] = {"type": "RollingUpdate"}
        self.assertTrue(any("RollingUpdate" in p for p in problems(d)))

    def test_default_strategy_fails(self):
        d = copy.deepcopy(GOOD)
        del d["spec"]["strategy"]
        self.assertTrue(any("strategy None" in p for p in problems(d)))

    def test_missing_deployment_fails(self):
        self.assertEqual(len(problems()), 1)

    def test_the_ingest_instance_is_not_this_one(self):
        other = copy.deepcopy(GOOD)
        other["metadata"] = {"name": "idp-sandbox-ingest", "namespace": "idp-sandbox-ingest"}
        other["spec"]["replicas"] = 3
        self.assertEqual(problems(GOOD, other), [])


if __name__ == "__main__":
    unittest.main()
