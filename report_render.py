# -*- coding: utf-8 -*-
"""把平台使用统计的数据用 Pillow 画成一张 PNG（服务端已安装 Pillow 与 Noto CJK 字体）。"""
import io
import html
import time

# Pillow 只在旧版 PNG 渲染函数里懒加载（HTML 报表不需要）

W = 1600
M = 36
BG = (5, 8, 12)
PANEL = (10, 17, 23)
TEXT = (219, 228, 238)
MUTED = (132, 148, 168)
DIM = (85, 99, 118)
ACCENT = (124, 196, 255)
GREEN = (111, 227, 154)
RED = (255, 100, 112)
LINE = (27, 40, 51)
LINE2 = (42, 58, 75)
TRACK = (20, 30, 40)

_REG = "/usr/share/fonts/truetype/noto-cjk/NotoSansCJKsc-Regular.otf"
_BOLD = "/usr/share/fonts/truetype/noto-cjk/NotoSansCJKsc-Bold.otf"
_cache = {}


def _f(size, bold=False):
    from PIL import ImageFont
    key = (size, bold)
    if key not in _cache:
        try:
            _cache[key] = ImageFont.truetype(_BOLD if bold else _REG, size)
        except Exception:
            _cache[key] = ImageFont.load_default()
    return _cache[key]


def _fmt(n):
    try:
        v = float(n)
        if v == int(v):
            return f"{int(v):,}"
        return f"{v:,.1f}"
    except Exception:
        return "--"


def _cmp_text(cur, prev):
    try:
        if cur is None or prev is None:
            return "较上期 —", DIM
        c = float(cur or 0)
        p = float(prev)
    except Exception:
        return "较上期 —", DIM
    if p == 0:
        if c > 0:
            return "较上期 新增", GREEN
        return "0.0% 较上期", DIM
    pct = (c - p) / p * 100.0
    if abs(pct) < 0.05:
        return "0.0% 较上期", DIM
    return ("▲ " if pct > 0 else "▼ ") + f"{abs(pct):.1f}% 较上期", (GREEN if pct > 0 else RED)


def _api_func_text(a):
    """报表中的功能列：服务 · 接口用途；旧响应缺字段时退回 label，不编造。"""
    svc = str(a.get("service") or "").strip()
    fn = str(a.get("function") or a.get("label") or "").strip()
    if svc and fn:
        return f"{svc} · {fn}"
    return svc or fn or "其他接口"


def render_operations_png(d):
    from PIL import Image, ImageDraw
    img = Image.new("RGB", (W, 3000), BG)
    dr = ImageDraw.Draw(img)

    def tw(s, size=14, bold=False):
        return dr.textlength(str(s), font=_f(size, bold))

    def t(x, y, s, size=14, bold=False, fill=TEXT):
        dr.text((x, y), str(s), font=_f(size, bold), fill=fill)

    def trunc(s, maxw, size=14, bold=False):
        s = str(s)
        if tw(s, size, bold) <= maxw:
            return s
        while len(s) > 1 and tw(s + "…", size, bold) > maxw:
            s = s[:-1]
        return s + "…"

    def right(x, y, s, size=14, bold=False, fill=TEXT):
        t(x - tw(s, size, bold), y, s, size, bold, fill)

    def card(x, y, w, h):
        dr.rectangle([x, y, x + w, y + h], fill=PANEL, outline=LINE)

    def title(x, y, s, size=17):
        dr.rectangle([x, y + 6, x + 6, y + 12], fill=ACCENT)
        t(x + 10, y, s, size, True, TEXT)

    # ----------------------------------------------------------- header
    y = 28
    t(M, y, "DeepFlow · 平台使用统计", 34, True, TEXT)
    meta = "生成于 " + time.strftime("%Y-%m-%d %H:%M:%S", time.localtime((d.get("generated_at") or 0) / 1000))
    right(W - M, y + 16, meta, 14, False, DIM)
    y += 54
    envname = (d.get("environment") or {}).get("name") or ""
    t(M, y, f"环境：{envname} · 最近 {d.get('range_minutes', 0)} 分钟", 15, False, MUTED)
    y += 30

    # ----------------------------------------------------------- KPI row
    s = d.get("summary") or {}
    p = d.get("prev") or {}
    defs = [("api_calls", "API 调用次数"), ("active_users", "活跃用户"), ("teams", "活跃团队"),
            ("new_users", "新增用户"), ("new_teams", "新增团队"), ("modules_used", "使用模块")]
    gap = 10
    cw = (W - 2 * M - 5 * gap) // 6
    ch = 98
    for i, (k, lab) in enumerate(defs):
        x = M + i * (cw + gap)
        card(x, y, cw, ch)
        t(x + 14, y + 12, lab, 14, False, DIM)
        val = f"{int(s.get(k) or 0)} / {len(d.get('modules') or [])}" if k == "modules_used" else _fmt(s.get(k))
        t(x + 14, y + 30, val, 28, True, TEXT)
        ct, cc = _cmp_text(s.get(k), p.get(k))
        t(x + 14, y + 72, ct, 13, False, cc)
    y += ch + 16

    # ----------------------------------------------------------- top grid
    cg = 16
    hw = (W - 2 * M - cg) // 2
    lx, rx = M, M + hw + cg
    teams = d.get("teams") or []
    users = d.get("users") or []
    mods = d.get("modules") or []
    lh = 96 + max(len(teams), len(users), 1) * 24 + 14
    rh = 96 + max(len(mods), 1) * 22 + 14
    h = max(lh, rh)
    card(lx, y, hw, h)
    title(lx + 14, y + 12, "用户活跃度")
    t(lx + 24, y + 42, "团队 / 用户活跃次数 · Sum(metrics.count)", 12, False, DIM)
    half = (hw - 40) // 2
    t(lx + 24, y + 66, "团队", 14, True, TEXT)
    t(lx + 24 + half, y + 66, "用户", 14, True, TEXT)
    for i in range(max(len(teams), len(users))):
        ry = y + 94 + i * 24
        if i < len(teams):
            t(lx + 24, ry, trunc(teams[i].get("name"), half - 70, 13), 13, False, TEXT)
            right(lx + 24 + half - 8, ry, _fmt(teams[i].get("count")), 13, False, ACCENT)
        if i < len(users):
            t(lx + 24 + half, ry, trunc(users[i].get("name"), half - 70, 13), 13, False, TEXT)
            right(lx + 24 + 2 * half - 8, ry, _fmt(users[i].get("count")), 13, False, ACCENT)

    card(rx, y, hw, h)
    title(rx + 14, y + 12, "功能使用情况")
    t(rx + 24, y + 42, "按来源页面归类（可重叠）", 12, False, DIM)
    mx = max([m.get("count") or 0 for m in mods] or [1]) or 1
    for i, m in enumerate(mods):
        ry = y + 68 + i * 22
        t(rx + 24, ry, m.get("name") or "", 13, False, TEXT)
        bx = rx + 24 + 120
        bw = hw - 24 - 78 - (bx - rx)
        dr.rectangle([bx + 2, ry + 8, bx + 2 + bw, ry + 16], fill=TRACK)
        cnt = m.get("count") or 0
        if cnt > 0:
            dr.rectangle([bx + 2, ry + 8, bx + 2 + int(bw * cnt / mx), ry + 16], fill=ACCENT)
        right(rx + hw - 24, ry, _fmt(cnt), 13, False, ACCENT)
    y += h + 16

    # ----------------------------------------------------------- API top
    apis = d.get("apis") or []
    ah = 108 + len(apis) * 24 + 12
    card(M, y, W - 2 * M, ah)
    title(M + 14, y + 12, "API 调用 Top")
    t(M + 24, y + 42, "按 功能 × 数据表 × API 组合 Top20", 12, False, DIM)
    api_errs = []
    if d.get("api_total_error"):
        api_errs.append("全量 API 调用总数查询失败")
    if d.get("api_error"):
        api_errs.append("API 调用明细查询失败")
    if api_errs:
        t(M + 24, y + 60, "✗ " + "；".join(api_errs) + "，不能当作 0 或无调用", 11, False, RED)
    else:
        t(M + 24, y + 60, "功能按服务与接口路径归类；数据表取 tag.db / tag.table，未上报不代表未访问；请求体不入指标", 11, False, DIM)
    t(M + 24, y + 84, "#", 12, False, DIM)
    t(M + 62, y + 84, "功能（服务 · 接口用途）", 12, False, DIM)
    t(M + 450, y + 84, "数据表（tag.db / tag.table）", 12, False, DIM)
    t(M + 770, y + 84, "API（method · path）", 12, False, DIM)
    right(W - M - 96, y + 84, "调用次数", 12, False, DIM)
    right(W - M - 24, y + 84, "占比", 12, False, DIM)
    for i, a in enumerate(apis):
        ry = y + 108 + i * 24
        tbl = a.get("table_label") or "未上报"
        api = ((str(a.get("method")) + " ") if a.get("method") else "") + (a.get("display_url") or a.get("url") or "-")
        share = a.get("share")
        t(M + 24, ry, str(i + 1), 12, False, DIM)
        t(M + 62, ry, trunc(_api_func_text(a), 376, 13), 13, False, TEXT)
        t(M + 450, ry, trunc(tbl, 304, 13), 13, False, (DIM if tbl == "未上报" else TEXT))
        t(M + 770, ry, trunc(api, 648, 13), 13, False, TEXT)
        right(W - M - 96, ry, _fmt(a.get("count")), 13, False, ACCENT)
        right(W - M - 24, ry, (f"{float(share) * 100:.2f}%" if share is not None else "--"), 12, False, DIM)
    y += ah + 16

    t(M, y, "DeepFlow · 平台使用统计 · 数据源 deepflow_admin（apientry / deepflow_*_active / exporter / queue）", 12, False, DIM)
    y += 32

    img = img.crop((0, 0, W, min(3000, y + M)))
    out = io.BytesIO()
    img.save(out, format="PNG")
    return out.getvalue()


def render_operations_html(d):
    import html as H
    def esc(x): return H.escape(str(x if x is not None else ""))
    def fmt(n):
        try:
            v = float(n)
            return f"{int(v):,}" if v == int(v) else f"{v:,.1f}"
        except Exception:
            return "--"
    def cmp(cur, prev):
        try:
            if cur is None or prev is None:
                return "较上期 —", "#6b7a8c"
            c = float(cur or 0)
            p = float(prev)
        except Exception:
            return "较上期 —", "#6b7a8c"
        if p == 0:
            return ("较上期 新增", "#1d8f4a") if c > 0 else ("0.0% 较上期", "#6b7a8c")
        pct = (c - p) / p * 100
        if abs(pct) < 0.05: return "0.0% 较上期", "#6b7a8c"
        return (("▲ " if pct > 0 else "▼ ") + f"{abs(pct):.1f}% 较上期"), ("#1d8f4a" if pct > 0 else "#c62828")
    s = d.get("summary") or {}; p = d.get("prev") or {}
    env = (d.get("environment") or {}).get("name") or ""
    at = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime((d.get("generated_at") or 0) / 1000))
    h = []
    h.append('<div style="font-family:Arial,Helvetica,\'Microsoft YaHei\',sans-serif;background:#f2f5f8;padding:20px;">')
    h.append('<div style="max-width:980px;margin:0 auto;background:#ffffff;border:1px solid #d9e1ea;padding:22px 26px;">')
    h.append('<div style="font-size:22px;font-weight:700;color:#16283a;">DeepFlow · 平台使用统计</div>')
    h.append('<div style="font-size:12px;color:#6b7a8c;margin-top:4px;">环境：%s · 最近 %s 分钟 · 生成于 %s</div>' % (esc(env), esc(d.get("range_minutes", 0)), esc(at)))
    # KPI
    defs = [("api_calls", "API 调用次数"), ("active_users", "活跃用户"), ("teams", "活跃团队"), ("new_users", "新增用户"), ("new_teams", "新增团队"), ("modules_used", "使用模块")]
    h.append('<table style="width:100%;border-collapse:collapse;margin-top:14px;"><tr>')
    for k, lab in defs:
        val = ("%s / %s" % (int(s.get(k) or 0), len(d.get("modules") or []))) if k == "modules_used" else fmt(s.get(k))
        ct, cc = cmp(s.get(k), p.get(k))
        h.append('<td style="width:16.6%%;border:1px solid #d9e1ea;padding:8px 10px;vertical-align:top;"><div style="font-size:11px;color:#6b7a8c;">%s</div><div style="font-size:22px;font-weight:700;color:#16283a;">%s</div><div style="font-size:11px;color:%s;">%s</div></td>' % (esc(lab), esc(val), cc, esc(ct)))
    h.append('</tr></table>')
    # 用户活跃度 + 功能使用
    h.append('<table style="width:100%;border-collapse:collapse;margin-top:16px;"><tr><td style="width:50%;vertical-align:top;padding:8px 10px 8px 0;">')
    h.append('<div style="font-size:14px;font-weight:700;color:#16283a;border-left:4px solid #2f7fd1;padding-left:8px;">用户活跃度</div>')
    h.append('<div style="font-size:11px;color:#6b7a8c;margin:4px 0 6px 12px;">活跃次数来自 active 表；功能 / API 次数来自 apientry</div>')
    teams = d.get("teams") or []; users = d.get("users") or []
    def _act_table(title, rows):
        out = ['<div style="font-size:12px;color:#16283a;font-weight:700;margin:6px 0 2px 4px;">%s</div>' % esc(title)]
        out.append('<table style="width:100%;border-collapse:collapse;font-size:12px;">')
        out.append('<tr><td style="color:#6b7a8c;padding:2px 4px;">名称</td><td style="color:#6b7a8c;padding:2px 4px;text-align:right;">活跃</td><td style="color:#6b7a8c;padding:2px 4px;text-align:right;">功能</td><td style="color:#6b7a8c;padding:2px 4px;text-align:right;">API</td></tr>')
        for x in rows:
            out.append('<tr><td style="border-top:1px solid #eef2f6;padding:2px 4px;">%s</td><td style="border-top:1px solid #eef2f6;padding:2px 4px;text-align:right;color:#2f7fd1;">%s</td><td style="border-top:1px solid #eef2f6;padding:2px 4px;text-align:right;color:#2f7fd1;">%s</td><td style="border-top:1px solid #eef2f6;padding:2px 4px;text-align:right;color:#2f7fd1;">%s</td></tr>' % (esc(x.get("name", "")), esc(fmt(x.get("count"))), esc(fmt(x.get("function_count"))), esc(fmt(x.get("api_calls")))))
        if not rows:
            out.append('<tr><td colspan="4" style="border-top:1px solid #eef2f6;padding:2px 4px;color:#6b7a8c;">暂无数据</td></tr>')
        out.append('</table>')
        return "".join(out)
    h.append(_act_table("团队", teams))
    h.append(_act_table("用户", users))
    h.append('</td><td style="width:50%;vertical-align:top;padding:8px 0 8px 10px;">')
    h.append('<div style="font-size:14px;font-weight:700;color:#16283a;border-left:4px solid #2f7fd1;padding-left:8px;">功能使用情况</div>')
    h.append('<div style="font-size:11px;color:#6b7a8c;margin:4px 0 6px 12px;">按来源页面归类（可重叠）</div>')
    mods = d.get("modules") or []
    mx = max([m.get("count") or 0 for m in mods] or [1]) or 1
    h.append('<table style="width:100%;border-collapse:collapse;font-size:12px;">')
    for m in mods:
        cnt = m.get("count") or 0
        w = int(cnt / mx * 100) if cnt else 0
        h.append('<tr><td style="padding:1px 4px;white-space:nowrap;">%s</td><td style="padding:1px 4px;width:55%%;"><div style="background:#e8eef5;height:8px;"><div style="background:#2f7fd1;height:8px;width:%d%%;"></div></div></td><td style="padding:1px 4px;text-align:right;color:#2f7fd1;">%s</td></tr>' % (esc(m.get("name", "")), w, esc(fmt(cnt))))
    h.append('</table></td></tr></table>')
    # API Top
    h.append('<div style="font-size:14px;font-weight:700;color:#16283a;border-left:4px solid #2f7fd1;padding-left:8px;margin-top:12px;">API 调用 Top</div>')
    h.append('<div style="font-size:11px;color:#6b7a8c;margin:4px 0 4px 12px;">按 用户 × 功能 × 数据表 × API 组合取 Top20。功能按服务与接口路径归类；数据表取 tag.db / tag.table，未上报不代表未访问；请求体不入指标。</div>')
    if d.get("api_total_error"):
        h.append(f'<div style="font-size:11px;color:#c62828;margin:4px 0 4px 12px;">✗ 全量 API 调用总数查询失败：{esc(d.get("api_total_error"))}；KPI 显示 --，不能当作 0。</div>')
    if d.get("api_error"):
        h.append(f'<div style="font-size:11px;color:#c62828;margin:4px 0 4px 12px;">✗ API 调用明细查询失败：{esc(d.get("api_error"))}；不能当作无调用记录。</div>')
    h.append('<table style="width:100%;border-collapse:collapse;font-size:12px;"><tr><td style="width:28px;color:#6b7a8c;">#</td><td style="width:12%;color:#6b7a8c;">用户</td><td style="width:20%;color:#6b7a8c;">功能（服务 · 接口用途）</td><td style="width:17%;color:#6b7a8c;">数据表（tag.db / tag.table）</td><td style="color:#6b7a8c;">API（method · path）</td><td style="color:#6b7a8c;text-align:right;">调用次数</td><td style="color:#6b7a8c;text-align:right;">占比</td></tr>')
    for i, a in enumerate((d.get("apis") or [])):
        tbl = a.get("table_label") or "未上报"
        api = ((str(a.get("method")) + " ") if a.get("method") else "") + (a.get("display_url") or a.get("url") or "-")
        user = a.get("user") or "-"
        if user == "-":
            user = "未识别"
        share = a.get("share")
        h.append('<tr><td style="border-top:1px solid #eef2f6;padding:2px 4px;color:#6b7a8c;">%d</td><td style="border-top:1px solid #eef2f6;padding:2px 4px;word-break:break-all;">%s</td><td style="border-top:1px solid #eef2f6;padding:2px 4px;word-break:break-all;">%s</td><td style="border-top:1px solid #eef2f6;padding:2px 4px;word-break:break-all;">%s</td><td style="border-top:1px solid #eef2f6;padding:2px 4px;word-break:break-all;color:#4a5a6a;">%s</td><td style="border-top:1px solid #eef2f6;padding:2px 4px;text-align:right;color:#2f7fd1;">%s</td><td style="border-top:1px solid #eef2f6;padding:2px 4px;text-align:right;color:#6b7a8c;">%s</td></tr>' % (i + 1, esc(user), esc(_api_func_text(a)), esc(tbl), esc(api), esc(fmt(a.get("count", 0))), esc(("%.1f%%" % (float(share) * 100)) if share is not None else "--")))
    h.append('</table>')
    if not (d.get("apis") or []):
        h.append('<div style="font-size:11px;color:#6b7a8c;margin:4px 0 0 12px;">%s</div>' % ("API 调用明细查询失败" if d.get("api_error") else "窗口内暂无 apientry 调用记录"))
    # 数据输出监控：数据搜索（API / MCP）、导出（OTel / Prometheus / Kafka）
    ex = d.get("exports") or {}
    def epct(v):
        return "未上报" if v is None else ("%.2f%%" % (float(v) * 100))
    def erate(v):
        try:
            return "%.2f" % float(v or 0)
        except Exception:
            return "--"

    # ---- 数据搜索输出（API / MCP）
    search = ex.get("search") if isinstance(ex.get("search"), dict) else {}
    s_items = {}
    for it in (search.get("items") or []):
        if isinstance(it, dict) and it.get("key"):
            s_items[it["key"]] = it
    s_failed = search.get("query_failed")
    if s_failed is None:
        s_failed = any(str(e).startswith("数据搜索 API 调用统计查询失败") for e in (search.get("errors") or []))
    s_missing = not s_items and not s_failed
    h.append('<div style="font-size:14px;font-weight:700;color:#16283a;border-left:4px solid #2f7fd1;padding-left:8px;margin-top:16px;">数据输出监控</div>')
    h.append('<div style="font-size:11px;color:#6b7a8c;margin:4px 0 4px 12px;">数据搜索输出（API / MCP）与导出输出（Exporter）；固定展示，无记录不显示 0，查询失败单独提示。</div>')
    h.append('<div style="font-size:12px;font-weight:700;color:#4a5a6a;margin:10px 0 4px 4px;">数据搜索输出 · API / MCP（MCP 走 API 访问通道，不是 exporter）</div>')
    h.append('<table style="width:100%;border-collapse:collapse;"><tr>')
    for key, label, hint in [
        ("sql_api", "SQL API", "/v1/query"),
        ("promql_api", "PromQL API", "/prom/api/"),
        ("trace_completion_api", "Trace Completion API", "tracing-completion"),
        ("mcp_server", "MCP Server", "app_name=mcp 或 host 含 mcp"),
    ]:
        it = s_items.get(key)
        if s_failed:
            val, val_color = "查询失败", "#c62828"
            note = "查询失败，不能当作无调用记录或 0"
        elif not it:
            val, val_color = ("统计未返回" if s_missing else "统计缺项"), "#6b7a8c"
            note = "响应未提供该项统计，不能当作无调用记录"
        elif not it.get("has_data"):
            val, val_color = "无调用记录", "#6b7a8c"
            note = "窗口内无匹配调用，不能当作 0"
        elif it.get("count") is None:
            val, val_color = "统计缺失", "#6b7a8c"
            note = "调用次数缺失，不能当作 0"
        else:
            val, val_color = f"{fmt(it.get('count'))} 次调用", "#16283a"
            note = f"命中 {fmt(it.get('urls') or 0)} 个 URL"
        note += f" · 识别：{hint}"
        if key == "mcp_server":
            note += " · 走 API，不是 exporter"
        h.append(f'<td style="width:25%;border:1px solid #d9e1ea;padding:8px 10px;vertical-align:top;"><div style="font-size:11px;color:#6b7a8c;">{esc(label)}</div><div style="font-size:20px;font-weight:700;color:{val_color};">{esc(val)}</div><div style="font-size:11px;color:#6b7a8c;">{esc(note)}</div></td>')
    h.append('</tr></table>')
    for e in (search.get("errors") or []):
        h.append(f'<div style="font-size:11px;color:#c62828;margin:6px 0 0 4px;">✗ {esc(e)}</div>')
    if s_failed and not (search.get("errors") or []):
        h.append('<div style="font-size:11px;color:#c62828;margin:6px 0 0 4px;">✗ 数据搜索 API 调用统计查询失败</div>')
    for w in (search.get("warnings") or []):
        h.append(f'<div style="font-size:11px;color:#6b7a8c;margin:3px 0 0 4px;">· {esc(w)}</div>')
    if s_missing:
        h.append('<div style="font-size:11px;color:#6b7a8c;margin:3px 0 0 4px;">· 旧版后端或当前响应未提供数据搜索统计；四类入口固定展示为「统计未返回」，不能当作无调用记录。</div>')

    # ---- 导出输出（Exporter）
    h.append('<div style="font-size:12px;font-weight:700;color:#4a5a6a;margin:12px 0 4px 4px;">导出输出 · Exporter（deepflow_server_ingester_exporter / queue）</div>')
    h.append('<div style="font-size:11px;color:#6b7a8c;margin:0 0 4px 4px;">速率单位按协议区分：OpenTelemetry Span/秒、Prometheus Remote Write 样本/秒、Kafka 消息/秒；批次失败率 = 失败批次 ÷（成功批次 + 失败批次）。</div>')
    proto_defs = [
        ("otlp", "OpenTelemetry Exporter", "Span/秒"),
        ("prometheus", "Prometheus Remote Write", "样本/秒"),
        ("kafka", "Kafka Exporter", "消息/秒"),
    ]
    def eproto(v):
        s = str(v or "").strip().lower().replace("-", "_").replace(" ", "_")
        if s in ("opentelemetry", "open_telemetry", "otel"):
            return "otlp"
        if s == "promethues":
            return "prometheus"
        return s
    protos_raw = ex.get("protocols") or []
    by_proto = {}
    for pp in protos_raw:
        if isinstance(pp, dict):
            by_proto[eproto(pp.get("protocol"))] = pp
    fixed_keys = {k for k, _, _ in proto_defs}
    defs = [(k, label, unit, by_proto.get(k)) for k, label, unit in proto_defs]
    defs += [(k, pp.get("label") or k, pp.get("unit") or "", pp) for k, pp in by_proto.items() if k not in fixed_keys]
    ex_failed = ex.get("exporter_query_failed")
    if ex_failed is None:
        ex_failed = any(str(e).startswith("exporter 指标查询失败") for e in (ex.get("errors") or []))
    w = 100.0 / max(1, len(defs))
    h.append('<table style="width:100%;border-collapse:collapse;"><tr>')
    for key, label, unit, pp in defs:
        otel = key == "otlp"
        if not pp:
            if ex_failed:
                val, val_color, sub = "查询失败", "#c62828", "指标查询失败，不能当作无上报或 0"
            else:
                val, val_color, sub = "未接入监控", "#6b7a8c", "当前响应未返回该协议统计，不能当作 0"
            sub += f" · 单位：{unit}"
        elif pp.get("has_data"):
            val_color = "#16283a"
            val = f"{erate(pp.get('sent_per_second'))} {unit}"
            bf = "无发送批次" if pp.get("no_batches") else ("未上报" if pp.get("batch_fail_unavailable") else epct(pp.get("batch_fail_rate")))
            drop = (f"失败事件 {fmt(pp.get('dropped'))} 次（非 Span 数，不计算丢弃率）" if otel
                    else f"丢弃 {erate(pp.get('dropped_per_second'))}/s")
            sub = (f"{drop} · 批次失败率 {bf} · 配置 {fmt(pp.get('configs') or 0)} 个 · "
                   f"上报 {fmt(pp.get('reports') or 0)} 次{'（有缺报）' if pp.get('low_reports') else ''}")
        else:
            if ex_failed:
                val, val_color, sub = "查询失败", "#c62828", f"指标查询失败，不能当作无上报或 0 · 单位：{unit}"
            else:
                val, val_color, sub = "无上报", "#6b7a8c", f"未接入监控或窗口内无上报记录，不能当作 0 · 单位：{unit}"
        h.append(f'<td style="width:{w:.2f}%;border:1px solid #d9e1ea;padding:8px 10px;vertical-align:top;"><div style="font-size:11px;color:#6b7a8c;">{esc(label)}</div><div style="font-size:20px;font-weight:700;color:{val_color};">{esc(val)}</div><div style="font-size:11px;color:#6b7a8c;">{esc(sub)}</div></td>')
    h.append('</tr></table>')
    qs = ex.get("queues") or []
    if ex.get("queue_query_failed") and not qs:
        h.append('<div style="font-size:12px;font-weight:700;color:#c62828;margin:10px 0 2px 4px;">导出队列（deepflow_server_ingester_queue）：查询失败，不能当作无队列积压或 0（见下方错误）。</div>')
    if qs:
        q_over = sum(float(q.get("overwritten") or 0) for q in qs)
        q_peak = max([float(q.get("peak_pending") or 0) for q in qs] or [0])
        h.append('<div style="font-size:12px;font-weight:700;color:#4a5a6a;margin:10px 0 2px 4px;">导出队列（deepflow_server_ingester_queue）</div>')
        h.append('<div style="font-size:11px;color:#6b7a8c;margin:0 0 4px 4px;">overwritten 合计 %s，峰值 pending 最大 %s，共 %s 条队列</div>' % (
            esc(fmt(q_over)), esc(fmt(q_peak)), esc(fmt(len(qs)))))
        h.append('<table style="width:100%;border-collapse:collapse;font-size:12px;"><tr><td style="color:#6b7a8c;">节点</td><td style="color:#6b7a8c;">模块</td><td style="color:#6b7a8c;">队列下标</td><td style="color:#6b7a8c;text-align:right;">in</td><td style="color:#6b7a8c;text-align:right;">out</td><td style="color:#6b7a8c;text-align:right;">overwritten</td><td style="color:#6b7a8c;text-align:right;">峰值 pending</td></tr>')
        for q in qs[:20]:
            h.append('<tr><td style="border-top:1px solid #eef2f6;padding:2px 4px;word-break:break-all;">%s</td><td style="border-top:1px solid #eef2f6;padding:2px 4px;word-break:break-all;">%s</td><td style="border-top:1px solid #eef2f6;padding:2px 4px;">%s</td><td style="border-top:1px solid #eef2f6;padding:2px 4px;text-align:right;">%s</td><td style="border-top:1px solid #eef2f6;padding:2px 4px;text-align:right;">%s</td><td style="border-top:1px solid #eef2f6;padding:2px 4px;text-align:right;color:%s;">%s</td><td style="border-top:1px solid #eef2f6;padding:2px 4px;text-align:right;">%s</td></tr>' % (
                esc(q.get("host", "")), esc(q.get("module", "")), esc(q.get("queue_index", "")),
                esc(fmt(q.get("enqueued") or 0)), esc(fmt(q.get("dequeued") or 0)),
                "#c62828" if (q.get("overwritten") or 0) > 0 else "#2f7fd1", esc(fmt(q.get("overwritten") or 0)),
                esc(fmt(q.get("peak_pending") or 0))))
        h.append('</table>')
        if len(qs) > 20:
            h.append('<div style="font-size:11px;color:#8a97a6;margin:4px 0 0 4px;">仅列出前 20 条，共 %d 条队列。</div>' % len(qs))
    for e in (ex.get("errors") or []):
        h.append('<div style="font-size:11px;color:#c62828;margin:6px 0 0 4px;">✗ %s</div>' % esc(e))
    for w in (ex.get("warnings") or []):
        h.append('<div style="font-size:11px;color:#b45309;margin:3px 0 0 4px;">! %s</div>' % esc(w))
    exp_has = any(bool(p.get("has_data")) for p in (ex.get("protocols") or []) if isinstance(p, dict))
    if not exp_has and not qs and not ex.get("errors"):
        h.append('<div style="font-size:11px;color:#8a97a6;margin:4px 0 0 4px;">窗口内没有 exporter / 导出队列表上报记录；无记录不能当作 0，请确认导出配置 enabled、组织和时间范围。</div>')
    h.append('<div style="font-size:11px;color:#8a97a6;margin:6px 0 0 4px;">说明：速率 = 窗口内 Sum ÷ 窗口秒数；批次失败率 = 失败批次 ÷（成功批次 + 失败批次），分母为 0 时显示「无发送批次」。OpenTelemetry Exporter 当前版本不上报失败批次（drop_batch_count），批次失败率显示「未上报」；失败事件计数不是 Span 数，也不能与成功 Span 数计算丢弃率。队列 overwritten 与 drop_count 单位不同，不能相加。</div>')
    h.append('<div style="border-top:1px solid #d9e1ea;margin-top:18px;padding-top:8px;font-size:11px;color:#8a97a6;">DeepFlow · 平台使用统计 · 数据源 deepflow_admin（apientry / deepflow_*_active / exporter / queue）</div>')
    h.append('</div></div>')
    return "".join(h)


def render_probe_html(d):
    """链路主动拨测报告：独立 HTML（可下载 / 打印为 PDF），浅色背景便于邮件与打印。"""
    import html as H
    import time as _time
    def esc(x):
        return H.escape(str(x if x is not None else ""))
    def fmt(v, dgt=0):
        try:
            x = float(v)
            if dgt == 0 and x == int(x):
                return f"{int(x):,}"
            return f"{x:,.{dgt}f}"
        except Exception:
            return "--"
    def pct(v):
        return "--" if v is None else ("%.1f%%" % float(v))
    def lat(v):
        if v is None:
            return "--"
        try:
            x = float(v)
        except Exception:
            return "--"
        if x >= 1000:
            return "%.2f s" % (x / 1000.0)
        if x >= 10:
            return "%.1f ms" % x
        return "%.2f ms" % x
    def ts(v, with_date=True):
        try:
            x = int(v or 0)
        except Exception:
            return "--"
        if not x:
            return "--"
        return _time.strftime("%Y-%m-%d %H:%M:%S" if with_date else "%H:%M:%S", _time.localtime(x))
    def cert_info(t):
        if not t.get("cert_https"):
            return None
        ce = t.get("cert_expire")
        if ce is not None:
            try:
                ce = int(ce)
            except Exception:
                ce = None
        if ce:
            left = ce - int(_time.time())
            day = 86400
            if left < 0:
                sub = "已过期 %d 天" % max(1, (abs(left) + day - 1) // day)
            elif left < day:
                sub = "今天到期"
            else:
                sub = "剩余 %d 天" % ((left + day - 1) // day)
            return ("证书有效期", _time.strftime("%Y-%m-%d", _time.localtime(ce)), sub)
        if t.get("cert_error"):
            return ("证书有效期", "检测失败", str(t.get("cert_error"))[:120])
        return ("证书有效期", "待检测", "等待下一次 HTTPS 拨测")
    STATUS = {
        "normal": ("正常", "#1d8f4a"), "warning": ("需关注", "#b45309"),
        "critical": ("严重", "#c62828"), "nodata": ("无数据", "#6b7a8c"),
    }
    summary = d.get("summary") or {}
    tasks = d.get("tasks") or []
    env = (d.get("environment") or {})
    win = d.get("window") or {}
    generated = _time.strftime("%Y-%m-%d %H:%M:%S", _time.localtime((d.get("generated_at") or 0) / 1000))
    range_txt = "%s → %s" % (ts(win.get("start")), ts(win.get("end")))
    h = []
    h.append('<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">')
    h.append('<meta name="viewport" content="width=device-width,initial-scale=1">')
    h.append('<title>DeepFlow 链路主动拨测报告 · %s</title>' % esc(env.get("name") or ""))
    h.append("""<style>
*{box-sizing:border-box}
body{margin:0;background:#eef2f6;color:#16283a;font-family:-apple-system,BlinkMacSystemFont,"Segoe UI","Microsoft YaHei",Arial,sans-serif;font-size:13px;line-height:1.6}
.wrap{max-width:1120px;margin:0 auto;padding:20px 18px 32px}
.head{background:#0f2236;color:#e8f1fa;padding:20px 24px;border-left:5px solid #2f7fd1}
.head h1{margin:0;font-size:22px;letter-spacing:.02em}
.head .sub{margin-top:6px;color:#a9bfd4;font-size:12px}
.head .sub b{color:#e8f1fa;font-weight:600}
.kpis{display:flex;flex-wrap:wrap;gap:8px;margin:14px 0}
.kpi{flex:1 1 120px;min-width:120px;background:#fff;border:1px solid #d9e1ea;padding:10px 12px}
.kpi .k{font-size:11px;color:#6b7a8c}
.kpi .v{font-size:22px;font-weight:700;line-height:1.25;font-variant-numeric:tabular-nums}
.kpi .s{font-size:10.5px;color:#8a97a6}
.card{background:#fff;border:1px solid #d9e1ea;padding:16px 18px;margin:14px 0 0;border-left:4px solid #6b7a8c;page-break-inside:avoid}
.card.normal{border-left-color:#1d8f4a}
.card.warning{border-left-color:#b45309}
.card.critical{border-left-color:#c62828}
.card.nodata{border-left-color:#8a97a6}
.card h2{margin:0;font-size:16px;display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.badge{display:inline-flex;align-items:center;gap:6px;border:0;padding:1px 0;font-size:11px;font-weight:600;white-space:nowrap;color:#16283a}
.badge::before{content:"";width:7px;height:7px;border-radius:50%;background:#8a97a6;flex:0 0 auto}
.badge.normal::before{background:#1d8f4a}.badge.warning::before{background:#b45309}.badge.critical::before{background:#c62828}.badge.nodata::before{background:#6b7a8c}
.meta{color:#6b7a8c;font-size:11px;margin:4px 0 8px;word-break:break-all}
.reasons{margin:6px 0 8px;padding-left:18px;font-size:12px}
.reasons li{margin:2px 0}
.grid{display:flex;flex-wrap:wrap;gap:8px;margin:8px 0}
.m{flex:1 1 110px;min-width:110px;border:1px solid #e6ecf2;padding:6px 9px;background:#fbfdff}
.m .k{font-size:10.5px;color:#6b7a8c}
.m .v{font-size:15px;font-weight:700;font-variant-numeric:tabular-nums}
table{border-collapse:collapse;width:100%;font-size:12px;margin-top:6px}
th,td{border-top:1px solid #eef2f6;padding:4px 6px;text-align:left;vertical-align:top}
th{color:#6b7a8c;font-weight:500;background:#f7f9fb;border-top:0}
td.num,th.num{text-align:right}
.ok{color:#1d8f4a}.bad{color:#c62828}
.note{color:#8a97a6;font-size:11px;margin-top:6px}
pre.out{background:#f7f9fb;border:1px solid #d9e1ea;padding:8px 10px;margin:8px 0 0;max-height:260px;overflow:auto;white-space:pre-wrap;word-break:break-all;font-size:11px;line-height:1.5;font-family:Consolas,"Courier New",monospace}
.foot{border-top:1px solid #d9e1ea;margin-top:20px;padding-top:10px;color:#8a97a6;font-size:11px}
.toolbar{max-width:1120px;margin:0 auto;padding:12px 18px 0;display:flex;gap:8px;flex-wrap:wrap}
.toolbar a,.toolbar button{background:#fff;border:1px solid #c7d2de;color:#16283a;padding:6px 12px;font-size:12px;cursor:pointer;text-decoration:none}
.toolbar a:hover,.toolbar button:hover{border-color:#2f7fd1;color:#2f7fd1}
.empty{background:#fff;border:1px dashed #c7d2de;padding:28px;text-align:center;color:#6b7a8c;margin-top:14px}
@media print{
 body{background:#fff}
 .wrap{max-width:none;padding:0}
 .toolbar{display:none}
 .card{border-left-width:4px;box-shadow:none}
 pre.out{max-height:none;overflow:visible}
}
</style></head><body>""")
    dl = d.get("download_url") or ""
    h.append('<div class="toolbar">')
    if dl:
        h.append('<a href="%s">下载 HTML 报告</a>' % esc(dl))
    h.append('<button type="button" onclick="window.print()">打印 / 保存为 PDF</button>')
    h.append('<a href="/probe.html">返回链路主动拨测</a>')
    h.append('</div>')
    h.append('<div class="wrap">')
    h.append('<div class="head"><h1>DeepFlow · 链路主动拨测报告</h1><div class="sub">')
    h.append('环境：<b>%s</b> · 数据窗口：<b>%s</b> · 生成时间：<b>%s</b> · 数据源：DeepFlow 实时拨测（平台定时调度）' %
             (esc(env.get("name") or env.get("id") or "-"), esc(range_txt), esc(generated)))
    h.append('</div></div>')
    # 总结 KPI
    defs = [
        ("任务总数", fmt(summary.get("tasks")), "启用 %s" % fmt(summary.get("enabled"))),
        ("正常", fmt(summary.get("normal")), "目标质量正常且无启动失败"),
        ("需关注", fmt(summary.get("warning")), "目标异常或出现启动失败"),
        ("严重", fmt(summary.get("critical")), "目标显著不达标或连续启动失败"),
        ("无数据", fmt(summary.get("nodata")), "窗口内没有目标拨测记录"),
        ("目标可用率", pct(summary.get("availability")), "成功 %s / 已执行 %s 次" % (fmt(summary.get("ok_runs")), fmt(summary.get("exec_runs")))),
        ("平均时延", lat(summary.get("avg_latency")), "仅成功且有时延的记录"),
        ("拨测次数", fmt(summary.get("runs")), "目标失败 %s 次 · 启动失败 %s 次" % (fmt(summary.get("fail_runs")), fmt(summary.get("start_fail_runs")))),
        ("启动失败", fmt(summary.get("start_failed")) + " 个节点", "%s 次（未拿到目标观测）" % fmt(summary.get("start_fail_runs"))),
    ]
    h.append('<div class="kpis">')
    for k, v, s in defs:
        h.append('<div class="kpi"><div class="k">%s</div><div class="v">%s</div><div class="s">%s</div></div>' % (esc(k), esc(v), esc(s)))
    h.append('</div>')
    if not tasks:
        h.append('<div class="empty">当前环境下没有链路主动拨测任务。</div>')
    show_env = (d.get("environment") or {}).get("id") == "all"
    for t in tasks:
        st = t.get("status") or "nodata"
        label, color = STATUS.get(st, (st, "#6b7a8c"))
        thr = t.get("thresholds") or {}
        h.append('<div class="card %s">' % esc(st))
        h.append('<h2>%s <span class="badge %s">%s</span>%s</h2>' % (
            esc(t.get("name") or "-"), esc(st), esc(label),
            ('<span class="badge" style="color:#6b7a8c">已停用</span>' if not t.get("enabled") else "")))
        agent_txt = t.get("agent_label") or t.get("agent") or "-"
        if t.get("agent_mode") in ("all", "group") and t.get("agent_count"):
            agent_txt += " · %s 个" % t.get("agent_count")
        env_prefix = ("环境：%s · " % esc(t.get("env_name") or "-")) if show_env else ""
        h.append('<div class="meta">' + env_prefix + '目标：%s · 协议：%s · 节点范围：%s · 执行间隔：%s 秒 · 阈值：目标可用率 ≥ %s%% / P95 ≤ %s / 平均丢包 ≤ %s%%</div>' % (
            esc(t.get("target") or "-"), esc(t.get("cmd_label") or t.get("cmd") or "-"),
            esc(agent_txt), esc(t.get("interval") or "-"),
            esc(fmt(thr.get("availability"), 1) if thr.get("availability") is not None else "--"),
            esc(lat(thr.get("latency")) if thr.get("latency") else "不检查"),
            esc(fmt(thr.get("loss"), 1) if thr.get("loss") is not None else "--")))
        if t.get("agent_error"):
            h.append('<div class="note" style="color:#c62828">节点范围解析失败：%s</div>' % esc(t.get("agent_error")))
        reasons = t.get("reasons") or []
        if reasons:
            h.append('<ul class="reasons">' + "".join("<li>%s</li>" % esc(x) for x in reasons) + "</ul>")
        last = t.get("last") or {}
        last_kind = "启动失败" if last.get("failure_kind") == "start" else ("成功" if last.get("ok") else ("失败" if last else "--"))
        items = [
            ("目标可用率", pct(t.get("availability")), "成功 %s / 已执行 %s" % (fmt(t.get("ok_runs")), fmt(t.get("exec_runs")))),
            ("启动失败", fmt(t.get("start_fail_runs")), "未拿到目标观测"),
            ("平均时延", lat(t.get("avg_latency")), "P95 %s" % lat(t.get("p95_latency"))),
            ("最大时延", lat(t.get("max_latency")), "最大丢包 %s" % pct(t.get("max_loss"))),
            ("平均丢包", pct(t.get("avg_loss")), "最近一次 %s" % last_kind),
            ("最近拨测", ts(last.get("ts"), False), (last_kind + " · " if last else "") + ts(last.get("ts"))),
        ]
        ci = cert_info(t)
        if ci:
            items.append(ci)
        h.append('<div class="grid">')
        for k, v, s in items:
            h.append('<div class="m"><div class="k">%s</div><div class="v">%s</div><div class="k">%s</div></div>' % (esc(k), esc(v), esc(s)))
        h.append('</div>')
        ast = t.get("agent_stats") or []
        if ast and (len(ast) > 1 or t.get("agent_mode") in ("all", "group") or (t.get("agent_count") or 0) > 1):
            h.append('<div class="note">节点质量（按节点；任务状态取最差节点）</div>')
            h.append('<table><tr><th>节点</th><th>状态</th><th class="num">目标可用率</th><th class="num">平均时延</th><th class="num">P95</th><th class="num">丢包</th><th class="num">成功 / 已执行</th><th class="num">启动失败</th><th>判定原因</th></tr>')
            for a in ast:
                astt = a.get("status") or "nodata"
                alabel, acolor = STATUS.get(astt, (astt, "#6b7a8c"))
                h.append('<tr><td>%s</td><td style="color:%s">%s</td><td class="num">%s</td><td class="num">%s</td><td class="num">%s</td><td class="num">%s</td><td class="num">%s / %s</td><td class="num">%s</td><td>%s</td></tr>' % (
                    esc(a.get("agent") or "任务级"), acolor, esc(alabel),
                    esc(pct(a.get("availability"))), esc(lat(a.get("avg_latency"))),
                    esc(lat(a.get("p95_latency"))), esc(pct(a.get("avg_loss"))),
                    esc(fmt(a.get("ok_runs"))), esc(fmt(a.get("exec_runs"))), esc(fmt(a.get("start_fail_runs"))),
                    esc("；".join(a.get("reasons") or []))))
            h.append('</table>')
            if int(t.get("agent_stats_total") or 0) > len(ast):
                h.append('<div class="note">仅列出前 %d 个节点（共 %s 个），按问题严重程度排序。</div>' % (
                    len(ast), fmt(t.get("agent_stats_total"))))
        recent = t.get("recent") or []
        if recent:
            h.append('<table><tr><th>时间</th><th>节点</th><th>结果</th><th class="num">时延</th><th class="num">丢包</th><th>状态 / 错误</th></tr>')
            for r in recent:
                ok = bool(r.get("ok"))
                code = r.get("code")
                h.append('<tr><td>%s</td><td>%s</td><td class="%s">%s</td><td class="num">%s</td><td class="num">%s</td><td>%s</td></tr>' % (
                    esc(ts(r.get("ts"))), esc(r.get("agent") or t.get("agent_label") or "任务级"),
                    "ok" if ok else "bad", "启动失败" if r.get("failure_kind") == "start" else ("成功" if ok else "失败"),
                    esc(lat(r.get("lat"))), esc(pct(r.get("loss"))),
                    esc((("HTTP %s" % code) if isinstance(code, int) else (code or "")) or r.get("err") or "--")))
            h.append('</table>')
            latest_out = None
            latest_agent = ""
            for r in reversed(recent):
                if r.get("out"):
                    latest_out = r.get("out")
                    latest_agent = r.get("agent") or ""
                    break
            if latest_out:
                h.append('<div class="note">最近一次有输出的拨测结果%s：</div><pre class="out">%s</pre>' % (
                    ("（节点 %s）" % esc(latest_agent)) if latest_agent else "", esc(latest_out[:2000])))
        else:
            h.append('<div class="note">窗口内没有拨测记录。请确认任务已启用、节点在线且已开启拨测功能。</div>')
        h.append('</div>')
    h.append('<div class="foot">')
    ret = d.get("retention") or {}
    runs_max = ret.get("runs") or 12000
    out_keep = ret.get("out") or 100
    h.append('说明：本报告由 DeepFlow Dashboard 根据平台定时调度记录生成（本地保存最近 %d 条记录/任务，所有节点合计；最多保留最近 %d 条输出）。多节点任务按节点分别统计，任务状态取最差节点；全部节点 / 按组为动态范围。目标可用率 / 时延 / 丢包只统计真正拿到目标观测的记录；启动失败（节点不存在、无拨测权限、API / 网络错误等）单独统计，不计入目标可用率。DeepFlow 实时拨测接口本身不保存历史结果。成功判定：Ping / TCP Ping 至少收到 1 个响应；HTTP(S) 返回 2xx / 3xx（自动开启 verbose 读取状态码）；DNS 状态为 NOERROR；Traceroute 状态为 Done。时延：Ping / TCP Ping 取平均 RTT，HTTP(S) 取请求耗时，DNS 取 Query time；Traceroute 不计算时延。' % (runs_max, out_keep) + 'HTTPS 证书有效期由平台服务器直接读取目标证书并随每轮拨测记录保存，不是节点侧执行；平台无法访问目标时显示「检测失败」，证书到期不参与目标质量等级判定。')
    h.append('<br>版本：v%s · 生成于 %s' % (esc(d.get("app_version") or "-"), esc(generated)))
    h.append('</div></div></body></html>')
    return "".join(h)


def render_inspection_html(run):
    """运行环境 / DeepFlow 自动定时巡检记录 -> 可打印、可另存的独立 HTML 报告。"""
    run = run if isinstance(run, dict) else {}
    checks = run.get("checks") or []
    summary = run.get("summary") or {}
    counts = summary.get("counts") or {}
    conclusion = summary.get("conclusion") or {}
    server = run.get("server") if isinstance(run.get("server"), dict) else {}
    env_name = run.get("env_name") or run.get("env_id") or "DeepFlow"
    win = run.get("window") or {}

    def esc(v):
        return html.escape(str(v if v is not None else ""), quote=True)

    def ts(ms):
        try:
            v = int(ms or 0)
            if not v:
                return "--"
            return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(v / 1000))
        except Exception:
            return "--"

    state_txt = {"ok": "正常", "warn": "提醒", "bad": "异常", "manual": "需人工确认",
                 "unknown": "无法检查", "na": "不适用"}
    state_color = {"ok": "#1d8f4a", "warn": "#b45309", "bad": "#c62828",
                   "manual": "#6b7a8c", "unknown": "#6b7a8c", "na": "#6b7a8c"}
    method_txt = {"api": "Web API", "ssh": "SSH", "kubectl": "kubectl",
                  "manual": "人工确认",
                  "local": "本机检查", "api+local": "Web API + 本地"}
    trigger = "定时巡检" if run.get("trigger") == "schedule" else "手动巡检"
    generated = ts(run.get("generated_at"))
    range_txt = "%s → %s" % (ts(win.get("start")), ts(win.get("end")))
    h = []
    h.append('<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">')
    h.append('<meta name="viewport" content="width=device-width,initial-scale=1">')
    h.append('<title>DeepFlow 自动定时巡检报告 · %s</title>' % esc(env_name))
    h.append("""<style>
*{box-sizing:border-box}
body{margin:0;background:#eef2f6;color:#16283a;font-family:-apple-system,BlinkMacSystemFont,"Segoe UI","Microsoft YaHei",Arial,sans-serif;font-size:13px;line-height:1.6}
.wrap{max-width:1180px;margin:0 auto;padding:20px 18px 34px}
.head{background:#0f2236;color:#e8f1fa;padding:20px 24px;border-left:5px solid #2f7fd1}
.head h1{margin:0;font-size:22px;letter-spacing:.02em}
.head .sub{margin-top:6px;color:#a9bfd4;font-size:12px}
.head .sub b{color:#e8f1fa;font-weight:600}
.toolbar{display:flex;justify-content:flex-end;margin:12px 0}
.btn{background:#2f7fd1;color:#fff;border:0;padding:8px 14px;font-size:12px;cursor:pointer}
.kpis{display:flex;flex-wrap:wrap;gap:8px;margin:14px 0}
.kpi{flex:1 1 120px;min-width:120px;background:#fff;border:1px solid #d9e1ea;padding:10px 12px}
.kpi .k{font-size:11px;color:#6b7a8c}
.kpi .v{font-size:22px;font-weight:700;line-height:1.25}
.card{background:#fff;border:1px solid #d9e1ea;padding:16px 18px;margin:14px 0 0}
.card h2{margin:0 0 10px;font-size:16px}
.concl{font-size:13px;font-weight:600;margin-bottom:8px}
.chips{display:flex;flex-wrap:wrap;gap:6px;margin:8px 0 4px}
.chip{border:1px solid #d9e1ea;padding:2px 8px;font-size:11px;color:#6b7a8c}
.chip.bad{color:#c62828;border-color:#e5b4b4}.chip.warn{color:#b45309;border-color:#edd0a8}
.chip.ok{color:#1d8f4a;border-color:#b7dcc5}.chip.manual{color:#6b7a8c}
table{width:100%;border-collapse:collapse;font-size:12px}
th,td{border:1px solid #d9e1ea;padding:7px 8px;text-align:left;vertical-align:top;word-break:break-word}
th{background:#f5f8fb;font-size:11px;color:#6b7a8c;font-weight:600}
td.kind{white-space:nowrap}td.name{font-weight:600}td.method{white-space:nowrap;color:#4a5b6c}
.st{white-space:nowrap;font-weight:600;font-size:11.5px}
.meta{color:#6b7a8c;font-size:11px;margin:4px 0}
.host{border:1px solid #d9e1ea;padding:10px 12px;margin:10px 0;page-break-inside:avoid}
.host h3{margin:0 0 4px;font-size:13px}
.host .err{color:#c62828;font-size:11.5px;white-space:pre-wrap;word-break:break-all}
.cmd{margin-top:8px;border-top:1px dashed #d9e1ea;padding-top:8px}
.cmd .cn{font-weight:600;font-size:12px}.cmd .cc{color:#6b7a8c;font-size:10.5px;word-break:break-all}
.cmd .co{background:#f5f8fb;border:1px solid #e6ecf2;padding:7px 9px;margin:5px 0 0;white-space:pre-wrap;word-break:break-word;font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;font-size:11px;line-height:1.55}
.foot{color:#6b7a8c;font-size:11px;margin-top:16px;line-height:1.7}
@media print{body{background:#fff}.wrap{max-width:none;padding:0}.toolbar{display:none}.card,.host{break-inside:avoid}}
</style></head><body><div class="wrap">""")
    h.append('<div class="head"><h1>DeepFlow 自动定时巡检报告</h1><div class="sub">'
             '环境：<b>%s</b> · %s · 巡检窗口 %s → %s · 记录 %s</div></div>' % (
                 esc(env_name), esc(trigger), esc(ts(win.get("start"))),
                 esc(ts(win.get("end"))), esc(generated)))
    h.append('<div class="toolbar"><button class="btn" onclick="window.print()">打印 / 保存为 PDF</button></div>')
    h.append('<div class="kpis">')
    h.append('<div class="kpi"><div class="k">检查项</div><div class="v">%s</div></div>' % esc(len(checks)))
    for key, label in (("bad", "异常"), ("warn", "提醒"), ("unknown", "无法检查"),
                       ("manual", "需人工确认"), ("ok", "正常")):
        h.append('<div class="kpi"><div class="k">%s</div><div class="v" style="color:%s">%s</div></div>' % (
            esc(label), state_color.get(key, "#16283a"), esc(counts.get(key, 0))))
    h.append('</div>')
    h.append('<div class="card"><h2>巡检结论</h2><div class="concl" style="color:%s">%s</div>' % (
        state_color.get(conclusion.get("level"), "#16283a"), esc(conclusion.get("text") or "")))
    h.append('<div class="meta">记录 ID：%s · 触发方式：%s · 数据窗口：%s 分钟 · 生成时间：%s</div>' % (
        esc(run.get("id") or "-"), esc(trigger), esc(run.get("minutes") or "-"), esc(generated)))
    h.append('<div class="chips">%s</div></div>' % "".join(
        '<span class="chip %s">%s %s</span>' % (k, esc(label), esc(counts.get(k, 0)))
        for k, label in (("bad", "异常"), ("warn", "提醒"), ("unknown", "无法检查"),
                         ("manual", "需人工确认"), ("ok", "正常"), ("na", "不适用"))
        if counts.get(k, 0) or k == "bad"))
    h.append('<div class="card"><h2>巡检清单</h2><table><thead><tr>'
             '<th>类型</th><th>检查项</th><th>检查方式</th><th>状态</th><th>检查结果（异常描述）</th><th>处理建议</th>'
             '</tr></thead><tbody>')
    for c in checks:
        st = c.get("state") or "unknown"
        method = c.get("method") or "api"
        h.append('<tr><td class="kind">%s</td><td class="name">%s</td><td class="method">%s</td><td><span class="st" style="color:%s">%s</span></td><td>%s</td><td>%s</td></tr>' % (
            esc(c.get("kind")), esc(c.get("name")),
            esc(method_txt.get(method, method)), state_color.get(st, "#6b7a8c"),
            esc(state_txt.get(st, st)), esc(c.get("detail")), esc(c.get("action"))))
    h.append('</tbody></table></div>')
    h.append('<div class="card"><h2>服务器命令巡检</h2>')
    local_checks = [c for c in checks
                    if (c.get("method") or "api") == "local"]
    if local_checks:
        h.append('<div class="meta">本机检查（Dashboard 运行节点，不走 SSH）：</div>')
        for c in local_checks:
            st = c.get("state") or "unknown"
            h.append('<div class="cmd"><div class="cn">%s　<span style="color:%s">%s</span></div>'
                     '<pre class="co">%s</pre></div>' % (
                         esc(c.get("name")), state_color.get(st, "#6b7a8c"),
                         esc(state_txt.get(st, st)), esc(c.get("detail"))))
    if not server:
        h.append('<div class="meta">本次记录未包含服务器命令巡检。</div>')
    else:
        if not server.get("enabled"):
            h.append('<div class="meta">未启用服务器命令巡检。需提前在运行 Dashboard 的机器上为目标服务器配置当前运行用户的免密 SSH。</div>')
        elif not server.get("attempted"):
            h.append('<div class="meta">已跳过服务器命令巡检：%s</div>' % esc(server.get("reason") or ""))
        if server.get("reason"):
            h.append('<div class="meta">服务器命令说明：%s</div>' % esc(server.get("reason")))
        hosts = server.get("hosts") or []
        if hosts:
            h.append('<div class="meta">主机 %s 台：通过 %s · 检查未通过 %s · 免密 SSH 跳过 %s</div>' % (
                esc(len(hosts)), esc(server.get("ok_hosts") or 0),
                esc(server.get("failed_hosts") or 0), esc(server.get("skipped_hosts") or 0)))
        for hh in hosts:
            status = hh.get("status") or "skipped"
            stxt = "通过" if status == "ok" else ("检查未通过" if status == "bad" else "SSH 跳过")
            h.append('<div class="host"><h3>%s　<span style="color:%s">%s</span></h3>' % (
                esc(hh.get("host")), "#1d8f4a" if status == "ok" else ("#c62828" if status == "bad" else "#6b7a8c"),
                esc(stxt)))
            h.append('<div class="meta">%s@%s:%s</div>' % (
                esc(hh.get("user")), esc(hh.get("host")), esc(hh.get("port"))))
            if hh.get("error"):
                h.append('<div class="err">%s</div>' % esc(hh.get("error")))
            for c in (hh.get("commands") or []):
                h.append('<div class="cmd"><div class="cn">%s　<span style="color:%s">%s</span></div>'
                         '<div class="cc">%s</div>' % (
                             esc(c.get("name")), "#1d8f4a" if c.get("ok") else "#c62828",
                             "通过" if c.get("ok") else "未通过", esc(c.get("command"))))
                if c.get("stdout"):
                    h.append('<pre class="co">%s</pre>' % esc(c.get("stdout")))
                if c.get("stderr"):
                    h.append('<pre class="co">%s</pre>' % esc(c.get("stderr")))
                h.append('</div>')
            h.append('</div>')
        if not hosts and server.get("enabled"):
            h.append('<div class="meta">没有执行任何服务器命令。</div>')
    h.append('</div>')
    h.append('<div class="foot">说明：本报告由 DeepFlow Dashboard 自动定时巡检记录生成。采集丢包取 <code>deepflow_agent_net</code> 的 net drop_in/drop_out；数据丢包取告警分析-Agent 的丢弃类指标，不含告警分析-Server 口径（数据丢包、告警指标为提醒级别）。'
             'MySQL 备份在 Dashboard 运行节点本机按「每日备份、保留最近 7 天」检查 <code>/usr/local/deepflow/mysql/</code>（主库备份每份需大于 1MB、最新备份需在 26 小时内），结果同时列在服务器命令巡检的「本机检查」区；采集器内存增长按最近 3 个完整小时每小时最大值的连续上升（累计 ≥ max(10MiB, 起点值 1%%)）判异常，并保留最近 24 小时均值较前 24 小时均值（日环比）作为慢增长提醒；3 小时内缺样本或重启不参与短时判断。系统负载 / 磁盘使用率以巡检明细对应项（窗口指标）为准，服务器命令巡检不再默认重复检查系统负载，避免大窗口巡检查询期间瞬时 load 误报。平台运行环境扩展项（主机可用内存、采集器主机资源 / 监控覆盖 / 异常状态、资源采集覆盖、流量分发策略健康、ClickHouse 容量与保留、ClickHouse 慢查询、开源组件运行状态、MySQL 慢查询、Server 队列与查询延迟）按各自数据源与阈值判定，未配置 / 未接入项标不适用或无法检查；API 调用量等统计用量不作为健康判定。ClickHouse 慢查询复用平台容量分析慢查询（读取 system.query_log / processes，巡检窗口按数据窗口映射为最近 1h / 6h / 24h，最多 24h）；MySQL 慢查询读取 performance_schema digest / 全局状态 / processlist（实例启动或 performance_schema 重置以来累计，不按窗口筛选），Slow_queries 为 long_query_time 口径，慢查询阈值只用于 SQL 模式判定；状态映射：分析结果 risk→异常、warn→提醒、unknown 或数据不足→无法检查；完整 SQL、趋势与来源分布见「平台容量分析 → ClickHouse / MySQL 慢查询」。0.413–0.422 新巡检为 28 项；0.423 起新增 ClickHouse / MySQL 慢查询后为 30 项（旧记录按当时项数）；License 能力仍计入「授权」，内核版本熔断仍由「熔断阈值命中」覆盖。'
             '服务器命令巡检需提前在运行 Dashboard 的机器上为目标服务器配置当前运行用户的免密 SSH；未配置 / 连接失败会跳过，不会把服务器命令步骤当作异常。'
             '<br>版本：v%s · 生成于 %s</div>' % (
                 esc(run.get("version") or "-"), esc(generated)))
    h.append('</div></body></html>')
    return "".join(h)
