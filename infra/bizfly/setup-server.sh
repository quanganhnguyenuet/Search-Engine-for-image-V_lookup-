#!/usr/bin/env bash
set -euo pipefail

cd /opt/vlookup-db
mkdir -p qdrant_data snapshots

# 1. 4 GB swap on the SSD for the 2 GB RAM plan.
if ! swapon --show | grep -q '/swapfile'; then
  echo "==> Creating 4 GB swapfile on SSD..."
  fallocate -l 4G /swapfile || dd if=/dev/zero of=/swapfile bs=1M count=4096
  chmod 600 /swapfile
  mkswap /swapfile
  swapon /swapfile
  if ! grep -q '/swapfile' /etc/fstab; then
    echo '/swapfile none swap sw 0 0' >> /etc/fstab
  fi
  sysctl -w vm.swappiness=10 >/dev/null
  echo 'vm.swappiness=10' > /etc/sysctl.d/99-swappiness.conf
fi

# 2. Docker Engine + Compose plugin.
if ! command -v docker >/dev/null 2>&1; then
  echo "==> Installing Docker Engine..."
  export DEBIAN_FRONTEND=noninteractive
  apt-get update -qq
  apt-get install -y -qq ca-certificates curl gnupg openssl
  curl -fsSL https://get.docker.com | sh
  systemctl enable --now docker
fi

# 3. Qdrant API key, generated once.
if [ ! -f .env ]; then
  printf 'QDRANT_API_KEY=%s\n' "$(openssl rand -hex 24)" > .env
  chmod 600 .env
fi

# 4. Key-only SSH. Qdrant needs no firewall rule: it listens on the loopback only.
bash ./harden-ssh.sh

# 5. Start Qdrant.
echo "==> Starting Qdrant..."
docker compose up -d --remove-orphans

echo "==> Waiting for Qdrant..."
for _ in $(seq 1 60); do
  if curl -fsS http://127.0.0.1:6333/readyz >/dev/null 2>&1; then
    grep '^QDRANT_API_KEY=' .env
    exit 0
  fi
  sleep 1
done
echo "Qdrant did not become ready." >&2
docker logs --tail 30 vlookup-qdrant >&2
exit 1
