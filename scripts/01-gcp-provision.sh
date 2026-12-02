#!/usr/bin/env bash
# Step 1: Create pre-discount GCP budget alert, firewall rules, and US + optional Tokyo VPS
set -euo pipefail

PROJECT_ID="${PROJECT_ID:?Please export PROJECT_ID=your-gcp-project-id}"
BILLING_ACCOUNT="${BILLING_ACCOUNT:?Please export BILLING_ACCOUNT=XXXXXX-XXXXXX-XXXXXX}"
SSH_PUBKEY_PATH="${SSH_PUBKEY_PATH:-$HOME/.ssh/id_ed25519_gcp.pub}"
BUDGET_USD="${BUDGET_USD:-35}"
CREATE_TOKYO="${CREATE_TOKYO:-1}"

if [ ! -f "$SSH_PUBKEY_PATH" ]; then
  echo "SSH public key not found at $SSH_PUBKEY_PATH" >&2
  exit 1
fi
PUBKEY=$(cat "$SSH_PUBKEY_PATH")

echo "=== [1/5] Enabling required GCP APIs ==="
gcloud config set project "$PROJECT_ID" --quiet
gcloud services enable \
  compute.googleapis.com \
  billingbudgets.googleapis.com \
  drive.googleapis.com \
  --project="$PROJECT_ID" --quiet

echo "=== [2/5] Creating \$${BUDGET_USD}/mo pre-discount budget guardrail ==="
gcloud billing budgets create \
  --billing-account="$BILLING_ACCOUNT" \
  --display-name="monthly-${BUDGET_USD}-pre-discount-guardrail" \
  --budget-amount="${BUDGET_USD}USD" \
  --credit-types-treatment="exclude-all-credits" \
  --threshold-rule=percent=0.50,basis=current-spend \
  --threshold-rule=percent=0.80,basis=current-spend \
  --threshold-rule=percent=1.00,basis=current-spend \
  --quiet || echo "Budget may already exist, continuing..."

echo "=== [3/5] Ensuring minimal VPC firewall rules ==="
gcloud compute firewall-rules describe default-allow-http --project="$PROJECT_ID" >/dev/null 2>&1 || \
  gcloud compute firewall-rules create default-allow-http \
    --project="$PROJECT_ID" --allow=tcp:80 --target-tags=http-server --source-ranges=0.0.0.0/0 --quiet

gcloud compute firewall-rules describe default-allow-https --project="$PROJECT_ID" >/dev/null 2>&1 || \
  gcloud compute firewall-rules create default-allow-https \
    --project="$PROJECT_ID" --allow=tcp:443,udp:443 --target-tags=https-server --source-ranges=0.0.0.0/0 --quiet

gcloud compute firewall-rules describe allow-tailscale-udp --project="$PROJECT_ID" >/dev/null 2>&1 || \
  gcloud compute firewall-rules create allow-tailscale-udp \
    --project="$PROJECT_ID" --allow=udp:41641 --source-ranges=0.0.0.0/0 --quiet

gcloud compute firewall-rules describe allow-wireguard-udp --project="$PROJECT_ID" >/dev/null 2>&1 || \
  gcloud compute firewall-rules create allow-wireguard-udp \
    --project="$PROJECT_ID" --allow=udp:51820 --source-ranges=0.0.0.0/0 --quiet

echo "=== [4/5] Creating US Oregon primary VPS (e2-medium, 30GB SSD, STANDARD tier) ==="
gcloud compute instances create personal-vps-us \
  --project="$PROJECT_ID" \
  --zone="us-west1-b" \
  --machine-type="e2-medium" \
  --image-family="ubuntu-2404-lts-amd64" \
  --image-project="ubuntu-os-cloud" \
  --boot-disk-type="pd-balanced" \
  --boot-disk-size="30GB" \
  --network-tier="STANDARD" \
  --tags="http-server,https-server" \
  --metadata="enable-oslogin=FALSE,ssh-keys=ubuntu:${PUBKEY}" \
  --quiet

if [ "$CREATE_TOKYO" = "1" ]; then
  echo "=== [5/5] Creating Tokyo lean exit node (e2-micro, 10GB standard disk, STANDARD tier) ==="
  gcloud compute instances create vpn-tokyo-jp \
    --project="$PROJECT_ID" \
    --zone="asia-northeast1-a" \
    --machine-type="e2-micro" \
    --image-family="ubuntu-2404-lts-amd64" \
    --image-project="ubuntu-os-cloud" \
    --boot-disk-type="pd-standard" \
    --boot-disk-size="10GB" \
    --network-tier="STANDARD" \
    --metadata="enable-oslogin=FALSE,ssh-keys=ubuntu:${PUBKEY}" \
    --quiet
fi

echo "=== Done! Instances ==="
gcloud compute instances list --project="$PROJECT_ID"
