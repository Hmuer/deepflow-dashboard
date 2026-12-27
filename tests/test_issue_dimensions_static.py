"""Static regression guards for anomaly-event dimensions and contributor drilldown."""

import os
import unittest


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(rel):
    with open(os.path.join(ROOT, rel), "r", encoding="utf-8") as fh:
        return fh.read()


class IssueDimensionStaticTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = read("server.py")
        cls.app = read("static/app.js")
        cls.html = read("static/dashboard.html")
        cls.css = read("static/style.css")

    def test_server_emits_dimension_and_contributors(self):
        for snippet in (
            'def attach_contributors(n0, candidates, src)',
            '"contributor_dimension"',
            '"contributors"',
            'dimension="business"',
            'dimension="service"',
            'dimension="instance"',
            '"business" if biz else "global"',
            'group=("auto_instance", "auto_instance_id")',
            '("Percentile(`rrt`,0.95)", "i_p95")',
            'inst_series[_nm] = {"req": _rq, "err": _er, "p95": _p9,',
            '"baseline": base, "dimension": dimension,',
            'f_inst_net = POOL.submit',
            'issues_all = [i for i in (ov.get("issues") or []) if i.get("service")]',
        ):
            with self.subTest(snippet=snippet):
                self.assertTrue(snippet in self.server, "缺少：" + snippet)
        # Aggregate business events stay in the list and carry service contributors.
        self.assertIn(
            'detect(err, p95, req, tout, retr, business=biz_name, dimension="business")',
            self.server)
        self.assertIn('attach_contributors(_n0, list(svc_series.items()), "service")',
                      self.server)
        # Service-scoped events carry instance contributors and instances are detected separately.
        self.assertIn('attach_contributors(_n0, list(inst_series.items()), "instance")',
                      self.server)
        self.assertIn('instance=_nm,', self.server)

    def test_frontend_renders_dimensions_and_contributor_tags(self):
        for snippet in (
            "const ISSUE_DIM_LABEL",
            "function issueDim(i)",
            "function issueContributors(i)",
            'class="dim-tag dim-',
            'class="d contrib"',
            'class="contrib-tag${link ? " is-link" : ""}"',
            ".contrib-tag[data-svc]",
            'return dim === "service" && i.service === state.service;',
            'return dim === "business" || dim === "global";',
        ):
            with self.subTest(snippet=snippet):
                self.assertTrue(snippet in self.app, "缺少：" + snippet)
        self.assertIn("异常事件 <span class=\"count-badge\" id=\"issueCount\"></span>",
                      self.html)
        self.assertIn("维度=检测口径", self.html)
        for snippet in (".dim-tag {", ".dim-tag.dim-business", ".contrib-tag {",
                        ".contrib-tag.is-link"):
            with self.subTest(snippet=snippet):
                self.assertTrue(snippet in self.css, "缺少：" + snippet)


if __name__ == "__main__":
    unittest.main()
