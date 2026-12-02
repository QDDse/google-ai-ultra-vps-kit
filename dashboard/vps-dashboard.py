#!/usr/bin/env python3
"""
Mobile-first private VPS telemetry dashboard (zero external dependencies).
Bind behind UFW + GCP VPC firewall so only Tailscale / WireGuard peers can reach it.

Usage:
  BIND_HOST=0.0.0.0 PORT=8081 PEER_AGENT_URL=http://100.x.y.z:9199/ python3 vps-dashboard.py
"""
import concurrent.futures
import http.server
import json
import os
import subprocess
import time
import urllib.error
import urllib.request

IP_CACHE = {"ts": 0, "data": {}}
BIND_HOST = os.environ.get("BIND_HOST", "0.0.0.0")
PORT = int(os.environ.get("PORT", "8081"))
PEER_AGENT_URL = os.environ.get("PEER_AGENT_URL", "")
US_LIMIT_GIB = os.environ.get("US_LIMIT_GIB", "115")
JP_LIMIT_GIB = float(os.environ.get("JP_LIMIT_GIB", "70"))


def run(cmd):
    try:
        return subprocess.check_output(cmd, shell=True, text=True, timeout=5).strip()
    except Exception:
        return ""


def get_ip_info():
    now = time.time()
    if now - IP_CACHE["ts"] < 3600 and IP_CACHE["data"]:
        return IP_CACHE["data"]
    try:
        with urllib.request.urlopen("https://ipinfo.io/json", timeout=3) as r:
            d = json.loads(r.read().decode())
            IP_CACHE["data"] = {
                "ip": d.get("ip", ""),
                "city": d.get("city", ""),
                "region": d.get("region", ""),
                "country": d.get("country", ""),
                "org": d.get("org", ""),
                "timezone": d.get("timezone", ""),
            }
            IP_CACHE["ts"] = now
    except Exception:
        pass
    return IP_CACHE["data"]


def get_wg_status():
    out = run("wg show wg0 dump 2>/dev/null")
    lines = [l for l in out.splitlines() if l.strip()]
    if len(lines) < 2:
        return {"connected": False, "handshake_ago_s": None, "rx_mib": 0.0, "tx_mib": 0.0}
    parts = lines[1].split("\t")
    if len(parts) < 7:
        return {"connected": False, "handshake_ago_s": None, "rx_mib": 0.0, "tx_mib": 0.0}
    hs = int(parts[4] or 0)
    rx = int(parts[5] or 0)
    tx = int(parts[6] or 0)
    ago = int(time.time() - hs) if hs > 0 else None
    return {
        "connected": ago is not None and ago < 180,
        "handshake_ago_s": ago,
        "rx_mib": round(rx / (1024**2), 1),
        "tx_mib": round(tx / (1024**2), 1),
    }


def probe_one(item):
    name, url = item
    t0 = time.monotonic()
    try:
        req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=2.5) as r:
            return name, {"ok": True, "ms": int((time.monotonic() - t0) * 1000), "code": r.status}
    except urllib.error.HTTPError as e:
        return name, {"ok": True, "ms": int((time.monotonic() - t0) * 1000), "code": e.code}
    except Exception:
        return name, {"ok": False, "ms": None, "code": 0}


def get_latencies():
    targets = [
        ("Google", "https://www.gstatic.com/generate_204"),
        ("OpenAI", "https://api.openai.com"),
        ("Claude", "https://claude.ai"),
        ("GitHub", "https://github.com"),
    ]
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
        return dict(ex.map(probe_one, targets))


def get_us_metrics():
    iface = run("ip route get 1.1.1.1 | awk '{for(i=1;i<=NF;i++) if($i==\"dev\") {print $(i+1); exit}}'") or "ens4"
    tx_month_b = rx_month_b = tx_today_b = rx_today_b = 0
    try:
        d = json.loads(run(f"vnstat -i {iface} --json") or "{}")
        tr = d["interfaces"][0]["traffic"]
        if tr.get("month"):
            tx_month_b = tr["month"][-1].get("tx", 0)
            rx_month_b = tr["month"][-1].get("rx", 0)
        if tr.get("day"):
            tx_today_b = tr["day"][-1].get("tx", 0)
            rx_today_b = tr["day"][-1].get("rx", 0)
    except Exception:
        pass

    guard = {"STATE": "NORMAL", "LIMIT_GIB": US_LIMIT_GIB}
    if os.path.exists("/run/gcp-egress-guard.status"):
        for part in open("/run/gcp-egress-guard.status").read().split():
            if "=" in part:
                k, v = part.split("=", 1)
                guard[k] = v.strip('"')

    return {
        "name": "personal-vps-us",
        "region": "美西俄勒冈 (us-west1)",
        "spec": "e2-medium · 2C4G · 30GB SSD",
        "est_monthly_usd": 31.1,
        "online": True,
        "tx_month_gib": round(tx_month_b / (1024**3), 3),
        "rx_month_gib": round(rx_month_b / (1024**3), 3),
        "tx_today_gib": round(tx_today_b / (1024**3), 3),
        "rx_today_gib": round(rx_today_b / (1024**3), 3),
        "limit_gib": float(guard.get("LIMIT_GIB", US_LIMIT_GIB)),
        "guard_state": guard.get("STATE", "NORMAL"),
        "mem": run("free -m | awk '/^Mem:/{printf \"%s/%s MB\", $3, $2}'"),
        "disk": run("df -h / | awk 'NR==2{printf \"%s / %s (%s)\", $3, $2, $5}'"),
        "gdrive": run("df -h /mnt/gdrive 2>/dev/null | awk 'NR==2{printf \"%s / %s (%s)\", $3, $2, $5}'") or "未挂载",
        "gdrive_ok": run("systemctl is-active rclone-gdrive") == "active",
        "cloud_ok": run("docker inspect -f '{{.State.Running}}' personal-cloud 2>/dev/null") == "true",
        "webdav_ok": run("systemctl is-active rclone-webdav") == "active",
        "uptime": run("uptime -p"),
        "ip_info": get_ip_info(),
        "wg": get_wg_status(),
        "latencies": get_latencies(),
    }


def get_peer_metrics():
    if not PEER_AGENT_URL:
        return None
    try:
        with urllib.request.urlopen(PEER_AGENT_URL, timeout=4) as r:
            return json.loads(r.read().decode())
    except Exception:
        return {
            "name": "vpn-tokyo-jp",
            "region": "日本东京 (asia-northeast1)",
            "spec": "e2-micro · 1C1G · 10GB 盘",
            "est_monthly_usd": 0.52,
            "online": False,
            "tx_month_gib": 0.0,
            "rx_month_gib": 0.0,
            "tx_today_gib": 0.0,
            "rx_today_gib": 0.0,
            "limit_gib": JP_LIMIT_GIB,
            "guard_state": "STOPPED",
            "mem": "-",
            "disk": "-",
            "uptime": "已关机 / 离线",
            "ip_info": {},
            "wg": {"connected": False, "handshake_ago_s": None, "rx_mib": 0.0, "tx_mib": 0.0},
            "latencies": {},
        }


def collect_all():
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as ex:
        f_us = ex.submit(get_us_metrics)
        f_peer = ex.submit(get_peer_metrics)
        us = f_us.result()
        peer = f_peer.result()
    nodes = [us] + ([peer] if peer else [])
    return {
        "updated_at": time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime()),
        "total_tx_month_gib": round(sum(n["tx_month_gib"] for n in nodes), 3),
        "total_tx_today_gib": round(sum(n["tx_today_gib"] for n in nodes), 3),
        "free_egress_gib": 200.0,
        "guard_total_gib": round(sum(n["limit_gib"] for n in nodes), 1),
        "est_total_monthly_usd": round(sum(n["est_monthly_usd"] for n in nodes), 2),
        "nodes": nodes,
    }


HTML = r"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-title" content="VPS 监控">
<title>个人 VPS 流量与节点看板</title>
<style>
  :root { --bg:#0f172a; --card:#1e293b; --muted:#94a3b8; --text:#f8fafc; --accent:#38bdf8; --ok:#22c55e; --warn:#f59e0b; --bad:#ef4444; --border:#334155; }
  * { box-sizing:border-box; }
  body { margin:0; font-family:-apple-system,BlinkMacSystemFont,"SF Pro Text","PingFang SC",sans-serif; background:var(--bg); color:var(--text); padding:16px 14px 40px; max-width:640px; margin-inline:auto; }
  h1 { font-size:20px; margin:4px 0 4px; display:flex; align-items:center; justify-content:space-between; }
  .sub { color:var(--muted); font-size:12px; margin-bottom:14px; display:flex; justify-content:space-between; gap:8px; flex-wrap:wrap; }
  .card { background:var(--card); border:1px solid var(--border); border-radius:14px; padding:14px 16px; margin-bottom:12px; }
  .row { display:flex; justify-content:space-between; align-items:center; gap:8px; }
  .big { font-size:26px; font-weight:700; letter-spacing:-0.5px; }
  .label { font-size:12px; color:var(--muted); }
  .bar { height:10px; background:#0b1220; border-radius:999px; overflow:hidden; margin:10px 0 6px; border:1px solid var(--border); }
  .fill { height:100%; background:linear-gradient(90deg,#38bdf8,#22c55e); transition:width .4s; }
  .fill.warn { background:linear-gradient(90deg,#f59e0b,#ef4444); }
  .pill { font-size:11px; padding:3px 8px; border-radius:999px; font-weight:600; white-space:nowrap; }
  .pill.ok { background:rgba(34,197,94,.16); color:#4ade80; }
  .pill.off { background:rgba(148,163,184,.18); color:#cbd5e1; }
  .pill.bad { background:rgba(239,68,68,.2); color:#f87171; }
  .pill.blue { background:rgba(56,189,248,.18); color:#38bdf8; }
  .grid { display:grid; grid-template-columns:1fr 1fr; gap:8px; margin-top:10px; }
  .lat-grid { display:grid; grid-template-columns:repeat(4,1fr); gap:6px; margin-top:8px; }
  .kv { background:rgba(15,23,42,.6); border-radius:10px; padding:9px 10px; }
  .kv .v { font-size:13px; font-weight:600; margin-top:2px; word-break:break-all; }
  .lat { background:rgba(15,23,42,.6); border-radius:9px; padding:7px 6px; text-align:center; }
  .lat .ms { font-size:13px; font-weight:700; margin-top:2px; }
  .ms.fast { color:#4ade80; } .ms.mid { color:#facc15; } .ms.slow { color:#f87171; }
  .ipbox { margin-top:10px; background:rgba(15,23,42,.7); border:1px solid rgba(56,189,248,.22); border-radius:10px; padding:9px 11px; }
  .btns { display:grid; grid-template-columns:1fr 1fr 1fr; gap:8px; margin-bottom:12px; }
  a.btn { display:block; text-align:center; text-decoration:none; background:#1d4ed8; color:#fff; border-radius:12px; padding:10px 6px; font-size:12px; font-weight:600; }
  a.btn.sec { background:#334155; }
  button.refresh { background:transparent; border:1px solid var(--border); color:var(--accent); border-radius:8px; padding:5px 10px; font-size:12px; cursor:pointer; }
  .note { font-size:12px; color:var(--muted); line-height:1.55; }
</style>
</head>
<body>
  <h1>
    <span>☁️ 个人 VPS 监控</span>
    <button class="refresh" onclick="load()">刷新测速</button>
  </h1>
  <div class="sub">
    <span id="updated">正在加载实时数据...</span>
    <span id="client_rtt" style="color:var(--accent)">本机到美西 RTT: --</span>
  </div>

  <div class="btns">
    <a class="btn" href="javascript:void(0)" onclick="window.open(location.protocol+'//'+location.hostname+':8080')">📁 20TB 云盘</a>
    <a class="btn sec" href="https://console.cloud.google.com/billing" target="_blank">💳 GCP 账单</a>
    <a class="btn sec" href="https://ipkk.com/claude-ip-check" target="_blank">🔍 IP 体检</a>
  </div>

  <div class="card">
    <div class="row">
      <div>
        <div class="label">全账号本月已用出站流量（免费上限 200 GiB）</div>
        <div class="big"><span id="total_tx">--</span> <span style="font-size:14px;color:var(--muted)">/ 200 GiB</span></div>
      </div>
      <span class="pill ok" id="guard_badge">护栏生效</span>
    </div>
    <div class="bar"><div class="fill" id="total_bar" style="width:0%"></div></div>
    <div class="row label">
      <span>今日出站：<b id="today_tx" style="color:var(--text)">--</b> GiB</span>
      <span>硬熔断合计：<b id="guard_cap" style="color:var(--text)">185</b> GiB</span>
    </div>
  </div>

  <div class="card">
    <div class="row">
      <div>
        <div class="label">按当前开机状态预估月固定开销</div>
        <div class="big">$<span id="est_usd">--</span> <span style="font-size:13px;color:var(--muted)">/ 月</span></div>
      </div>
      <span class="pill ok">试用期 0 扣卡</span>
    </div>
    <div class="note" style="margin-top:8px">
      • 赠金池：$300 试用金 + Ultra 5x 每月 $40 自动续领<br>
      • 预算告警：已设 $35/月折前邮件提醒（50% / 80% / 100%）
    </div>
  </div>

  <div id="nodes"></div>

<script>
function fmtAgo(s) {
  if (s === null || s === undefined) return '未连接';
  if (s < 60) return s + '秒前';
  if (s < 3600) return Math.floor(s / 60) + '分钟前';
  return Math.floor(s / 3600) + '小时前';
}
function msClass(ms) {
  if (ms === null || ms === undefined) return 'slow';
  if (ms < 150) return 'fast';
  if (ms < 400) return 'mid';
  return 'slow';
}
async function measureRtt() {
  try {
    const times = [];
    for (let i = 0; i < 3; i++) {
      const t0 = performance.now();
      await fetch('/api/ping?t=' + Date.now() + i, {cache:'no-store'});
      times.push(Math.round(performance.now() - t0));
    }
    document.getElementById('client_rtt').textContent = '本机到美西 RTT: ' + Math.min(...times) + ' ms';
  } catch (e) {}
}
async function load() {
  document.getElementById('updated').textContent = '测速刷新中...';
  measureRtt();
  try {
    const r = await fetch('/api/status', {cache:'no-store'});
    const d = await r.json();
    document.getElementById('updated').textContent = '实时采集 · ' + new Date().toLocaleTimeString('zh-CN');
    document.getElementById('total_tx').textContent = d.total_tx_month_gib.toFixed(2);
    document.getElementById('today_tx').textContent = d.total_tx_today_gib.toFixed(2);
    document.getElementById('guard_cap').textContent = d.guard_total_gib;
    document.getElementById('est_usd').textContent = d.est_total_monthly_usd.toFixed(2);

    const pct = Math.min(100, (d.total_tx_month_gib / d.free_egress_gib) * 100);
    const bar = document.getElementById('total_bar');
    bar.style.width = Math.max(pct, 1) + '%';
    bar.className = 'fill' + (pct >= 80 ? ' warn' : '');

    const throttled = d.nodes.some(n => n.guard_state === 'THROTTLED');
    const gb = document.getElementById('guard_badge');
    gb.textContent = throttled ? '已触发限速保护' : '185G 硬熔断正常';
    gb.className = 'pill ' + (throttled ? 'bad' : 'ok');

    document.getElementById('nodes').innerHTML = d.nodes.map(n => {
      const npct = Math.min(100, (n.tx_month_gib / n.limit_gib) * 100);
      const pill = !n.online ? '<span class="pill off">已关机 (~$0.52/月)</span>'
        : (n.guard_state === 'THROTTLED' ? '<span class="pill bad">已限速</span>' : '<span class="pill ok">在线 · 正常</span>');
      const ip = n.ip_info || {};
      const wg = n.wg || {};
      const wgBadge = wg.connected
        ? `<span class="pill blue">WG 活跃 · ${fmtAgo(wg.handshake_ago_s)}</span>`
        : `<span class="pill off">WG ${fmtAgo(wg.handshake_ago_s)}</span>`;
      const ipHtml = ip.ip ? `
        <div class="ipbox">
          <div class="row">
            <div>
              <div style="font-size:14px;font-weight:700;color:var(--accent)">${ip.ip}</div>
              <div class="label">${ip.city || ''} ${ip.region || ''} ${ip.country || ''} · ${ip.org || ''}</div>
            </div>
            ${wgBadge}
          </div>
          <div class="label" style="margin-top:6px">WireGuard 累计：收 ${wg.rx_mib || 0} MiB / 发 ${wg.tx_mib || 0} MiB</div>
        </div>` : '';
      const lats = n.latencies || {};
      const latKeys = Object.keys(lats);
      const latHtml = latKeys.length ? `
        <div class="label" style="margin-top:10px">节点出口实时延时（节点 → 目标站点）</div>
        <div class="lat-grid">
          ${latKeys.map(k => {
            const v = lats[k];
            return `<div class="lat"><div class="label">${k}</div><div class="ms ${msClass(v.ms)}">${v.ok ? v.ms + 'ms' : '超时'}</div></div>`;
          }).join('')}
        </div>` : '';
      const extra = n.gdrive ? `
        <div class="kv"><div class="label">20TB Google Drive</div><div class="v">${n.gdrive_ok ? '✅ ' : '❌ '}${n.gdrive}</div></div>
        <div class="kv"><div class="label">云盘 / WebDAV</div><div class="v">${n.cloud_ok ? '✅' : '❌'} 8080 · ${n.webdav_ok ? '✅' : '❌'} 8082</div></div>` : '';
      return `
      <div class="card">
        <div class="row">
          <div>
            <div style="font-weight:700;font-size:15px">${n.name}</div>
            <div class="label">${n.region} · ${n.spec}</div>
          </div>
          ${pill}
        </div>
        ${ipHtml}
        ${latHtml}
        <div class="bar"><div class="fill ${npct>=85?'warn':''}" style="width:${Math.max(npct,1)}%"></div></div>
        <div class="row label">
          <span>本月出站：<b style="color:var(--text)">${n.tx_month_gib.toFixed(2)}</b> / ${n.limit_gib} GiB</span>
          <span>预估：~$${n.est_monthly_usd}/月</span>
        </div>
        <div class="grid">
          <div class="kv"><div class="label">今日出站 / 入站</div><div class="v">${n.tx_today_gib.toFixed(2)} / ${n.rx_today_gib.toFixed(2)} GiB</div></div>
          <div class="kv"><div class="label">内存 / 磁盘</div><div class="v">${n.mem} · ${n.disk}</div></div>
          ${extra}
        </div>
      </div>`;
    }).join('');
  } catch (e) {
    document.getElementById('updated').textContent = '加载失败：' + e;
  }
}
load();
</script>
</body>
</html>
"""


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path.startswith("/api/ping"):
            body = b'{"ok":true}'
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif self.path.startswith("/api/status"):
            body = json.dumps(collect_all()).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        else:
            body = HTML.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    def do_HEAD(self):
        self.send_response(200)
        self.end_headers()

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    http.server.ThreadingHTTPServer((BIND_HOST, PORT), Handler).serve_forever()
