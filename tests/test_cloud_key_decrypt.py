"""Cloud platform key decryption tests (pure Python, no third-party packages)."""

import base64
import hashlib
import os
import shutil
import sys
import tempfile
import unittest


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

# server.py 在 import 时会创建 inspection_runs/ 并按需生成 environments.json，
# 测试统一指向临时数据目录，避免写入仓库或覆盖真实配置。
_TEST_DATA_DIR = tempfile.mkdtemp(prefix="df-cloud-key-test-")
os.environ["DF_DATA_DIR"] = _TEST_DATA_DIR
import server  # noqa: E402


# 用独立的 AES 实现（cryptography）按 Go 控制器 DecryptSecretKey 的算法生成：
#   key = md5(ca_bytes).hexdigest().encode("ascii")
#   AES-256-CBC(key, iv=key[:16]) + PKCS#7，标准 Base64。
CA = (
    "-----BEGIN CERTIFICATE-----\n"
    "MIIBfakeCAForDeepFlowDashboardCloudKeyVector\n"
    "-----END CERTIFICATE-----\n"
)
CA_BYTES = CA.encode("utf-8")
PLAIN_TEXT = '{"cloud":"aliyun","access_key_id":"LTAI5tTESTONLY","secret_key":"sk-Test-Only-123456"}'
CIPHER_TEXT = (
    "vzXgwK794yxFMmaJ+EhvWB5PjJ7tIeqMyvFY2J/iTVIt4gXKl8ATANHKtg6x2hKgj17UrFLUGKvbSrAcxvWSd8JEBmNqXcKt7icoBOu7b74HUgvuhASAaqa+I6tmPs6A"
)
PLAIN_BINARY = bytes.fromhex("00010203fffe80414243")
CIPHER_BINARY = "H41r7IuX15TOsNys4VJpuA=="


class CloudKeyDecryptTests(unittest.TestCase):
    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(_TEST_DATA_DIR, ignore_errors=True)

    def test_nist_aes256_vector(self):
        self.assertEqual(server._paes_self_test(), {
            "ok": True, "vector": "FIPS-197 C.3 AES-256",
        })

    def test_known_ca_and_ciphertext(self):
        out = server._opt_key_decrypt({"ciphertext": CIPHER_TEXT, "ca_content": CA})
        self.assertTrue(out["ok"])
        self.assertEqual(out["plaintext"], PLAIN_TEXT)
        self.assertTrue(out["utf8"])
        self.assertEqual(out["byte_length"], len(PLAIN_TEXT.encode("utf-8")))
        self.assertEqual(out["key_source"], "provided_ca_text")
        self.assertEqual(out["key_source_label"], "粘贴的 CA 文本")

    def test_uploaded_ca_data_url(self):
        data_url = "data:application/x-x509-ca-cert;base64," + base64.b64encode(CA_BYTES).decode("ascii")
        out = server._opt_key_decrypt({"ciphertext": CIPHER_TEXT, "ca_b64": data_url})
        self.assertEqual(out["plaintext"], PLAIN_TEXT)
        self.assertEqual(out["key_source"], "uploaded_ca_file")
        self.assertEqual(out["key_source_label"], "上传的 ca.crt")

    def test_ciphertext_whitespace_and_quotes_are_tolerated(self):
        wrapped = '  "' + CIPHER_TEXT[:24] + "\n  " + CIPHER_TEXT[24:60] + "\t" + CIPHER_TEXT[60:] + '"  '
        out = server._opt_key_decrypt({"ciphertext": wrapped, "ca_content": CA})
        self.assertEqual(out["plaintext"], PLAIN_TEXT)

    def test_wrong_ca_reports_padding_mismatch(self):
        with self.assertRaises(server.ApiError) as ctx:
            server._opt_key_decrypt({"ciphertext": CIPHER_TEXT, "ca_content": CA.rstrip("\n")})
        self.assertIn("ca.crt", str(ctx.exception))
        self.assertIn("填充", str(ctx.exception))

    def test_invalid_base64_and_length_have_specific_errors(self):
        with self.assertRaises(server.ApiError) as ctx:
            server._opt_key_decrypt({"ciphertext": "not*base64", "ca_content": CA})
        self.assertIn("Base64", str(ctx.exception))
        with self.assertRaises(server.ApiError) as ctx:
            server._opt_key_decrypt({"ciphertext": "c2hvcnQ=", "ca_content": CA})
        self.assertIn("16 字节", str(ctx.exception))

    def test_non_utf8_plaintext_returns_base64(self):
        out = server._opt_key_decrypt({"ciphertext": CIPHER_BINARY, "ca_content": CA})
        self.assertFalse(out["utf8"])
        self.assertEqual(out["byte_length"], len(PLAIN_BINARY))
        self.assertEqual(base64.b64decode(out["plaintext_b64"]), PLAIN_BINARY)
        self.assertEqual(out["plaintext"], PLAIN_BINARY.decode("utf-8", "replace"))

    def test_default_ca_path_and_info(self):
        fd, path = tempfile.mkstemp(prefix="df-ca-", suffix=".crt")
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(CA_BYTES)
            old = server._OPT_CLOUD_CA_PATH
            server._OPT_CLOUD_CA_PATH = path
            try:
                info = server._opt_key_info()
                self.assertTrue(info["available"])
                self.assertEqual(info["size"], len(CA_BYTES))
                self.assertTrue(info["self_test"]["ok"])
                out = server._opt_key_decrypt({"ciphertext": CIPHER_TEXT})
                self.assertEqual(out["plaintext"], PLAIN_TEXT)
                self.assertEqual(out["key_source"], "default_ca_file")
                self.assertEqual(out["key_source_label"], "平台默认 CA 文件")
            finally:
                server._OPT_CLOUD_CA_PATH = old
        finally:
            os.unlink(path)

    def test_probe_helpers_round_trip(self):
        key = hashlib.md5(CA_BYTES).hexdigest().encode("ascii")
        cipher = server._probe_aes_encrypt_b64("中文 secret", key)
        self.assertEqual(server._probe_aes_decrypt_b64(cipher, key), "中文 secret")
        wrapped = cipher[:8] + "\n" + cipher[8:]
        self.assertEqual(server._probe_aes_decrypt_b64(wrapped, key), "中文 secret")

    def test_page_has_self_test_and_clears_sensitive_result(self):
        with open(os.path.join(ROOT, "static", "ops-tools.html"), "r", encoding="utf-8") as fh:
            html = fh.read()
        with open(os.path.join(ROOT, "static", "ops-tools.js"), "r", encoding="utf-8") as fh:
            html += "\n" + fh.read()
        with open(os.path.join(ROOT, "static", "ops-tools.css"), "r", encoding="utf-8") as fh:
            html += "\n" + fh.read()
        for snippet in (
            'id="keyAlgoInfo"', 'id="keyResultMeta"', 'id="keyCopyBtn"',
            'id="keyResultEmpty"', "key-layout", "CA 文件在哪里？",
            "AES-256 算法自检通过", "clearKeyResult();", "clearKeyAll",
            'window.addEventListener("pagehide"', "原始明文不是合法 UTF-8",
            "key_source_label", "浏览器会把 CRLF 归一为 LF",
            "kubectl get pods -A | grep -i deepflow-server",
            "kube-root-ca.crt", "docker inspect",
            "/run/secrets/kubernetes.io/serviceaccount/ca.crt",
        ):
            with self.subTest(snippet=snippet):
                self.assertIn(snippet, html)
        help_path = os.path.join(ROOT, "static", "help-content.html")
        with open(help_path, "r", encoding="utf-8") as fh:
            help_html = fh.read()
        for snippet in (
            "CA 文件从哪里找", "kubectl get pods -A | grep -i deepflow-server",
            "kube-root-ca.crt",
        ):
            with self.subTest(help_snippet=snippet):
                self.assertIn(snippet, help_html)


if __name__ == "__main__":
    unittest.main(verbosity=2)
