"""DeepFlow dependency monitor unit tests (no DeepFlow network required)."""

import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

_TMP = tempfile.mkdtemp(prefix="df-env-dependencies-test-")
os.environ["DF_DATA_DIR"] = _TMP

import server  # noqa: E402


def tearDownModule():
    shutil.rmtree(_TMP, ignore_errors=True)


class EnvDependencyTests(unittest.TestCase):
    def test_detects_deepflow_owned_components_and_ignores_other_mysql(self):
        pods = [
            {"NAME": "deepflow-server-0", "POD_CLUSTER_NAME": "DF-DEMO",
             "POD_NAMESPACE_NAME": "deepflow", "STATE": 1,
             "LABEL": "app:deepflow, component:deepflow-server"},
            {"NAME": "mysql-deployment-0", "POD_CLUSTER_NAME": "DF-DEMO",
             "POD_NAMESPACE_NAME": "deepflow", "STATE": 1,
             "LABEL": "app:deepflow, component:mysql"},
            {"NAME": "redis-deployment-0", "POD_CLUSTER_NAME": "DF-DEMO",
             "POD_NAMESPACE_NAME": "deepflow", "STATE": 0,
             "LABEL": "app:deepflow, component:redis"},
            {"NAME": "other-mysql", "POD_CLUSTER_NAME": "DF-DEMO",
             "POD_NAMESPACE_NAME": "other", "STATE": 1,
             "LABEL": "app:other, component:mysql"},
        ]
        nodes = [
            {"NAME": "node-1", "POD_CLUSTER_NAME": "DF-DEMO", "STATE": 1},
            {"NAME": "node-2", "POD_CLUSTER_NAME": "DF-DEMO", "STATE": 0},
        ]
        clusters = [{"NAME": "DF-DEMO", "VERSION": "Kubernetes v1.30.0"}]

        def fake_request(env, path):
            if path.endswith("/v2/pods"):
                return {"OPT_STATUS": "SUCCESS", "DATA": pods}
            if path.endswith("/v2/pod-nodes"):
                return {"OPT_STATUS": "SUCCESS", "DATA": nodes}
            if path.endswith("/v2/pod-clusters"):
                return {"OPT_STATUS": "SUCCESS", "DATA": clusters}
            if path.endswith("/v1/ck_version/"):
                return {"OPT_STATUS": "SUCCESS", "DATA": "24.8.1"}
            raise AssertionError(path)

        with mock.patch.object(server, "env_request", side_effect=fake_request):
            snap = server._build_env_dependency_snapshot(
                {"id": "demo", "name": "Demo"})
        self.assertEqual(snap["management"]["clusters"], ["DF-DEMO"])
        self.assertEqual(snap["management"]["namespaces"], ["deepflow"])
        by_key = {c["key"]: c for c in snap["components"]}
        self.assertEqual(by_key["mysql"]["pod_total"], 1)
        self.assertEqual(by_key["mysql"]["state"], "ok")
        self.assertEqual(by_key["redis"]["state"], "bad")
        self.assertEqual(by_key["redis"]["pod_bad"], 1)
        # ClickHouse has no Pod in this fixture, but v1/ck_version proves it is connected.
        self.assertEqual(by_key["clickhouse"]["state"], "ok")
        self.assertIn("24.8.1", by_key["clickhouse"]["detail"])
        self.assertEqual(snap["kubernetes"]["state"], "bad")
        self.assertEqual(snap["kubernetes"]["nodes"]["not_ready"], ["node-2"])

    def test_parse_labels_supports_json_and_comma_formats(self):
        self.assertEqual(
            server._ev_dep_parse_labels('app:deepflow, component:mysql')["component"],
            "mysql")
        self.assertEqual(
            server._ev_dep_parse_labels('{"app":"deepflow","component":"redis"}')["component"],
            "redis")


if __name__ == "__main__":
    unittest.main(verbosity=2)
