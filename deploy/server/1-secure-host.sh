#!/bin/bash
# Step 1 of 3: secure a fresh Ubuntu server before anything else is installed.
#
#   sudo bash deploy/server/1-secure-host.sh
#
# Run it as your own admin account (one with sudo and an SSH key), not as
# root. It:
#   - installs every pending update, and turns on automatic security updates;
#   - turns on the firewall, allowing only SSH, HTTP and HTTPS in;
#   - installs fail2ban, which blocks addresses that keep failing SSH logins;
#   - makes SSH accept keys only and refuse root, but only once it has
#     checked that your account has a key, so it cannot lock you out.
#
# Safe to run again. See deploy/server/README.md.
set -euo pipefail

say() { printf '\n== %s ==\n' "$*"; }
die() { printf 'error: %s\n' "$*" >&2; exit 1; }

[ "$(id -u)" -eq 0 ] || die "run this with sudo"
. /etc/os-release
[ "${ID:-}" = ubuntu ] && [ "${VERSION_ID%%.*}" -ge 24 ] \
  || die "this needs Ubuntu 24.04 LTS or newer (found ${PRETTY_NAME:-unknown})"

ADMIN="${SUDO_USER:-}"
export DEBIAN_FRONTEND=noninteractive
APT_OPTS=(-y -o Dpkg::Options::=--force-confdef -o Dpkg::Options::=--force-confold)

say "updates"
apt-get update -q
apt-get "${APT_OPTS[@]}" full-upgrade
apt-get "${APT_OPTS[@]}" install ufw fail2ban unattended-upgrades openssh-server

# Security updates install themselves daily. The server is not rebooted
# automatically; README.md says how to see when a reboot is waiting.
cat > /etc/apt/apt.conf.d/20auto-upgrades <<'EOF'
APT::Periodic::Update-Package-Lists "1";
APT::Periodic::Unattended-Upgrade "1";
EOF
echo "  automatic security updates on"

say "firewall"
ufw default deny incoming >/dev/null
ufw default allow outgoing >/dev/null   # CAS ticket checks, SMTP, updates
ufw allow OpenSSH >/dev/null
ufw allow 80/tcp >/dev/null             # certificate renewal, redirect to HTTPS
ufw allow 443/tcp >/dev/null
ufw --force enable >/dev/null
ufw status | sed 's/^/  /'

say "fail2ban"
# Ubuntu's package turns the sshd jail on by default.
systemctl enable --now fail2ban >/dev/null 2>&1
echo "  $(systemctl is-active fail2ban)"

say "ssh"
HARDENING=/etc/ssh/sshd_config.d/01-agora-hardening.conf
admin_home=""
[ -n "$ADMIN" ] && [ "$ADMIN" != root ] && admin_home=$(getent passwd "$ADMIN" | cut -d: -f6)
if [ -n "$admin_home" ] && [ -s "$admin_home/.ssh/authorized_keys" ]; then
  # 01- so it is read before Ubuntu's own 50-cloud-init.conf: sshd keeps the
  # first value it sees for each setting, and cloud images turn passwords on
  # in that file.
  cat > "$HARDENING" <<'EOF'
# Written by deploy/server/1-secure-host.sh
PermitRootLogin no
PasswordAuthentication no
KbdInteractiveAuthentication no
PubkeyAuthentication yes
X11Forwarding no
MaxAuthTries 4
EOF
  mkdir -p /run/sshd                     # sshd -t needs it on socket-activated ssh
  if sshd -t; then
    systemctl try-reload-or-restart ssh
    echo "  keys only, root login refused (your open session stays connected)"
  else
    rm -f "$HARDENING"
    die "the SSH settings did not validate; nothing was changed"
  fi
else
  echo "  SKIPPED: no SSH key found for '${ADMIN:-root}'."
  echo "  Add your public key to ~/.ssh/authorized_keys of a sudo account,"
  echo "  log in as that account, and run this script again (README.md, step 1)."
fi

say "done"
if [ -f /var/run/reboot-required ]; then
  echo "  The updates need a reboot: sudo reboot   (then continue with step 4 in README.md)"
else
  echo "  Next: sudo bash deploy/server/2-install-agora.sh --domain <host> --email <you>"
fi
