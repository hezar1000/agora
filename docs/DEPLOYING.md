# Deploying Agora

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
- **SMTP** for password resets and exports.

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
| `/var/log/agora/` | application logs |

## 1. Prepare the host

Install nginx, Redis, PostgreSQL, Python 3.11 or newer with `venv`, git and
curl.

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

- Without CAS, everyone signs in with an Agora account: a username or email
  and a password. With `MFA_ENFORCED=true` (the default) each account must
  enrol an authenticator app.
- With `CAS_SERVER_URL` set, the sign-in page offers two buttons: one
  (labelled by `CAS_LOGIN_LABEL`) goes to the CAS server, the other to the
  username and password form, where accounts are also created. For SFU:
  - `CAS_SERVER_URL=https://cas.sfu.ca/cas`,
    `CAS_LOGIN_LABEL=Sign in with your SFU Computing ID`,
    `CAS_EMAIL_DOMAIN=sfu.ca`.
  - Register Agora with SFU IT Services through the CAS Service Application
    form, giving `https://<your host>/account/cas/callback/` as the service
    URL. It must match exactly, including the trailing slash. Ask that
    names and email be released as attributes. Without them a new account
    is asked for its name on its first visit, and its email becomes
    `<computing id>@sfu.ca`.
  - A CAS account's username (its User ID, also the Student ID column in
    exports) is its computing ID. To record student numbers too, ask SFU to
    release them as an attribute and set `CAS_STUDENT_ID_ATTRIBUTE` to the
    attribute's name. The number is stored on the profile and is shown to
    the person and their course staff on the profile page, the course
    roster, the student record, and in a "Student number" column in the
    exports. It is refreshed at every sign-in. A number already on another
    account is not moved, and a warning is logged.
  - Neither the computing ID nor the student number can be edited on the
    profile page, by the person or by a superuser. Everything else on the
    profile can be edited as for any other account.
  - The server must be able to make outbound HTTPS requests to
    `cas.sfu.ca`, because it checks each sign-in ticket directly with it.
  - A person's first CAS sign-in creates a new account with no password,
    and they land on the course page with the enrollment code box. Later
    sign-ins reuse that account. A CAS account is never joined to an
    existing password account, even one with the same username or email,
    because nothing proved that account belongs to the same person. A
    computing ID that a password account already uses as its username
    gets `<id>-2`.
  - CAS accounts skip Agora's authenticator step (the CAS server asks for
    its own second factor). "Forgot your password?" ignores them, and
    signing out also signs them out of CAS.
- An account with no password yet (one an administrator created without
  one) gets in through "Forgot your password?", which sets one by email.
- `SIGNUP_ENABLED` (on unless set to false) puts a "Create an Agora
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
