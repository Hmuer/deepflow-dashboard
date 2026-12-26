# DeepFlow Dashboard — 服务器部署记录

> 2026-12-21 部署：**后续修改以服务器上的版本为准**（本地工作区只是当时的镜像）。

## 服务器

- SSH：`ssh root@ls-lh.cn -p 61209`
- 系统：Ubuntu 22.04.5 LTS，Python 3.10.12（`/usr/bin/python3`）
- 部署目录：`/opt/DeepFlow-dashboard`
  - `server.py`
  - `static/index.html`、`static/style.css`、`static/app.js`、`static/deepflow-logo.svg`、`static/deepflow-logo-light.svg`
  - `environments.json`（2 个环境：DeepFlow Demo / cloud，权限 600）
  - `settings.json`（当前阈值，err_ratio = 5.0）
  - `README.md`

## 运行

- systemd 服务：`deepflow-dashboard.service`（已 enable，开机自启）
  - 单元文件：`/etc/systemd/system/deepflow-dashboard.service`
  - `WorkingDirectory=/opt/DeepFlow-dashboard`
  - `ExecStart=/usr/bin/python3 /opt/DeepFlow-dashboard/server.py`
  - `Environment=PORT=18573`、`Environment=TZ=Asia/Shanghai`、`Environment=PYTHONUNBUFFERED=1`
  - `Restart=always`，`RestartSec=3`
- 监听：`127.0.0.1:18573`（仅本机；外网访问需 SSH 隧道或反向代理）
  - 隧道：`ssh -L 18573:127.0.0.1:18573 -p 61209 root@ls-lh.cn`
  - 浏览器：`http://127.0.0.1:18573/`

## 常用命令

```bash
systemctl status deepflow-dashboard --no-pager
systemctl restart deepflow-dashboard
journalctl -u deepflow-dashboard -n 50 --no-pager
journalctl -u deepflow-dashboard -f
ss -ltnp | grep 18573
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:18573/
curl -s 'http://127.0.0.1:18573/api/overview?minutes=15&env=b6e28087' | head -c 200
```

## 修改流程

1. 直接改 `/opt/DeepFlow-dashboard` 下的文件（server.py / static/*）。
2. `python3 -m py_compile /opt/DeepFlow-dashboard/server.py`（如改了 Python）。
3. `systemctl restart deepflow-dashboard`，然后 `journalctl -u deepflow-dashboard -n 20` 与 curl 验证。
4. 注意：`server.py` 改后必须 restart；改 `static/*` 只需刷新页面（`Cache-Control: no-store`）。

备注：远程一次 `/api/overview?minutes=15&env=b6e28087` 约 6–7 秒（首次含登录更久），属服务器到 DeepFlow 的网络耗时。
