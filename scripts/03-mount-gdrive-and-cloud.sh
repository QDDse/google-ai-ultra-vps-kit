#!/usr/bin/env bash
# Step 3: Mount 20TB Google Drive via rclone + deploy private FileBrowser (:8080) & WebDAV (:8082)
# Prerequisite: ~/.config/rclone/rclone.conf with a [gdrive] remote already authorized.
set -euo pipefail

US_TS_IP="${US_TS_IP:?Please set US_TS_IP=<your-vps-tailscale-ip>}"
WG_IP="${WG_IP:-10.8.0.1}"
RCLONE_CONF="/home/ubuntu/.config/rclone/rclone.conf"

if [ ! -f "$RCLONE_CONF" ]; then
  echo "Missing $RCLONE_CONF — run 'rclone authorize drive' first." >&2
  exit 1
fi

echo "=== [1/4] Installing latest rclone & enabling FUSE user_allow_other ==="
curl -fsSL https://rclone.org/install.sh | sudo bash
sudo sed -i 's/^#user_allow_other/user_allow_other/' /etc/fuse.conf
grep -q '^user_allow_other' /etc/fuse.conf || echo 'user_allow_other' | sudo tee -a /etc/fuse.conf >/dev/null
sudo mkdir -p /mnt/gdrive /var/cache/rclone /var/cache/rclone-webdav
sudo chown -R ubuntu:ubuntu /mnt/gdrive /var/cache/rclone /var/cache/rclone-webdav

echo "=== [2/4] Setting up rclone-gdrive systemd mount (8GB VFS cache cap) ==="
sudo tee /etc/systemd/system/rclone-gdrive.service >/dev/null << 'SVC'
[Unit]
Description=Rclone Mount for Google Drive (20TB Personal Cloud)
After=network-online.target
Wants=network-online.target

[Service]
Type=notify
User=ubuntu
Group=ubuntu
ExecStartPre=-/bin/fusermount3 -uz /mnt/gdrive
ExecStart=/usr/bin/rclone mount gdrive: /mnt/gdrive \
  --config /home/ubuntu/.config/rclone/rclone.conf \
  --allow-other \
  --umask 002 \
  --cache-dir /var/cache/rclone \
  --vfs-cache-mode full \
  --vfs-cache-max-size 8G \
  --vfs-cache-max-age 24h \
  --vfs-write-back 5s \
  --vfs-read-chunk-size 32M \
  --vfs-read-chunk-size-limit 256M \
  --buffer-size 16M \
  --dir-cache-time 12h \
  --poll-interval 1m
ExecStop=/bin/fusermount3 -uz /mnt/gdrive
Restart=on-failure
RestartSec=10

[Install]
WantedBy=multi-user.target
SVC

sudo systemctl daemon-reload
sudo systemctl enable --now rclone-gdrive.service
sleep 2
df -h /mnt/gdrive

echo "=== [3/4] Deploying private FileBrowser (:8080) with rslave mount ==="
mkdir -p /home/ubuntu/personal-cloud/config /home/ubuntu/personal-cloud/database
cd /home/ubuntu/personal-cloud
FB_PASS=$(python3 -c "import secrets, string; a = string.ascii_letters + string.digits; print(''.join(secrets.choice(a) for _ in range(16)))")

cat > config/settings.json << 'JSON'
{
  "port": 80,
  "baseURL": "",
  "address": "",
  "log": "stdout",
  "database": "/database/filebrowser.db",
  "root": "/srv"
}
JSON

rm -f database/filebrowser.db
touch database/filebrowser.db
docker run --rm --user 1000:1000 \
  -v /home/ubuntu/personal-cloud/database/filebrowser.db:/database/filebrowser.db \
  -v /home/ubuntu/personal-cloud/config/settings.json:/config/settings.json \
  filebrowser/filebrowser:latest config init --database /database/filebrowser.db --locale zh-cn --root /srv >/dev/null
docker run --rm --user 1000:1000 \
  -v /home/ubuntu/personal-cloud/database/filebrowser.db:/database/filebrowser.db \
  filebrowser/filebrowser:latest users add admin "$FB_PASS" --perm.admin --locale zh-cn --database /database/filebrowser.db >/dev/null

cat > docker-compose.yml << YAML
services:
  filebrowser:
    image: filebrowser/filebrowser:latest
    container_name: personal-cloud
    restart: unless-stopped
    user: "1000:1000"
    ports:
      - "${US_TS_IP}:8080:80"
    volumes:
      - type: bind
        source: /mnt/gdrive
        target: /srv
        bind:
          propagation: rslave
      - /home/ubuntu/personal-cloud/database/filebrowser.db:/database/filebrowser.db
      - /home/ubuntu/personal-cloud/config/settings.json:/config/settings.json
YAML
docker compose up -d

echo "=== [4/4] Deploying private WebDAV (:8082, UFW-protected) ==="
WD_PASS=$(python3 -c "import secrets, string; a = string.ascii_letters + string.digits; print(''.join(secrets.choice(a) for _ in range(16)))")
sudo tee /etc/rclone-webdav.env >/dev/null << EOF
WEBDAV_USER=admin
WEBDAV_PASS=${WD_PASS}
EOF
sudo chmod 600 /etc/rclone-webdav.env

sudo tee /etc/systemd/system/rclone-webdav.service >/dev/null << 'SVC'
[Unit]
Description=Rclone Private WebDAV for 20TB Google Drive (Tailscale & WireGuard only)
After=network-online.target tailscaled.service

[Service]
Type=simple
User=ubuntu
Group=ubuntu
EnvironmentFile=/etc/rclone-webdav.env
ExecStart=/usr/bin/rclone serve webdav gdrive: \
  --config /home/ubuntu/.config/rclone/rclone.conf \
  --addr 0.0.0.0:8082 \
  --user ${WEBDAV_USER} \
  --pass ${WEBDAV_PASS} \
  --cache-dir /var/cache/rclone-webdav \
  --vfs-cache-mode writes \
  --vfs-cache-max-size 4G \
  --dir-cache-time 12h \
  --poll-interval 1m
Restart=always
RestartSec=10

[Install]
WantedBy=multi-user.target
SVC

sudo systemctl daemon-reload
sudo systemctl enable --now rclone-webdav.service

echo "=== Cloud & WebDAV Ready (save these credentials securely!) ==="
echo "FileBrowser : http://${US_TS_IP}:8080  (admin / ${FB_PASS})"
echo "WebDAV      : http://${US_TS_IP}:8082  (admin / ${WD_PASS})"
