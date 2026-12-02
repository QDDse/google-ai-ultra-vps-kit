#!/usr/bin/env bash
# Step 2: Harden Ubuntu 24.04 VPS, enable BBR + Swap + Tailscale + optional Docker + hard egress guard
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive

INSTALL_DOCKER="${INSTALL_DOCKER:-1}"
SWAP_SIZE="${SWAP_SIZE:-2G}"
LIMIT_GIB="${LIMIT_GIB:-115}"

echo "=== [1/6] Installing core packages ==="
apt-get update -qq
apt-get install -y -qq \
  vnstat ufw fail2ban git curl wget jq htop tmux ripgrep \
  fuse3 iproute2 ca-certificates gnupg unzip python3 unattended-upgrades

echo "=== [2/6] Configuring ${SWAP_SIZE} Swap ==="
if [ ! -f /swapfile ]; then
  fallocate -l "$SWAP_SIZE" /swapfile
  chmod 600 /swapfile
  mkswap /swapfile
  swapon /swapfile
  grep -q '^/swapfile ' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi

echo "=== [3/6] Enabling TCP BBR + fq + IP forwarding ==="
cat > /etc/sysctl.d/99-vps-tuning.conf << 'EOF'
net.core.default_qdisc = fq
net.ipv4.tcp_congestion_control = bbr
net.ipv4.ip_forward = 1
net.ipv6.conf.all.forwarding = 1
vm.swappiness = 10
EOF
sysctl --system >/dev/null

echo "=== [4/6] Installing Tailscale (and optional Docker) ==="
if [ "$INSTALL_DOCKER" = "1" ] && ! command -v docker >/dev/null 2>&1; then
  install -m 0755 -d /etc/apt/keyrings
  curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
  chmod a+r /etc/apt/keyrings/docker.asc
  echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu $(. /etc/os-release && echo "$VERSION_CODENAME") stable" \
    > /etc/apt/sources.list.d/docker.list
  apt-get update -qq
  apt-get install -y -qq docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
  usermod -aG docker ubuntu
  systemctl enable --now docker
fi

if ! command -v tailscale >/dev/null 2>&1; then
  curl -fsSL https://tailscale.com/install.sh | sh >/dev/null
fi
systemctl enable --now tailscaled

IFACE=$(ip route get 1.1.1.1 | awk '{for(i=1;i<=NF;i++) if($i=="dev") {print $(i+1); exit}}')
if command -v ethtool >/dev/null 2>&1; then
  ethtool -K "$IFACE" rx-udp-gro-forwarding on rx-gro-list off 2>/dev/null || true
fi

echo "=== [5/6] Hardening SSH, Fail2Ban & UFW ==="
cat > /etc/ssh/sshd_config.d/99-hardening.conf << 'EOF'
PasswordAuthentication no
KbdInteractiveAuthentication no
PermitRootLogin no
PubkeyAuthentication yes
EOF
sshd -t
systemctl reload ssh
systemctl enable --now fail2ban

ufw default deny incoming
ufw default allow outgoing
ufw allow 22/tcp comment 'SSH'
if [ "$INSTALL_DOCKER" = "1" ]; then
  ufw allow 80/tcp comment 'HTTP'
  ufw allow 443/tcp comment 'HTTPS'
  ufw allow 443/udp comment 'QUIC'
fi
ufw allow 41641/udp comment 'Tailscale'
ufw allow in on tailscale0 comment 'Tailscale internal'
ufw route allow in on tailscale0 out on "$IFACE" comment 'Tailscale Exit Node'
ufw --force enable

echo "=== [6/6] Installing ${LIMIT_GIB} GiB Hard Egress Guard (tc HTB) ==="
systemctl enable --now vnstat
vnstat --add -i "$IFACE" >/dev/null 2>&1 || true

cat > /usr/local/sbin/gcp-egress-guard.sh << GUARD_EOF
#!/usr/bin/env bash
set -euo pipefail

LIMIT_GIB="\${LIMIT_GIB:-${LIMIT_GIB}}"
IFACE=\$(ip route get 1.1.1.1 | awk '{for(i=1;i<=NF;i++) if(\$i=="dev") {print \$(i+1); exit}}')
STATUS_FILE="/run/gcp-egress-guard.status"
LOG_FILE="/var/log/gcp-egress-guard.log"

read -r TX_BYTES TX_GIB < <(
  vnstat -i "\$IFACE" --json m 2>/dev/null | python3 -c '
import sys, json
try:
    d = json.load(sys.stdin)
    months = d["interfaces"][0]["traffic"]["month"]
    tx = months[-1]["tx"] if months else 0
except Exception:
    tx = 0
print(tx, f"{tx / (1024**3):.2f}")
'
)

LIMIT_BYTES=\$(( LIMIT_GIB * 1024 * 1024 * 1024 ))
NOW=\$(date '+%Y-%m-%d %H:%M:%S')

if [ "\$TX_BYTES" -ge "\$LIMIT_BYTES" ]; then
  if ! tc qdisc show dev "\$IFACE" | grep -q "htb 1:"; then
    tc qdisc del dev "\$IFACE" root 2>/dev/null || true
    tc qdisc add dev "\$IFACE" root handle 1: htb default 20
    tc class add dev "\$IFACE" parent 1: classid 1:1 htb rate 100mbit
    # Keep SSH (22) and Tailscale (41641) responsive so management is never locked out
    tc class add dev "\$IFACE" parent 1:1 classid 1:10 htb rate 10mbit ceil 10mbit prio 1
    # Cap all other egress to 128 kbit/s (~1.3 GiB/day max)
    tc class add dev "\$IFACE" parent 1:1 classid 1:20 htb rate 128kbit ceil 128kbit prio 2
    tc filter add dev "\$IFACE" protocol ip parent 1:0 prio 1 u32 match ip sport 22 0xffff flowid 1:10
    tc filter add dev "\$IFACE" protocol ip parent 1:0 prio 1 u32 match ip sport 41641 0xffff flowid 1:10
    echo "[\$NOW] THROTTLED: \${TX_GIB} GiB >= \${LIMIT_GIB} GiB on \$IFACE" >> "\$LOG_FILE"
  fi
  echo "STATE=THROTTLED TX_GIB=\${TX_GIB} LIMIT_GIB=\${LIMIT_GIB} IFACE=\${IFACE} UPDATED=\"\${NOW}\"" > "\$STATUS_FILE"
else
  if tc qdisc show dev "\$IFACE" | grep -q "htb 1:"; then
    tc qdisc replace dev "\$IFACE" root fq
    echo "[\$NOW] RESTORED: \${TX_GIB} GiB < \${LIMIT_GIB} GiB on \$IFACE" >> "\$LOG_FILE"
  fi
  echo "STATE=NORMAL TX_GIB=\${TX_GIB} LIMIT_GIB=\${LIMIT_GIB} IFACE=\${IFACE} UPDATED=\"\${NOW}\"" > "\$STATUS_FILE"
fi
GUARD_EOF
chmod 755 /usr/local/sbin/gcp-egress-guard.sh

cat > /etc/systemd/system/gcp-egress-guard.service << 'EOF'
[Unit]
Description=GCP Standard Tier Hard Egress Guard
After=network-online.target vnstat.service

[Service]
Type=oneshot
ExecStart=/usr/local/sbin/gcp-egress-guard.sh
EOF

cat > /etc/systemd/system/gcp-egress-guard.timer << 'EOF'
[Unit]
Description=Run GCP Egress Guard every 5 minutes

[Timer]
OnBootSec=1min
OnUnitActiveSec=5min
Unit=gcp-egress-guard.service

[Install]
WantedBy=timers.target
EOF

systemctl daemon-reload
systemctl enable --now gcp-egress-guard.timer
/usr/local/sbin/gcp-egress-guard.sh

echo "=== Hardening & Egress Guard Complete ==="
cat /run/gcp-egress-guard.status
