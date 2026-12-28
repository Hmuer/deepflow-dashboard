"""Static regression guards for 0.346 non-root Linux installation."""

import os
import unittest


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(rel):
    with open(os.path.join(ROOT, rel), "r", encoding="utf-8") as fh:
        return fh.read()


class InstallNonRootStaticTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.install = read("install.sh")
        cls.gitignore = read(".gitignore")
        cls.readme = read("install_README.md")
        cls.skill = read("skills/SKILL.md")
        cls.help = read("static/help-content.html")
        cls.root_readme = read("README.md")
        cls.deploy = read("DEPLOY.md")

    def test_install_script_switches_by_uid(self):
        self.assertIn('if [ "$(id -u)" -eq 0 ]; then', self.install)
        self.assertNotIn('if [ "$(id -u)" -ne 0 ]; then', self.install)
        self.assertNotIn("请用 root 运行", self.install)
        # 默认目录：root /opt，非 root 用户家目录
        self.assertIn('APP_DIR="/opt/DeepFlow-dashboard"', self.install)
        self.assertIn('APP_DIR="$HOME/DeepFlow-dashboard"', self.install)
        # 非 root 不能监听特权端口
        self.assertIn('[ "$IS_ROOT" -eq 0 ] && [ "$PORT" -lt 1024 ]', self.install)

    def test_install_script_user_systemd_and_background_fallback(self):
        for snippet in (
            "XDG_RUNTIME_DIR",
            "systemctl --user show-environment",
            'WantedBy=${wanted_by}',
            'write_unit default.target',
            'write_unit multi-user.target',
            'systemctl --user daemon-reload',
            'systemctl --user enable --now',
            "loginctl show-user",
            "/var/lib/systemd/linger/",
            "enable-linger",
        ):
            with self.subTest(snippet=snippet):
                self.assertIn(snippet, self.install)
        # 未开启 linger 的用户级服务会在注销后停止；安装脚本应改走后台模式
        self.assertIn("[ \"$USER_SYSTEMD\" -eq 1 ] && [ \"$LINGER\" -eq 1 ]", self.install)
        self.assertIn("未开启 linger", self.install)
        for snippet in (
            'PID_FILE="$APP_DIR/deepflow-dashboard.pid"',
            'LOG_FILE="$APP_DIR/deepflow-dashboard.log"',
            "start_background()",
            "stop_background()",
            "pid_is_server()",
            "exec nohup env HOST=",
            '"$PYTHON_BIN" "$APP_DIR/server.py"',
        ):
            with self.subTest(snippet=snippet):
                self.assertIn(snippet, self.install)
        # 先停旧 PID 再启动，避免重跑后旧进程占端口 / 旧代码继续运行
        self.assertIn('stop_background "$old"', self.install)
        # PID 复用 / 陈旧 PID 文件不能误杀无关进程
        self.assertIn('if pid_is_server "$old"; then', self.install)
        self.assertIn("忽略旧 PID 文件", self.install)

    def test_install_script_systemd_working_directory_unquoted(self):
        # systemd 不会去掉 WorkingDirectory 的引号，加了会被判为非绝对路径
        self.assertIn("WorkingDirectory=${APP_DIR}\n", self.install)
        self.assertNotIn('WorkingDirectory="${APP_DIR}"', self.install)
        self.assertIn('ExecStart="${PYTHON_BIN}" "${APP_DIR}/server.py"', self.install)
        # 路径含引号 / 反斜杠 / % 会破坏 unit，必须拒绝
        self.assertIn('check_unit_paths "$APP_DIR" "APP_DIR"', self.install)
        self.assertIn('check_unit_paths "$PYTHON_BIN" "PYTHON_BIN"', self.install)

    def test_install_script_keeps_single_file_same_dir_install_safe(self):
        # 在 ~/DeepFlow-dashboard 原地安装时不能 cp 自己
        self.assertIn('if [ "$APP_DIR" = "$HERE" ]; then', self.install)
        self.assertIn("跳过文件复制", self.install)

    def test_gitignore_ignores_pid(self):
        lines = [x.strip() for x in self.gitignore.splitlines()]
        self.assertIn("deepflow-dashboard.pid", lines)

    def test_docs_describe_nonroot_flow(self):
        for doc, name in (
            (self.readme, "install_README.md"),
            (self.skill, "skills/SKILL.md"),
            (self.help, "static/help-content.html"),
            (self.root_readme, "README.md"),
            (self.deploy, "DEPLOY.md"),
        ):
            with self.subTest(doc=name):
                self.assertIn("非 root", doc)
        for snippet in (
            "### 2.1 非 root 安装（免 sudo）",
            "bash install.sh",
            "不要加 `sudo`",
            "systemctl --user",
            "loginctl enable-linger",
            "$HOME/DeepFlow-dashboard",
            "### 7.6 非 root 安装的升级 / 回滚 / 卸载",
        ):
            with self.subTest(snippet=snippet):
                self.assertIn(snippet, self.readme)
        self.assertIn("非 root 安装（0.346）", self.help)
        self.assertIn("非 root（0.346）", self.skill)
        self.assertIn("0.346", self.root_readme)
        self.assertIn("0.346", self.deploy)


if __name__ == "__main__":
    unittest.main()
