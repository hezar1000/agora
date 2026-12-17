# Deploying Agora

> **This is the `ubc-login` branch:** Agora as on `agora-2.0`, with sign-in
> through UBC's CWL (SAML) switched on, and made safe to deploy over main's
> database. See [Sign-in with UBC CWL](#sign-in-with-ubc-cwl) and, for the
> server that ran `main`,
> [Upgrading UBC's server from main](#upgrading-ubcs-server-from-main).

This is how to run Agora in production for your institution. Everything here assumes one Ubuntu
server; adjust paths if you like, but the files in `deploy/` assume the layout
below.

## What runs

- **nginx** terminates HTTPS, serves static files, and proxies HTTP and
  WebSocket traffic to the workers. Config: `deploy/nginx.conf`.
- **Four Daphne (ASGI) workers** on ports 8090–8093, managed by systemd
  (`deploy/systemd/agora-web@.service`, grouped by `agora-web.target`). Each
  runs `deploy/preflight.sh` first and refuses to start on unsafe settings.
- **A one-minute timer** (`agora-live-sessions.timer`) that opens and closes
  scheduled lectures.
- **PostgreSQL** (14 or newer) for data, **Redis** for WebSocket fan-out and
  shared rate-limit counters.
- **SMTP** for password resets and exports, and **UBC's SAML identity
  provider** for CWL sign-in. The provider is only reached through the
  person's browser, never by the server.

## Layout

| Path | What |
| --- | --- |
| `/home/agora/agora` | git checkout of this repository, used to make release tarballs |
| `/home/agora/agora-releases/release-<commit>` | one directory per deployed commit |
| `/srv/agora/current` | symlink to the live release |
| `/home/agora/venv` | virtualenv shared by every release (linked as `.venv`) |
| `/home/agora/agora-data/staticfiles` | collected static files, served by nginx |
| `/home/agora/agora-data/media` | uploads (profile photos), served only through Django |
| `/etc/agora/agora.env` | settings and secrets, root-owned |
| `/etc/agora/saml/` | SAML key pair and UBC's certificate, `root:agora 0640` |
| `/var/log/agora/` | application logs |

## 1. Prepare the host

Install nginx, Redis, PostgreSQL, Python 3.11 or newer with `venv`, git and
curl. CWL sign-in uses `xmlsec`; if pip cannot use a prebuilt wheel for it,
also install `libxmlsec1-dev` and `pkg-config`.

```sh
sudo adduser --system --group --home /home/agora agora
sudo chmod 0711 /home/agora            # nginx must traverse to the static root
sudo -u agora mkdir -p /home/agora/agora-releases \
    /home/agora/agora-data/staticfiles /home/agora/agora-data/media
sudo chmod 0755 /home/agora/agora-data /home/agora/agora-data/staticfiles
sudo chmod 0750 /home/agora/agora-data/media
sudo mkdir -p /srv/agora /var/log/agora /etc/agora
sudo chown agora:agora /srv/agora /var/log/agora
sudo chown root:agora /etc/agora
sudo chmod 0750 /etc/agora
```

Database and Redis:

```sh
sudo -u postgres createuser --pwprompt agora
sudo -u postgres createdb --owner agora agora
```

Keep Redis bound to localhost (the Ubuntu default).

## 2. Get the code and the virtualenv

```sh
sudo -u agora git clone https://github.com/hezar1000/agora.git /home/agora/agora
sudo -u agora python3 -m venv /home/agora/venv
sudo -u agora /home/agora/venv/bin/pip install -r /home/agora/agora/requirements_new.txt
```

Every release shares this virtualenv. When `requirements_new.txt` changes,
run the same `pip install` against the new release's copy before activating
it; `deploy/activate-release.sh` refuses to switch while packages are missing.

## 3. Configure

```sh
sudo cp /home/agora/agora/.env.example /etc/agora/agora.env
sudo chown root:agora /etc/agora/agora.env
sudo chmod 0640 /etc/agora/agora.env
sudoedit /etc/agora/agora.env
```

Replace every placeholder. The ones that matter most:

- `DJANGO_SECRET_KEY`: 50+ random characters, e.g.
  `python3 -c 'import secrets; print(secrets.token_urlsafe(64))'`.
- `DATABASE_URL`, `REDIS_URL`.
- `DJANGO_ALLOWED_HOSTS`, `DJANGO_CSRF_TRUSTED_ORIGINS` (`https://` + the same
  hosts), `AGORA_PROBE_HOST` (one of those hosts; the health probes use it).
- `DJANGO_STATIC_ROOT` and `DJANGO_MEDIA_ROOT` as in the layout above. Media
  must not be inside the static root.
- SMTP: `EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_USE_TLS=true`, `EMAIL_HOST_USER`,
  `EMAIL_HOST_PASSWORD`, `DEFAULT_FROM_EMAIL`.
- `DATABASE_CONN_MAX_AGE=0`. Persistent connections leak under Daphne and
  exhausted PostgreSQL's connection slots during a lecture; connections are
  pooled by psycopg instead (`DATABASE_POOL_MAX_SIZE`, default 18 per worker,
  keeps four workers under PostgreSQL's default `max_connections=100`).
- Leave `DJANGO_HSTS_SECONDS=0` until HTTPS is confirmed working, then raise
  it.

Sign-in options:

- With `SAML2_INTEGRATION_ENABLED=true` (this branch's default in
  `.env.example`) the first button is UBC's CWL; see
  [Sign-in with UBC CWL](#sign-in-with-ubc-cwl).
- Otherwise everyone signs in with an Agora account: a username or email and a
  password. With `MFA_ENFORCED=true` (the default) each account must enrol an
  authenticator app.
- An account with no password yet (one an administrator created without
  one) gets in through "Forgot your password?", which sets one by email.
- `SIGNUP_ENABLED` (off unless set to true on this branch) puts a "Create an Agora
  account" link on the sign-in page so people can make their own accounts,
  `GUEST_SESSIONS_ENABLED` offers a throwaway demonstration class on the
  sign-in page, and `OPEN_COURSE_CREATION` lets any account create a course
  (otherwise only superusers and existing instructors can).

## 4. First release

Releases are built from a commit of the checkout:

```sh
cd /home/agora/agora
sudo -u agora git pull
SHA=$(git rev-parse --short=8 HEAD)
sudo -u agora git archive -o /home/agora/agora-releases/agora-$SHA.tar $SHA
sudo bash deploy/build-release.sh $SHA /home/agora/agora-releases/agora-$SHA.tar
```

Install the services and the site (once):

```sh
R=/home/agora/agora-releases/release-$SHA
sudo cp $R/deploy/systemd/agora-web@.service $R/deploy/systemd/agora-web.target \
        $R/deploy/systemd/agora-live-sessions.service \
        $R/deploy/systemd/agora-live-sessions.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable agora-web.target agora-live-sessions.timer

sudo cp $R/deploy/nginx.conf /etc/nginx/sites-available/agora.conf
sudoedit /etc/nginx/sites-available/agora.conf     # your hostname
sudo ln -s /etc/nginx/sites-available/agora.conf /etc/nginx/sites-enabled/
sudo rm -f /etc/nginx/sites-enabled/default
```

The config expects a Let's Encrypt certificate, and nginx will not load it
until the certificate exists. Get one first with nginx stopped, then let
renewals use the webroot the config serves:

```sh
sudo systemctl stop nginx
sudo certbot certonly --standalone -d <host>
sudo mkdir -p /var/www/letsencrypt
sudo nginx -t && sudo systemctl start nginx
sudo certbot reconfigure --cert-name <host> --webroot -w /var/www/letsencrypt
```

Activate the release, which migrates, collects static files, switches
`/srv/agora/current`, and starts the workers:

```sh
sudo bash $R/deploy/activate-release.sh $R
sudo systemctl start agora-live-sessions.timer
```

Create the first administrator:

```sh
cd /srv/agora/current
sudo bash -c 'set -a; . /etc/agora/agora.env; set +a;
  runuser -u agora -- .venv/bin/python manage.py createsuperuser'
```

Sign in as that account and create a course. Its settings page shows an
instructor enrolment code; an instructor who enters it on the course list
joins as an instructor, and from then on can create courses of their own.

## Updating

1. Back up the database (`pg_dump`) and confirm the backup is readable.
   Migrations are not undone by switching back to an older release.
2. Build the new commit as in step 4 (`git pull`, `git archive`,
   `build-release.sh`).
3. If `requirements_new.txt` changed, `pip install` it into the shared
   virtualenv.
4. `sudo bash $R/deploy/activate-release.sh $R`. It prints the command that
   switches back to the previous release.

`build-release.sh` keeps the live release and two older ones.

## Operations

- `https://<host>/health/live/` answers if a worker can serve HTTP;
  `/health/ready/` also checks the database and Redis. Each worker unit waits
  for `/health/live/` on its own port before systemd counts it as started.
- The live-session timer should log "Live-session maintenance completed."
  every minute: `journalctl -u agora-live-sessions.service --since -15min`.
  A failed run, or a gap longer than two minutes, means lectures are not
  opening or closing on schedule.
- Worker logs: `journalctl -u 'agora-web@*'`. Application logs:
  `/var/log/agora/`. Access log: `/var/log/nginx/agora.access.log`, which
  records paths without query strings, which can carry tokens.
- Do not add a `/media/` location to nginx: photos are served by Django,
  which checks who is asking.
- Sessions are cached in Redis and written through to PostgreSQL. Deleting
  rows from `django_session` alone does not sign anyone out until the cached
  copy expires; to end every session, also run
  `python manage.py shell -c "from django.core.cache import cache; cache.clear()"`.
- Static files are collected with a content hash in each name, and nginx lets
  browsers cache those for a year. A release always produces new names for
  changed files, so nothing needs a manual cache-busting parameter.

## Sign-in with UBC CWL

With `SAML2_INTEGRATION_ENABLED=true` the sign-in page offers **Log in with
CWL** first (`SAML_LOGIN_LABEL`) and an Agora account second. UBC's provider
(`https://authentication.ubc.ca`), its endpoints, the attributes Agora reads
and the signature rules are in `agora/saml_settings.py`.

1. **Agora's own key pair**, which signs its requests to UBC and decrypts
   the assertions UBC sends. The server that ran `main` already has one in
   `/etc/agora/saml/`; keep it, because UBC has its certificate on file. For
   a new server:

   ```sh
   sudo openssl req -x509 -newkey rsa:3072 -nodes -days 3650 \
       -subj "/CN=<host>" -keyout /etc/agora/saml/sp.key -out /etc/agora/saml/sp.crt
   sudo chown root:agora /etc/agora/saml/*
   sudo chmod 0640 /etc/agora/saml/*
   ```

2. **UBC's signing certificate** in `/etc/agora/saml/idp.crt`, from UBC's
   provider metadata.
3. **Registration with UBC.** Entity ID `https://<host>/` (`SAML_ENTITY_ID`),
   assertion consumer `https://<host>/sso/saml/?acs` (HTTP-POST), single
   logout `https://<host>/sso/saml/?sls` (HTTP-Redirect), and the certificate
   from step 1. These are the same URLs `main` used, so the registration for
   `agora.students.cs.ubc.ca` carries over unchanged. Agora needs these
   attributes released:

   | Attribute | OID | Used as |
   | --- | --- | --- |
   | `uid` (CWL) | `urn:oid:0.9.2342.19200300.100.1.1` | the stable identity (required) |
   | `givenName` | `urn:oid:2.5.4.42` | first name |
   | `sn` | `urn:oid:2.5.4.4` | last name |
   | `mail` | `urn:oid:0.9.2342.19200300.100.1.3` | email |
   | `ubcEduStudentNumber` | `urn:mace:dir:attribute-def:ubcEduStudentNumber` | username and student number, students only |

How accounts are matched:

- An account is found by its CWL in the `FederatedIdentity` table, never by
  username or email. A first sign-in creates an account named by student
  number (staff: by CWL), with no password, and records the student number
  on the profile. Names and email are refreshed from UBC at every sign-in.
- A first sign-in whose student number matches an existing account (as its
  username, or on its profile) adopts that account and retires its
  password. The number is signed by UBC, so it cannot be claimed.
- An instructor's account that predates CWL sign-in carries no student
  number. Link it before they sign in, or the sign-in creates a second,
  empty account:
  `manage.py link_saml_identity --username <name> --cwl <cwl>`
  (`--batch FILE` for a list, `--dry-run` to check first; run it like
  `createsuperuser` in [First release](#4-first-release)). Linking retires
  the account's password. `retire_password` reports, and with `--apply`
  clears, the passwords of accounts with a CWL already on file.
- A sign-in that matches an account Agora will not hand over (a student
  number already bound to another CWL, or a linked account that still has a
  password) is refused with a message to contact support, and the reason is
  logged as a warning.
- CWL accounts skip Agora's authenticator step (UBC asks for its own second
  factor), "Forgot your password?" ignores them, and signing out also signs
  out at UBC.
- The CWL and student number are shown on the profile and cannot be edited
  there. `FederatedIdentity` rows can be viewed and corrected in the admin.

## Upgrading UBC's server from main

This branch was rehearsed against a copy of main's database (CWL accounts in
every state, a linked instructor, password accounts with authenticators,
courses, lectures, polls and answers): after the upgrade every row main
wrote was byte-for-byte unchanged, every returning CWL sign-in landed in its
old account, and no page failed for any role.

What the upgrade does to the data:

- Migrations only add: new columns, a new table for Institution settings,
  and anonymous poll answers. `peer_account` 0007 and 0009, which drop and
  recreate the sign-in bindings on agora-2.0, do nothing here, so every
  `FederatedIdentity` row and every recorded `Profile.cwl` stays.
- `peer_home` 0003 fills the Institution settings with UBC's values (name,
  `ubc.ca`, `agora.help@ubc.ca`, UBC Blue, and `America/Vancouver` for new
  courses), leaving any value a superuser has already set.
- A student's number is copied onto their profile at their next CWL
  sign-in.

What stays as it was on main, with main's settings file:

- The server's time zone is `America/Vancouver` unless `DJANGO_TIME_ZONE`
  says otherwise, and self-service sign-up stays off unless
  `SIGNUP_ENABLED=true`.
- The `mta2` package still exists, forwarding to `agora`, so the
  installed systemd units that name `mta2.settings` and
  `mta2.asgi:application` keep working. Installing the units from
  `deploy/systemd/` (which name `agora`) is tidier, but not required.
- Sessions are kept: people stay signed in through the deploy.

What people will notice: everyone is asked once to accept the terms on the
course list (main only asked accounts without a name, which no CWL account
lacked), and the sign-in page and interface look new.

Steps:

1. Back up the database (`pg_dump`).
2. Keep the existing settings file and `/etc/agora/saml/`. Compare the file
   with `.env.example` for anything new; nothing new is required.
3. Deploy as usual (`deploy/build-release.sh`, `deploy/activate-release.sh`).
   `requirements_new.txt` installs `python3-saml` again.
4. Open **Institution** as a superuser and check the values, adding the
   link to UBC's policies.

If the deploy has to be undone, switching back to main's release works on
the upgraded database: the columns main does not know have defaults in the
database itself, so main can still create accounts and courses. Restoring
the backup from step 1 undoes the upgrade completely.

## Your institution

Nothing about any particular university is built in. After the first
superuser signs in, open **Institution** in the sidebar (the menu button on a phone) and set:

- the institution's name, shown on the sign-in and about pages;
- a support email, which the about page and the terms students accept point to;
- the institution's email domain, used in example addresses;
- the colour of the sign-in pages;
- the policies students agree to follow, with a link;
- the time zone new courses start in. Each course can change its own; pick
  the city's zone (`America/Chicago`), not a fixed offset.

`DJANGO_TIME_ZONE` (default `UTC`) is only the server's zone, for logs and
anything not tied to a course.

## Known limitations

- The Content-Security-Policy allows `unsafe-inline` for scripts and styles
  because the interface uses inline code throughout, and allows HTTPS images
  because poll authors can embed them.
