#!/usr/bin/env bash
# Key-only SSH logins. Refuses to run when no key is installed, so it cannot lock the door.
set -euo pipefail

user_home="$(getent passwd "${SUDO_USER:-root}" | cut -d: -f6)"
if ! grep -qE '^(ssh-|ecdsa-)' "${user_home}/.ssh/authorized_keys" 2>/dev/null; then
  echo "No SSH key in ${user_home}/.ssh/authorized_keys; password login stays on." >&2
  exit 1
fi

main=/etc/ssh/sshd_config
conf=/etc/ssh/sshd_config.d/00-vlookup-hardening.conf
mkdir -p "$(dirname "$conf")"
cat > "$conf" <<'EOF'
PasswordAuthentication no
KbdInteractiveAuthentication no
PermitRootLogin prohibit-password
EOF

# sshd keeps the first value it reads, so the file must be included at the top. Some images
# have no Include line at all, and then every file in sshd_config.d is silently ignored.
if [ "$(head -n 1 "$main")" != "Include $conf" ]; then
  [ -f "$main.before-vlookup" ] || cp -p "$main" "$main.before-vlookup"
  sed -i "1i Include $conf" "$main"
fi

if ! sshd -t; then
  sed -i "1{\|^Include $conf\$|d}" "$main"
  rm -f "$conf"
  echo "sshd rejected the new settings; removed them." >&2
  exit 1
fi
systemctl reload ssh 2>/dev/null || systemctl reload sshd

# Captured first: with pipefail, "sshd -T | grep -q" fails when grep stops reading early.
effective="$(sshd -T 2>/dev/null)"
if ! grep -qx 'passwordauthentication no' <<<"$effective"; then
  echo "Password login is still enabled; check /etc/ssh/sshd_config." >&2
  exit 1
fi
echo "SSH password login is off."
