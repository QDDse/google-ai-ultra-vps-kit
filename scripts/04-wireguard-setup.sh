#!/usr/bin/env bash
# Step 4: Set up standard Linux kernel WireGuard (wg0) + terminal QR code + optional Tailscale forwarding
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive

WG_SUBNET="${WG_SUBNET:-10.8.0}"         # Use 10.8.0 on US, 10.9.0 on Tokyo
ENDPOINT_IP="${ENDPOINT_IP:?Please set ENDPOINT_IP=<public-ip-of-this-vps>}"
ENABLE_TS_FWD="${ENABLE_TS_FWD:-0}"      # Set 1 on Tokyo to forward wg0 -> tailscale0 -> US services

apt-get install -y -qq wireguard qrencode >/dev/null
IFACE=$(ip route get 1.1.1.1 | awk '{for(i=1;i<=NF;i++) if($i=="dev") {print $(i+1); exit}}')

mkdir -p /etc/wireguard
chmod 700 /etc/wireguard
if [ ! -f /etc/wireguard/server_private.key ]; then
  wg genkey | tee /etc/wireguard/server_private.key | wg pubkey > /etc/wireguard/server_public.key
  wg genkey | tee /etc/wireguard/client_private.key | wg pubkey > /etc/wireguard/client_public.key
  chmod 600 /etc/wireguard/*.key
fi

SRV_PRIV=$(cat /etc/wireguard/server_private.key)
SRV_PUB=$(cat /etc/wireguard/server_public.key)
CLI_PRIV=$(cat /etc/wireguard/client_private.key)
CLI_PUB=$(cat /etc/wireguard/client_public.key)

EXTRA_POSTUP=""
EXTRA_POSTDOWN=""
if [ "$ENABLE_TS_FWD" = "1" ]; then
  EXTRA_POSTUP="PostUp = iptables -t nat -A POSTROUTING -s ${WG_SUBNET}.0/24 -o tailscale0 -j MASQUERADE"
  EXTRA_POSTDOWN="PostDown = iptables -t nat -D POSTROUTING -s ${WG_SUBNET}.0/24 -o tailscale0 -j MASQUERADE"
fi

cat > /etc/wireguard/wg0.conf << EOF
[Interface]
Address = ${WG_SUBNET}.1/24
ListenPort = 51820
PrivateKey = ${SRV_PRIV}
MTU = 1380
PostUp = iptables -t nat -A POSTROUTING -s ${WG_SUBNET}.0/24 -o ${IFACE} -j MASQUERADE
${EXTRA_POSTUP}
PostDown = iptables -t nat -D POSTROUTING -s ${WG_SUBNET}.0/24 -o ${IFACE} -j MASQUERADE
${EXTRA_POSTDOWN}

[Peer]
PublicKey = ${CLI_PUB}
AllowedIPs = ${WG_SUBNET}.2/32
EOF
chmod 600 /etc/wireguard/wg0.conf

ufw allow 51820/udp comment 'WireGuard' >/dev/null
ufw allow in on wg0 comment 'WireGuard internal' >/dev/null
ufw route allow in on wg0 out on "$IFACE" comment 'WireGuard NAT' >/dev/null
if [ "$ENABLE_TS_FWD" = "1" ]; then
  ufw route allow in on wg0 out on tailscale0 comment 'WireGuard to Tailscale' >/dev/null
fi

systemctl enable --now wg-quick@wg0

CLIENT_CONF="[Interface]
PrivateKey = ${CLI_PRIV}
Address = ${WG_SUBNET}.2/32
DNS = 1.1.1.1
MTU = 1380

[Peer]
PublicKey = ${SRV_PUB}
AllowedIPs = 0.0.0.0/0
Endpoint = ${ENDPOINT_IP}:51820
PersistentKeepalive = 25"

echo "=== Scan this QR code in WireGuard or Shadowrocket (NEVER share!) ==="
printf "%s\n" "$CLIENT_CONF" | qrencode -t ansiutf8
