#!/bin/bash
# Step 3 of 3, and every update after it: put the latest code live.
#
#   sudo bash /home/agora/agora/deploy/server/3-deploy.sh [branch]
#
# Pulls the branch (default: the one the checkout is on), backs up the
# database if Agora is already running, builds a release from that exact
# commit, installs any new Python packages, then migrates, switches to it
# and restarts the workers (deploy/build-release.sh, deploy/activate-release.sh).
# It prints the command that switches back to the previous release.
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
as_agora() { sudo -u "$RUNAS" -H "$@"; }

[ -d "$CHECKOUT/.git" ] || die "no checkout at $CHECKOUT; run 2-install-agora.sh first"
[ -f "$ENV_FILE" ] || die "no $ENV_FILE; run 2-install-agora.sh first"
if grep -qE '^[A-Z_]+=.*replace-me' "$ENV_FILE"; then
  grep -nE '^[A-Z_]+=.*replace-me' "$ENV_FILE" | cut -d= -f1 | sed 's/^/  still a placeholder: line /' >&2
  die "fill in the email settings in $ENV_FILE first (README.md, step 5)"
fi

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

bash "$RELEASE/deploy/activate-release.sh" "$RELEASE"
systemctl start agora-live-sessions.timer

say "health"
PROBE_HOST=$(sed -n 's/^AGORA_PROBE_HOST=//p' "$ENV_FILE" | tr -d '"')
# Through nginx on this machine, as activate-release.sh does: some networks
# do not let a server reach its own public address.
code=$(curl -sS -o /dev/null -w '%{http_code}' --max-time 10 \
  --resolve "$PROBE_HOST:443:127.0.0.1" "https://$PROBE_HOST/health/ready/" || true)
if [ "$code" = 200 ]; then
  echo "  ready: the database and Redis answer"
else
  echo "  NOT READY (HTTP $code). See README.md, Troubleshooting:"
  echo "  sudo journalctl -u 'agora-web@*' -n 50 --no-pager"
  exit 1
fi
