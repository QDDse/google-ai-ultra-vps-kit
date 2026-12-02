#!/usr/bin/env python3
"""
Lightweight Tailscale-only VPS metrics agent for secondary nodes (e.g. Tokyo exit node).
Usage:
  BIND_HOST=100.x.y.z PORT=9199 NODE_NAME=vpn-tokyo-jp python3 vps-metrics-agent.py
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
BIND_HOST = os.environ.get("BIND_HOST", "127.0.0.1")
PORT = int(os.environ.get("PORT", "9199"))
NODE_NAME = os.environ.get("NODE_NAME", "vpn-tokyo-jp")
NODE_REGION = os.environ.get("NODE_REGION", "日本东京 (asia-northeast1)")
NODE_SPEC = os.environ.get("NODE_SPEC", "e2-micro · 1C1G · 10GB 盘")
EST_USD = float(os.environ.get("EST_USD", "12.0"))
DEFAULT_LIMIT_GIB = os.environ.get("LIMIT_GIB", "70")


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


def get_metrics():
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

    guard = {"STATE": "NORMAL", "LIMIT_GIB": DEFAULT_LIMIT_GIB}
    if os.path.exists("/run/gcp-egress-guard.status"):
        for part in open("/run/gcp-egress-guard.status").read().split():
            if "=" in part:
                k, v = part.split("=", 1)
                guard[k] = v.strip('"')

    return {
        "name": NODE_NAME,
        "region": NODE_REGION,
        "spec": NODE_SPEC,
        "est_monthly_usd": EST_USD,
        "online": True,
        "tx_month_gib": round(tx_month_b / (1024**3), 3),
        "rx_month_gib": round(rx_month_b / (1024**3), 3),
        "tx_today_gib": round(tx_today_b / (1024**3), 3),
        "rx_today_gib": round(rx_today_b / (1024**3), 3),
        "limit_gib": float(guard.get("LIMIT_GIB", DEFAULT_LIMIT_GIB)),
        "guard_state": guard.get("STATE", "NORMAL"),
        "mem": run("free -m | awk '/^Mem:/{printf \"%s/%s MB\", $3, $2}'"),
        "disk": run("df -h / | awk 'NR==2{printf \"%s / %s (%s)\", $3, $2, $5}'"),
        "uptime": run("uptime -p"),
        "ip_info": get_ip_info(),
        "wg": get_wg_status(),
        "latencies": get_latencies(),
        "ts": int(time.time()),
    }


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        data = json.dumps(get_metrics()).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_HEAD(self):
        self.send_response(200)
        self.end_headers()

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    http.server.ThreadingHTTPServer((BIND_HOST, PORT), Handler).serve_forever()
