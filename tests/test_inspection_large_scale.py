"""巡检明细「重要信息前置 + 万级对象收敛」验证。

覆盖：
- 采集器内存增长：触发对象在前、背景在后；+0.01GB 显示为 MB；
- 1 万采集器：总数 + 前 5 + 其余数量，明细长度有界；
- 采集器重启：严重原因优先，普通原因不挤占 Top；
- 采集丢包 / 数据丢包 / 熔断：按严重程度排序并带总数 / 其余数量；
- 系统负载 / 磁盘 / 采集器主机资源：排序与计数。
"""
import json
import os
import tempfile
import unittest
from unittest import mock

import server


def _raw():
    return ({"DATA": []}, None)


def _agent(**kw):
    base = {
        "host": "agent-a", "ip": "10.0.0.1",
        "mem_limit_ratio": 0.2, "cpu_limit_ratio": 0.1,
        "mem_delta_gb": 0.0, "mem_delta_pct": 0.0,
        "mem_short_ready": True, "mem_short_grow": False,
        "mem_short_delta_gb": 0.0, "mem_short_pct": 0.0,
        "mem_restarted_48h": False, "restarted": False,
        "restart_reason": "", "exceptions": [],
        "free_disk_pct": 80.0, "load15_ratio": 0.1, "sys_avail_pct": 70.0,
        "nic_drop_total": 0,
    }
    base.update(kw)
    return base


def _ah(**over):
    base = {
        "memory": {"available": False},
        "restarts": {"available": False},
        "kernels": {"available": False},
        "drops": {"nic_available": False},
        "circuit_breakers": {"available": False},
    }
    base.update(over)
    return base


def _build(servers=None, agents=None, ah=None, alerts=None, thresholds=None):
    raw = _raw()
    alerts = alerts or {"server": [], "agent": []}
    with mock.patch.object(server, "_inspection_mysql_backup_check",
                           return_value={"state": "ok", "detail": "x", "action": ""}):
        return server._build_env_inspection(
            servers or [], agents or [], alerts,
            raw, raw, raw, raw, raw, raw, raw, raw, raw,
            ah if ah is not None else _ah(), raw,
            include_checks=True, thresholds=thresholds)


class InspectionImportantFirstTests(unittest.TestCase):
    def _mph(self):
        return {
            "available": True, "total_gb": 6.2,
            "delta_gb": 0.11, "pct": 1.8,
            "recent_avg_gb": 6.31, "prev_avg_gb": 6.2,
            "top": [{"host": "cn-beijing.10.1.3.82-V110",
                     "mem_delta_gb": 0.12, "mem_delta_pct": 19.4}],
            "comparison": {"ready": True, "min_buckets": 12, "agents_partial": 0},
        }

    def test_memory_short_growth_leads_and_mb_format(self):
        agents = [
            _agent(host="cn-beijing.10.1.0.57-V142",
                   mem_short_delta_gb=0.01, mem_short_pct=1.1),
            _agent(host="quota-host", mem_limit_ratio=1.0),
            _agent(host="grow-host", mem_delta_gb=0.12, mem_delta_pct=19.4),
            _agent(host="restart-host", mem_restarted_48h=True),
        ]
        state, detail, action = server._inspection_memory_growth_check(
            agents, self._mph(), thresholds={})
        self.assertEqual(state, "bad")
        self.assertTrue(detail.startswith("异常：近 3 小时连续增长"), detail)
        self.assertLess(detail.index("近 3 小时连续增长"), detail.index("内存配额峰值"))
        self.assertLess(detail.index("内存配额峰值"), detail.index("背景："))
        self.assertLess(detail.index("背景："), detail.index("采集器内存合计"))
        self.assertIn("+10.2MB（+1.1%）", detail)
        self.assertNotIn("+0.01GB", detail)
        self.assertIn("内存配额峰值 ≥100% 的采集器 1 个：quota-host（100%）", detail)
        self.assertIn("近 48h 内有重启 1 个（restart-host）", detail)
        self.assertIn("最近 24h 均值 6.31GB 较前 24h 均值 6.20GB", detail)
        self.assertIn("采集器运行健康", action)

    def test_memory_growth_10k_collectors_bounded(self):
        agents = []
        for i in range(8000):
            host = "agent-%05d" % i
            pct = 9.9 if i == 0 else (8.8 if i == 1 else (2.0 + (i % 17) / 100.0))
            delta = 0.05 if i == 0 else 0.02
            agents.append(_agent(host=host, mem_short_delta_gb=delta,
                                 mem_short_pct=pct,
                                 mem_restarted_48h=(i < 500)))
        for i in range(8000, 9000):
            agents.append(_agent(host="quota-%05d" % i, mem_limit_ratio=1.0))
        for i in range(9000, 10000):
            agents.append(_agent(host="normal-%05d" % i))
        mph = {
            "available": True, "total_gb": 6200.0,
            "delta_gb": 11.0, "pct": 1.8,
            "recent_avg_gb": 6310.0, "prev_avg_gb": 6200.0,
            "top": [{"host": "agent-00000", "mem_delta_gb": 1.2,
                     "mem_delta_pct": 25.0}],
            "comparison": {"ready": True, "min_buckets": 12, "agents_partial": 0},
        }
        state, detail, action = server._inspection_memory_growth_check(
            agents, mph, thresholds={})
        self.assertEqual(state, "bad")
        self.assertIn("近 3 小时连续增长 8,000 个采集器", detail)
        self.assertIn("agent-00000 +51.2MB（+9.9%）", detail)
        self.assertIn("内存配额峰值 ≥100% 的采集器 1,000 个", detail)
        self.assertIn("另有 7,995 个", detail)
        self.assertIn("另有 995 个", detail)
        self.assertLess(len(detail), 1500)
        # 第 6 个触发采集器不应展开（只列前 5 个）
        self.assertNotIn("agent-00006", detail)
        self.assertNotIn("normal-09999", detail)
        self.assertIn("采集器运行健康", action)

    def test_memory_warn_trigger_before_background(self):
        agents = [_agent(host="grow-a", mem_delta_gb=0.2, mem_delta_pct=20.0)]
        mph = {
            "available": True, "total_gb": 1.2, "delta_gb": 0.2, "pct": 20.0,
            "recent_avg_gb": 1.2, "prev_avg_gb": 1.0,
            "top": [{"host": "grow-a", "mem_delta_gb": 0.2, "mem_delta_pct": 20.0}],
            "comparison": {"ready": True, "min_buckets": 12, "agents_partial": 0},
        }
        state, detail, _ = server._inspection_memory_growth_check(agents, mph, thresholds={})
        self.assertEqual(state, "warn")
        self.assertTrue(detail.startswith("提醒：24h 日环比增长"), detail)
        self.assertLess(detail.index("24h 日环比增长"), detail.index("背景："))
        self.assertIn("最近 24h 均值 1.20GB 较前 24h 均值 1.00GB", detail)

    def test_restart_severe_first_and_bounded(self):
        agents = []
        for i in range(6):
            agents.append(_agent(host="sev-%02d" % i, restarted=True,
                                 restart_reason="max_memory", create_time_ms=1))
        for i in range(5):
            agents.append(_agent(host="normal-%02d" % i, restarted=True,
                                 restart_reason="未上报明确原因", create_time_ms=1))
        ah = _ah(restarts={"available": True, "count": 11, "agents": [
            {"host": "normal-00", "reason": "未上报明确原因"}]})
        ins = _build(agents=agents, ah=ah)
        chk = [c for c in ins["checks"] if c["name"] == "采集器重启"][0]
        self.assertEqual(chk["state"], "bad")
        self.assertTrue(chk["detail"].startswith("严重原因重启 6 个"), chk["detail"])
        self.assertIn("窗口内共重启 11 个", chk["detail"])
        self.assertIn("sev-00（max_memory）", chk["detail"])
        self.assertIn("另有 1 个", chk["detail"])
        self.assertNotIn("normal-00", chk["detail"])

    def test_drops_and_circuit_breakers_sorted_with_counts(self):
        agents = [
            _agent(host="drop-a", nic_drop_total=10),
            _agent(host="drop-b", nic_drop_total=500),
            _agent(host="drop-c", nic_drop_total=50),
            _agent(host="cb-a", mem_limit_ratio=1.0, exceptions=[8192]),
            _agent(host="cb-b", mem_limit_ratio=0.9, exceptions=[8192]),
        ]
        ah = _ah(
            drops={
                "nic_available": True, "nic_agent_count": 3,
                "nic_agents": [
                    {"host": "drop-a", "nic_drop_total": 10},
                    {"host": "drop-b", "nic_drop_total": 500},
                    {"host": "drop-c", "nic_drop_total": 50}],
                "internal": [
                    {"name": "metric-low", "value": 10, "hosts": 2},
                    {"name": "metric-high", "value": 90, "hosts": 5}],
                "internal_count": 2,
            },
            circuit_breakers={
                "available": True,
                "agents": [
                    {"host": "cb-a", "mem_limit_ratio": 1.0, "exceptions": [8192]},
                    {"host": "cb-b", "mem_limit_ratio": 0.9, "exceptions": [8192]}],
                "count": 2, "mem_limit_count": 1,
            })
        thresholds = {"数据丢包": {"drop_threshold": 50},
                      "采集丢包": {"drop_threshold": 5},
                      "熔断阈值命中": {"bad_count": 0, "warn_count": 10}}
        alerts = {"server": [], "agent": [
            {"name": "dispatcher.metrics.kernel_drops", "value": 10,
             "nonzero": True, "hosts": 1}]}
        ins = _build(agents=agents, ah=ah, alerts=alerts, thresholds=thresholds)
        by = {c["name"]: c for c in ins["checks"]}
        nic = by["采集丢包"]
        self.assertEqual(nic["state"], "bad")
        self.assertIn("采集侧网卡丢包 3 个采集器", nic["detail"])
        self.assertLess(nic["detail"].index("drop-b（500）"), nic["detail"].index("drop-c（50）"))
        self.assertLess(nic["detail"].index("drop-c（50）"), nic["detail"].index("drop-a（10）"))
        self.assertIn("按丢包数降序", nic["detail"])
        loss = by["数据丢包"]
        self.assertEqual(loss["state"], "warn")
        self.assertIn("按指标值降序", loss["detail"])
        self.assertLess(loss["detail"].index("metric-high（5 个 agent）"),
                        loss["detail"].index("metric-low（2 个 agent）"))
        cb = by["熔断阈值命中"]
        self.assertEqual(cb["state"], "bad")
        self.assertTrue(cb["detail"].startswith("熔断 / 配额命中 2 个"), cb["detail"])
        self.assertLess(cb["detail"].index("cb-a（"), cb["detail"].index("cb-b（"))

    def test_host_resources_and_server_order(self):
        agents = [
            _agent(host="hr-good"),
            _agent(host="hr-disk-low", free_disk_pct=2.0),
            _agent(host="hr-disk-mid", free_disk_pct=8.0),
            _agent(host="hr-load-high", load15_ratio=3.0),
        ]
        st, detail, _ = server._inspection_agent_host_resources_check(
            agents, thresholds={})
        self.assertEqual(st, "bad")
        self.assertTrue(detail.startswith("采集器主机资源风险"), detail)
        self.assertIn("磁盘可用 ≤10%（2 个）", detail)
        self.assertLess(detail.index("hr-disk-low 2.0%"), detail.index("hr-disk-mid 8.0%"))
        self.assertIn("load15/核 ≥1（1 个）：hr-load-high 3.0", detail)

        servers = [
            {"host": "s-a", "ip": "1.1.1.1", "disk_pct": 91.0,
             "disk_pct_path": "/", "load1": 8.0, "cpu_cores": 4,
             "load_per_core": 2.0, "host_mem_avail_pct": 50.0},
            {"host": "s-b", "ip": "1.1.1.2", "disk_pct": 99.0,
             "disk_pct_path": "/data", "load1": 16.0, "cpu_cores": 4,
             "load_per_core": 4.0, "host_mem_avail_pct": 50.0},
        ]
        ins = _build(servers=servers)
        by = {c["name"]: c for c in ins["checks"]}
        disk = by["磁盘使用率"]
        self.assertEqual(disk["state"], "bad")
        self.assertIn("2 台节点", disk["detail"])
        self.assertLess(disk["detail"].index("s-b"), disk["detail"].index("s-a"))
        load = by["系统负载"]
        self.assertEqual(load["state"], "bad")
        self.assertIn("2 台节点", load["detail"])
        self.assertLess(load["detail"].index("s-b"), load["detail"].index("s-a"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
