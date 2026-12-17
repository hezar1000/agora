#!/bin/bash
# Step 2 of 3: install Agora and everything it runs on.
#
#   sudo bash deploy/server/2-install-agora.sh \
#       --domain agora.example.edu --email you@example.edu \
#       [--repo https://github.com/hezar1000/agora.git] [--branch ubc-login]
#
#   --domain  the name people type to reach Agora; its DNS must already point
#             at this server, or the certificate request fails.
#   --email   where Let's Encrypt writes about certificate expiry.
#
# It installs PostgreSQL, Redis, nginx and Python; creates the `agora`
# service account (no password, no shell, no sudo); writes
# /etc/agora/agora.env from .env.example, filling in a database password,
# a Redis password and a Django secret key it generates, and the hostname;
# gets an HTTPS certificate; and installs the services and a nightly backup. It does not start Agora: fill in the email settings
# in /etc/agora/agora.env and put the SAML certificates in /etc/agora/saml
# (docs/DEPLOYING.md, "Sign-in with UBC CWL") first, then run 3-deploy.sh.
#
# Safe to run again: it never replaces /etc/agora/agora.env, the database
# or a certificate that already exist. See deploy/server/README.md.
set -euo pipefail
# Commands below run as the agora account, which cannot read your home
# folder; git refuses to run from a directory it cannot read.
cd /

say() { printf '\n== %s ==\n' "$*"; }
die() { printf 'error: %s\n' "$*" >&2; exit 1; }

DOMAIN="" EMAIL="" REPO="https://github.com/hezar1000/agora.git" BRANCH="ubc-login"
while [ $# -gt 0 ]; do
  case "$1" in
    --domain) DOMAIN="${2:-}"; shift 2 ;;
    --email)  EMAIL="${2:-}";  shift 2 ;;
    --repo)   REPO="${2:-}";   shift 2 ;;
    --branch) BRANCH="${2:-}"; shift 2 ;;
    *) die "unknown option: $1" ;;
  esac
done
[ "$(id -u)" -eq 0 ] || die "run this with sudo"
[[ "$DOMAIN" =~ ^[A-Za-z0-9]([A-Za-z0-9.-]*[A-Za-z0-9])?\.[A-Za-z]{2,}$ ]] \
  || die "--domain must be a hostname such as agora.example.edu"
[[ "$EMAIL" == *@*.* ]] || die "--email must be an email address"
. /etc/os-release
[ "${ID:-}" = ubuntu ] && [ "${VERSION_ID%%.*}" -ge 24 ] \
  || die "this needs Ubuntu 24.04 LTS or newer"

RUNAS=agora
HOME_DIR=/home/agora
CHECKOUT=$HOME_DIR/agora
VENV=$HOME_DIR/venv
DATA=$HOME_DIR/agora-data
ENV_FILE=/etc/agora/agora.env
WEBROOT=/var/www/letsencrypt
as_agora() { sudo -u "$RUNAS" -H "$@"; }
random_hex() { python3 -c 'import secrets; print(secrets.token_hex(32))'; }
# Some servers have IPv6 switched off in the kernel. nginx cannot listen on
# [::] there, and refuses to start with any site that asks it to, so the
# sites below drop their IPv6 lines on such a server.
ipv6_on() { [ -d /proc/sys/net/ipv6 ]; }
without_ipv6_if_off() { if ipv6_on; then cat; else sed '/listen \[::\]/d'; fi; }

say "packages"
export DEBIAN_FRONTEND=noninteractive
PACKAGES=(nginx postgresql redis-server python3 python3-venv git curl certbot ca-certificates)
apt-get update -q
if ! apt-get install -y -q "${PACKAGES[@]}" >/dev/null; then
  # nginx's own default site listens on [::]:80. Without IPv6, nginx cannot
  # start, and its package stops half-installed. Drop that line and finish.
  if ipv6_on || [ ! -f /etc/nginx/sites-available/default ]; then
    die "installing the packages failed"
  fi
  echo "  IPv6 is off: removing the IPv6 line from nginx's default site"
  sed -i '/listen \[::\]/d' /etc/nginx/sites-available/default
  dpkg --configure -a
  apt-get install -y -q "${PACKAGES[@]}" >/dev/null
fi
ipv6_on || echo "  IPv6 is off on this server: the nginx sites will listen on IPv4 only"
python3 -c 'import sys; raise SystemExit(sys.version_info < (3, 11))' \
  || die "Python 3.11 or newer is required"
echo "  ok"

say "service account"
# A system account: no password, no login shell, not in sudo. It owns the
# code and the uploads; the services that run as it are sandboxed further
# (deploy/systemd), so at run time it can write only uploads and its logs.
if ! id "$RUNAS" >/dev/null 2>&1; then
  adduser --system --group --home "$HOME_DIR" --shell /usr/sbin/nologin "$RUNAS" >/dev/null
fi
if id -nG "$RUNAS" | tr ' ' '\n' | grep -qxE 'sudo|admin|adm|root'; then
  die "the $RUNAS account must not be in an admin group: $(id -nG "$RUNAS")"
fi
chmod 0711 "$HOME_DIR"                    # nginx only passes through, to the static files
install -d -o "$RUNAS" -g "$RUNAS" -m 0750 "$HOME_DIR/agora-releases"
install -d -o "$RUNAS" -g "$RUNAS" -m 0755 "$DATA" "$DATA/staticfiles"
install -d -o "$RUNAS" -g "$RUNAS" -m 0750 "$DATA/media"
install -d -o "$RUNAS" -g "$RUNAS" -m 0755 /srv/agora
install -d -o "$RUNAS" -g "$RUNAS" -m 0750 /var/log/agora
install -d -o root -g "$RUNAS" -m 0750 /etc/agora
# UBC sign-in's key pair and the provider's certificate, root:agora 0640.
install -d -o root -g "$RUNAS" -m 0750 /etc/agora/saml
echo "  $RUNAS: $(id "$RUNAS")"

say "code"
if [ ! -d "$CHECKOUT/.git" ]; then
  as_agora git clone --quiet --branch "$BRANCH" "$REPO" "$CHECKOUT"
fi
as_agora git -C "$CHECKOUT" fetch --quiet origin
as_agora git -C "$CHECKOUT" checkout --quiet "$BRANCH"
as_agora git -C "$CHECKOUT" pull --quiet --ff-only origin "$BRANCH"
echo "  $CHECKOUT at $BRANCH $(as_agora git -C "$CHECKOUT" rev-parse --short HEAD)"

say "settings"
# The settings file is .env.example with the generated values filled in, so
# the list of settings lives in one place.
# set_value NAME VALUE: replace the NAME= line in the settings file. The value
# goes in on stdin, not the command line, so a password never shows in `ps`.
set_value() {
  python3 -c '
import sys
path, name = sys.argv[1:]
value = sys.stdin.read().removesuffix("\n")   # <<< adds one
lines = open(path).read().splitlines(keepends=True)
if not any(line.startswith(name + "=") for line in lines):
    sys.exit(name + " is missing from .env.example")
with open(path, "w") as out:
    out.writelines(name + "=" + value + "\n" if line.startswith(name + "=") else line for line in lines)
' "$ENV_FILE" "$1" <<< "$2"
}
# A password inside a URL has its special characters %-encoded (@ as %40...),
# which also keeps it safe in a file that bash and systemd both read.
url_encode() {
  python3 -c 'import sys, urllib.parse; print(urllib.parse.quote(sys.stdin.read().removesuffix("\n"), safe=""), end="")' <<< "$1"
}
# ask_password WHAT: the password typed for WHAT (twice, not shown), or a
# random one when Enter is pressed or nobody is at the keyboard.
ask_password() {
  local what=$1 first second
  if [ ! -t 0 ]; then
    echo "  $what password: random (no keyboard)" >&2
    random_hex
    return
  fi
  while :; do
    read -rsp "  $what password (press Enter for a random one): " first; echo >&2
    if [ -z "$first" ]; then
      echo "    a random password will be used" >&2
      random_hex
      return
    fi
    if [ "${#first}" -lt 12 ]; then
      echo "    at least 12 characters, please" >&2; continue
    fi
    # Redis and PostgreSQL read these raw from their own config, where these
    # characters would end or split the value.
    case "$first" in
      *[[:space:]\'\"\\]*) echo "    no spaces, quotes or backslashes, please" >&2; continue ;;
    esac
    read -rsp "  the same again: " second; echo >&2
    if [ "$first" != "$second" ]; then
      echo "    they did not match; try again" >&2; continue
    fi
    printf '%s' "$first"
    return
  done
}
if [ -f "$ENV_FILE" ]; then
  echo "  $ENV_FILE exists; leaving it, and the passwords in it, alone"
  DB_PASSWORD="" REDIS_PASSWORD=""
else
  echo "  Two passwords: one for the database, one for Redis. Agora reads them"
  echo "  from its settings file, so nobody has to type them again."
  DB_PASSWORD=$(ask_password "Database (PostgreSQL)")
  REDIS_PASSWORD=$(ask_password "Redis")
  install -o root -g "$RUNAS" -m 0640 "$CHECKOUT/.env.example" "$ENV_FILE"
  set_value DJANGO_SECRET_KEY "$(python3 -c 'import secrets; print(secrets.token_urlsafe(64))')"
  set_value DATABASE_URL "postgresql://agora:$(url_encode "$DB_PASSWORD")@127.0.0.1:5432/agora"
  set_value REDIS_URL "redis://:$(url_encode "$REDIS_PASSWORD")@127.0.0.1:6379/0"
  set_value DJANGO_ALLOWED_HOSTS "$DOMAIN"
  set_value DJANGO_CSRF_TRUSTED_ORIGINS "https://$DOMAIN"
  set_value AGORA_PROBE_HOST "$DOMAIN"
  set_value SAML_ENTITY_ID "https://$DOMAIN/"
  echo "  wrote $ENV_FILE from .env.example (root:$RUNAS 0640)"
fi

say "postgresql"
# Listens on this machine only (Ubuntu's default). The agora role owns its
# own database and nothing else: no superuser, cannot create databases or
# roles.
if ! runuser -u postgres -- psql -tAc "SELECT 1 FROM pg_roles WHERE rolname='agora'" | grep -q 1; then
  [ -n "$DB_PASSWORD" ] || die "no agora database role, but $ENV_FILE already exists; see README.md, Troubleshooting"
  # On stdin, not the command line, so the password never shows in `ps`.
  runuser -u postgres -- psql -q -v ON_ERROR_STOP=1 <<SQL
CREATE ROLE agora LOGIN PASSWORD '$DB_PASSWORD' NOSUPERUSER NOCREATEDB NOCREATEROLE;
SQL
  echo "  created role agora"
fi
if ! runuser -u postgres -- psql -tAc "SELECT 1 FROM pg_database WHERE datname='agora'" | grep -q 1; then
  runuser -u postgres -- createdb --owner agora agora
  echo "  created database agora"
fi
echo "  listening on: $(runuser -u postgres -- psql -tAc 'SHOW listen_addresses')"

say "redis"
# Bound to this machine (Ubuntu's default), and now with a password too, so
# no other local account can read sessions or send WebSocket messages.
REDIS_CONF=/etc/redis/redis.conf
if ! grep -q '^# Added by deploy/server/2-install-agora.sh' "$REDIS_CONF"; then
  [ -n "$REDIS_PASSWORD" ] || die "Redis has no password but $ENV_FILE already exists; see README.md, Troubleshooting"
  {
    echo ""
    echo "# Added by deploy/server/2-install-agora.sh"
    echo "requirepass $REDIS_PASSWORD"
  } >> "$REDIS_CONF"
  # Readable by root and by Redis itself only (Ubuntu's default, made sure of).
  chown redis:redis "$REDIS_CONF"
  chmod 0640 "$REDIS_CONF"
  systemctl restart redis-server
  echo "  password set"
fi
echo "  bind: $(grep -E '^bind ' "$REDIS_CONF" | head -1)"

say "python packages"
[ -x "$VENV/bin/python" ] || as_agora python3 -m venv "$VENV"
as_agora "$VENV/bin/pip" install --quiet --upgrade pip
as_agora "$VENV/bin/pip" install --quiet -r "$CHECKOUT/requirements_new.txt"
echo "  installed into $VENV"

say "services"
cp "$CHECKOUT"/deploy/systemd/agora-web@.service \
   "$CHECKOUT"/deploy/systemd/agora-web.target \
   "$CHECKOUT"/deploy/systemd/agora-live-sessions.service \
   "$CHECKOUT"/deploy/systemd/agora-live-sessions.timer /etc/systemd/system/
# The backup runs as root, so it runs from a root-owned copy of the script,
# never from the agora account's checkout.
install -o root -g root -m 0755 "$CHECKOUT/deploy/server/agora-backup" /usr/local/sbin/agora-backup
install -o root -g root -m 0755 "$CHECKOUT/deploy/server/agora-manage" /usr/local/sbin/agora-manage
install -o root -g root -m 0644 "$CHECKOUT/deploy/server/agora-backup.service" \
  "$CHECKOUT/deploy/server/agora-backup.timer" /etc/systemd/system/
systemctl daemon-reload
systemctl enable agora-web.target agora-live-sessions.timer >/dev/null 2>&1
systemctl enable --now agora-backup.timer >/dev/null 2>&1
echo "  installed; Agora starts in step 3, backups run nightly"

say "https certificate"
install -d -m 0755 "$WEBROOT"
rm -f /etc/nginx/sites-enabled/default
echo "server_tokens off;" > /etc/nginx/conf.d/agora-hide-version.conf
if [ ! -f "/etc/letsencrypt/live/$DOMAIN/fullchain.pem" ]; then
  # A plain-HTTP site that only answers Let's Encrypt's check, until the
  # certificate the real site needs exists.
  without_ipv6_if_off > /etc/nginx/sites-available/agora-acme.conf <<EOF
server {
    listen 80;
    listen [::]:80;
    server_name $DOMAIN;
    location /.well-known/acme-challenge/ { root $WEBROOT; }
    location / { return 404; }
}
EOF
  ln -sfn /etc/nginx/sites-available/agora-acme.conf /etc/nginx/sites-enabled/agora-acme.conf
  nginx -t -q && systemctl reload-or-restart nginx
  certbot certonly --webroot -w "$WEBROOT" -d "$DOMAIN" \
    --email "$EMAIL" --agree-tos --no-eff-email --non-interactive \
    --deploy-hook "systemctl reload nginx" \
    || die "no certificate. Check that $DOMAIN points at this server and port 80 is reachable (README.md, Troubleshooting)"
  rm -f /etc/nginx/sites-enabled/agora-acme.conf /etc/nginx/sites-available/agora-acme.conf
fi
echo "  certificate for $DOMAIN; renews itself (certbot.timer)"

say "nginx"
sed "s/agora\.example\.edu/$DOMAIN/g" "$CHECKOUT/deploy/nginx.conf" | without_ipv6_if_off \
  > /etc/nginx/sites-available/agora.conf
ln -sfn /etc/nginx/sites-available/agora.conf /etc/nginx/sites-enabled/agora.conf
nginx -t -q && systemctl reload-or-restart nginx
echo "  serving $DOMAIN"

say "who can read the passwords"
# Root, plus only the one service that needs each file. Stop if anything else
# could read them.
expect_access() {  # expect_access PATH OWNER:GROUP MODE
  local actual
  actual=$(stat -c '%U:%G %a' "$1")
  [ "$actual" = "$2 $3" ] || die "$1 is $actual; it must be $2 $3"
  printf '  %-24s %s\n' "$1" "$actual"
}
expect_access /etc/agora root:"$RUNAS" 750
expect_access "$ENV_FILE" root:"$RUNAS" 640
expect_access "$REDIS_CONF" redis:redis 640
echo "  (backups: /var/backups/agora, root only, made on the first backup)"

say "done"
cat <<EOF
  The database and Redis passwords are kept in $ENV_FILE (and in every
  backup of it, under /var/backups/agora):
    database:  the DATABASE_URL line, between "agora:" and "@"
    Redis:     the REDIS_URL line, between ":" and "@"
  To see them:  sudo grep -E '^(DATABASE|REDIS)_URL=' $ENV_FILE
  Special characters show %-encoded there: @ as %40, : as %3A, / as %2F.
  Agora reads them itself; you need them only to connect by hand.

EOF
if grep -q 'replace-me' "$ENV_FILE"; then
  echo "  Next: fill in the email settings:   sudo nano $ENV_FILE"
  echo "  then:                              sudo bash $CHECKOUT/deploy/server/3-deploy.sh"
else
  echo "  Next: sudo bash $CHECKOUT/deploy/server/3-deploy.sh"
fi
