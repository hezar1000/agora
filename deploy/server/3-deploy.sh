#!/bin/bash
# Step 3 of 3, and every update after it: put the latest code live.
#
#   sudo bash /home/agora/agora/deploy/server/3-deploy.sh [branch]
#
# Pulls the branch (default: the one the checkout is on). Stops, changing
# nothing, if this version of .env.example has settings that
# /etc/agora/agora.env does not, and shows the lines to add. Backs up the
# database if Agora is already running, builds a release from that exact
# commit and installs any new Python packages. Brings the server's copies of
# the nginx site, systemd units and helper scripts up to date with that
# release, then migrates, switches to it and restarts the workers
# (deploy/build-release.sh, deploy/activate-release.sh). It prints the
# command that switches back to the previous release.
#
# See deploy/server/README.md.
set -euo pipefail
cd /

say() { printf '\n== %s ==\n' "$*"; }
die() { printf 'error: %s\n' "$*" >&2; exit 1; }

[ "$(id -u)" -eq 0 ] || die "run this with sudo"

RUNAS=agora
CHECKOUT=/home/agora/agora
RELEASES=/home/agora/agora-releases
VENV=/home/agora/venv
LINK=/srv/agora/current
ENV_FILE=/etc/agora/agora.env
NGINX_SITE=/etc/nginx/sites-available/agora.conf
as_agora() { sudo -u "$RUNAS" -H "$@"; }
# nginx cannot listen on [::] on a server with IPv6 switched off, so the site
# is made without its IPv6 lines there, as 2-install-agora.sh made it.
without_ipv6_if_off() { if [ -d /proc/sys/net/ipv6 ]; then cat; else sed '/listen \[::\]/d'; fi; }

[ -d "$CHECKOUT/.git" ] || die "no checkout at $CHECKOUT; run 2-install-agora.sh first"
[ -f "$ENV_FILE" ] || die "no $ENV_FILE; run 2-install-agora.sh first"
if grep -qE '^[A-Z_]+=.*replace-me' "$ENV_FILE"; then
  grep -nE '^[A-Z_]+=.*replace-me' "$ENV_FILE" | cut -d= -f1 | sed 's/^/  still a placeholder: line /' >&2
  die "fill in the email settings in $ENV_FILE first (README.md, step 5)"
fi
# The hostname the install script was given; the nginx site is made for it.
DOMAIN=$(sed -n 's/^AGORA_PROBE_HOST=//p' "$ENV_FILE" | tr -d '"')
[ -n "$DOMAIN" ] || die "AGORA_PROBE_HOST is missing from $ENV_FILE"

BRANCH="${1:-$(as_agora git -C "$CHECKOUT" rev-parse --abbrev-ref HEAD)}"

say "code ($BRANCH)"
as_agora git -C "$CHECKOUT" fetch --quiet --prune origin
as_agora git -C "$CHECKOUT" checkout --quiet "$BRANCH"
as_agora git -C "$CHECKOUT" pull --quiet --ff-only origin "$BRANCH"
SHA=$(as_agora git -C "$CHECKOUT" rev-parse --short=8 HEAD)
echo "  $(as_agora git -C "$CHECKOUT" log -1 --format='%h %s')"

if [ "$(readlink -f "$LINK" 2>/dev/null || true)" = "$RELEASES/release-$SHA" ]; then
  echo "  $SHA is already live; nothing to do"
  exit 0
fi

say "settings"
# A setting this version expects but the settings file lacks would make the
# workers refuse to start (or quietly use a default). Stop now, while nothing
# has changed and the live site is untouched, and show what to add.
missing=$(python3 - "$CHECKOUT/.env.example" "$ENV_FILE" <<'PY'
import re, sys
example, current = (open(p).read().splitlines() for p in sys.argv[1:])
have = {m.group(1) for line in current if (m := re.match(r"([A-Z][A-Z0-9_]*)=", line))}
comment = []
for line in example:
    m = re.match(r"([A-Z][A-Z0-9_]*)=", line)
    if m and m.group(1) not in have:
        print("\n".join(comment + [line]))
        print()
    comment = comment + [line] if line.startswith("#") and not line.startswith("# ----") else []
PY
)
if [ -n "$missing" ]; then
  echo "  This version adds settings that $ENV_FILE does not have yet."
  echo "  Add these lines to it (sudo nano $ENV_FILE), changing the value"
  echo "  if you need to, then run this again. Nothing has been changed."
  echo
  printf '%s\n' "$missing" | sed 's/^/      /'
  echo "  See README.md, \"Adding a new setting\"."
  exit 1
fi
echo "  $ENV_FILE has every setting this version uses"

if [ -L "$LINK" ]; then
  say "backup"
  # Migrations are not undone by switching back to an older release, so a
  # backup from just before them is the way back.
  /usr/local/sbin/agora-backup | sed 's/^/  /'
fi

say "build"
TARBALL="$RELEASES/agora-$SHA.tar"
as_agora git -C "$CHECKOUT" archive -o "$TARBALL" "$SHA"
bash "$CHECKOUT/deploy/build-release.sh" "$SHA" "$TARBALL" | sed 's/^/  /'
RELEASE="$RELEASES/release-$SHA"

say "python packages"
as_agora "$VENV/bin/pip" install --quiet -r "$RELEASE/requirements_new.txt"
echo "  ok"

say "server config"
# The server runs copies of these files from the repository. Bring each copy
# up to date with the release being deployed, so new code never runs under
# old units or an old nginx site. Edit them in the repository, not on the
# server: a copy edited here is replaced on the next deploy.
changed=0
units_changed=0
timers_changed=()
sync_file() {  # sync_file SOURCE TARGET MODE: install SOURCE as TARGET if they differ
  if cmp -s "$1" "$2"; then return 1; fi
  install -o root -g root -m "$3" "$1" "$2"
  echo "  updated $2"
  changed=1
}
for unit in agora-web@.service agora-web.target agora-live-sessions.service agora-live-sessions.timer; do
  if sync_file "$RELEASE/deploy/systemd/$unit" "/etc/systemd/system/$unit" 0644; then
    units_changed=1
    case "$unit" in *.timer) timers_changed+=("$unit") ;; esac
  fi
done
for unit in agora-backup.service agora-backup.timer; do
  if sync_file "$RELEASE/deploy/server/$unit" "/etc/systemd/system/$unit" 0644; then
    units_changed=1
    case "$unit" in *.timer) timers_changed+=("$unit") ;; esac
  fi
done
sync_file "$RELEASE/deploy/server/agora-backup" /usr/local/sbin/agora-backup 0755 || true
sync_file "$RELEASE/deploy/server/agora-manage" /usr/local/sbin/agora-manage 0755 || true
if [ "$units_changed" -eq 1 ]; then
  systemctl daemon-reload
  # A timer only picks up a new schedule when it is restarted. The workers
  # are restarted below, on their new unit files.
  for timer in "${timers_changed[@]}"; do systemctl restart "$timer"; done
fi

rendered=$(mktemp)
trap 'rm -f "$rendered"' EXIT
sed "s/agora\.example\.edu/$DOMAIN/g" "$RELEASE/deploy/nginx.conf" | without_ipv6_if_off > "$rendered"
if ! cmp -s "$rendered" "$NGINX_SITE"; then
  cp -p "$NGINX_SITE" "$NGINX_SITE.previous"
  install -o root -g root -m 0644 "$rendered" "$NGINX_SITE"
  if nginx -t -q 2>/dev/null; then
    systemctl reload nginx
    echo "  updated $NGINX_SITE (the old one is $NGINX_SITE.previous)"
    changed=1
  else
    cp -p "$NGINX_SITE.previous" "$NGINX_SITE"
    nginx -t
    die "the new nginx site failed nginx's check; the old one is still in use and nothing went live"
  fi
fi
[ "$changed" -eq 1 ] || echo "  all up to date"

bash "$RELEASE/deploy/activate-release.sh" "$RELEASE"
systemctl start agora-live-sessions.timer

say "health"
# Through nginx on this machine, as activate-release.sh does: some networks
# do not let a server reach its own public address.
code=$(curl -sS -o /dev/null -w '%{http_code}' --max-time 10 \
  --resolve "$DOMAIN:443:127.0.0.1" "https://$DOMAIN/health/ready/" || true)
if [ "$code" = 200 ]; then
  echo "  ready: the database and Redis answer"
else
  echo "  NOT READY (HTTP $code). See README.md, Troubleshooting:"
  echo "  sudo journalctl -u 'agora-web@*' -n 50 --no-pager"
  exit 1
fi
