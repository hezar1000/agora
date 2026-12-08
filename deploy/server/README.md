# Running Agora on your own server, with SFU sign-in

This guide takes a brand-new Ubuntu server to a running, secured Agora that
students sign in to with their SFU Computing ID. It assumes you can use a
terminal and SSH, but not that you have run a web server before.

Three scripts in this folder do most of the work:

| Script | What it does | When |
| --- | --- | --- |
| `1-secure-host.sh` | Updates, firewall, automatic security updates, SSH lockdown | Once |
| `2-install-agora.sh` | Database, Redis, web server, HTTPS certificate, settings, services, backups | Once |
| `3-deploy.sh` | Puts the code live (backs up first, migrates, restarts) | First time, then every update |

Each one stops with a clear message if something is wrong, and is safe to
run again.

**Prefer to type every command yourself?** [MANUAL-SETUP.md](MANUAL-SETUP.md)
does the same work one command at a time, with a check after each step. It
builds the same server, so you can switch to this guide at any point.

Contents:

- [0. Before you start](#0-before-you-start)
- [1. Log in with your own admin account](#1-log-in-with-your-own-admin-account)
- [2. Get the setup scripts](#2-get-the-setup-scripts)
- [3. Secure the server](#3-secure-the-server)
- [4. Install Agora](#4-install-agora)
- [5. Fill in the email settings](#5-fill-in-the-email-settings)
- [6. Deploy](#6-deploy)
- [7. Make yourself an administrator](#7-make-yourself-an-administrator)
- [8. Finish: institution settings, checks, HSTS](#8-finish-institution-settings-checks-hsts)
- [When SFU approves Agora's registration](#when-sfu-approves-agoras-registration)
- [Updating Agora](#updating-agora)
  ([adding a new setting](#adding-a-new-setting),
  [changing a setting](#changing-a-setting))
- [Backups and restoring](#backups-and-restoring)
- [How the server is secured](#how-the-server-is-secured)
- [Day to day](#day-to-day)
- [Troubleshooting](#troubleshooting)
- [Where things are](#where-things-are)

---

## 0. Before you start

Sort these out first. Several take other people a few days.

**A server.** Ubuntu **24.04 LTS**, freshly installed. Older Ubuntu releases
ship a Python that is too old. For classes of 200+ students: 4 vCPUs, 8 GB
of memory, 40–80 GB of SSD.

**A hostname.** For example `agora.sfu.ca`. Its DNS **A record** (and AAAA
record, if the server has IPv6) must point at the server's public address
before step 4, because that is when the HTTPS certificate is requested.

**Ports 80 and 443 open to the internet.** If the server sits inside a
university network, ask the network team to allow inbound 80 and 443 to it.
Port 80 is needed for the certificate (Let's Encrypt checks it), even
though every visitor is moved to HTTPS.

**An SMTP account** for sending email (password resets, emailed exports):
host, port, username, password and a From address. Ask your IT department
for one tied to a service address such as `agora-help@sfu.ca`.

**Registering Agora with SFU (it can come later).** Signing in with an SFU
Computing ID works before SFU has registered Agora: SFU's sign-in page just
shows a notice that the application is not registered with SFU yet, and
people can still sign in. Apply now anyway, since approval takes a while, and
see [When SFU approves Agora's registration](#when-sfu-approves-agoras-registration)
for what to change afterwards. Fill in SFU's
[CAS Service Application form](https://www.sfu.ca/information-systems/services/cas/cas-services-application-form.html)
with this service URL, exactly as written, including the trailing slash:

```text
https://<your hostname>/account/cas/callback/
```

Ask them to release, as CAS attributes, each person's **name**, **email**
and **student number**, and to tell you the **name of the student number
attribute**. Sign-in works without any of them: without a name, a new
student is asked for one on their first visit; without an email, it becomes
`<computing id>@sfu.ca`; without the student number, none is recorded.
Expect a privacy review, because Agora stores student information.

**The code on GitHub.** The server downloads Agora from GitHub. The SFU
sign-in work is on the `sfu-login` branch, which has to be pushed first:

```sh
# on your own computer, in your copy of the repository
git push origin sfu-login
```

If the repository is private, see
[A private repository](#a-private-repository) in Troubleshooting.

## 1. Log in with your own admin account

Do the setup as an ordinary account that can use `sudo`, logged in with an
SSH key, never as `root`. Most cloud servers already give you one (often
called `ubuntu`) with your key installed; if so, log in as it and go to step 2.

Otherwise, log in as root once and create one. Replace `yourname`:

```sh
adduser yourname                      # choose a strong password; sudo asks for it
usermod -aG sudo yourname
mkdir -p /home/yourname/.ssh
cp ~/.ssh/authorized_keys /home/yourname/.ssh/     # the key you logged in with
chown -R yourname:yourname /home/yourname/.ssh
chmod 700 /home/yourname/.ssh && chmod 600 /home/yourname/.ssh/authorized_keys
```

Then, **from your own computer**, check you can log in as it before going
further. Step 3 switches off root and password logins:

```sh
ssh yourname@<your hostname>
sudo whoami        # prints: root
```

If you do not have an SSH key yet, make one on your own computer with
`ssh-keygen -t ed25519` and add it with `ssh-copy-id yourname@<server>`.

## 2. Get the setup scripts

Still logged in as your admin account:

```sh
sudo apt-get update && sudo apt-get install -y git
git clone --branch sfu-login https://github.com/hezar1000/agora.git ~/agora-setup
cd ~/agora-setup
```

This copy is only for running the setup scripts. Step 4 makes a separate
copy that belongs to the `agora` service account, which is the one the
server runs.

## 3. Secure the server

```sh
sudo bash deploy/server/1-secure-host.sh
```

It installs all updates, turns on automatic security updates, turns on the
firewall (only SSH, HTTP and HTTPS in), installs fail2ban, and makes SSH
accept keys only and refuse root. It checks your account has a key before
changing SSH, so it cannot lock you out; if it says SSH was **skipped**, fix
your key (step 1) and run it again.

If it ends with "The updates need a reboot", run `sudo reboot`, log back in,
and `cd ~/agora-setup`.

## 4. Install Agora

Replace the hostname and email. The email is where Let's Encrypt writes if
your certificate is about to expire.

```sh
sudo bash deploy/server/2-install-agora.sh \
    --domain agora.sfu.ca --email you@sfu.ca
```

This takes a few minutes. It:

- installs PostgreSQL, Redis, nginx and Python;
- creates the **`agora` service account**, which runs Agora. It has no password,
  cannot log in, and is not an administrator;
- **asks you for two passwords**, one for the database and one for Redis.
  Type one twice (it is not shown; at least 12 characters, no spaces,
  quotes or backslashes), or just press **Enter** for a strong random one.
  Either way you never type them again: Agora reads them from its settings
  file. To see them later, run
  `sudo grep -E '^(DATABASE|REDIS)_URL=' /etc/agora/agora.env`. The database
  password sits between `agora:` and `@`, the Redis one between `:` and `@`,
  with special characters `%`-encoded (`@` shows as `%40`). They are also in
  every backup of that file;
- creates the database with that password, and gives Redis its password;
- writes **`/etc/agora/agora.env`**, the settings file: a copy of the
  repository's `.env.example`, with a new random secret key, those
  passwords and your hostname filled in, and SFU sign-in already set up;
- downloads Agora and its Python packages;
- gets an HTTPS certificate from Let's Encrypt, which renews itself;
- sets up nginx, Agora's services (not started yet), and a nightly backup.

Options: `--branch` (default `sfu-login`) and `--repo` (default the GitHub
repository above).

## 5. Fill in the email settings

```sh
sudo nano /etc/agora/agora.env
```

(Save with **Ctrl+O**, Enter; quit with **Ctrl+X**.)

Replace every `replace-me` in the **Email: fill in** section with your SMTP
details:

```ini
EMAIL_HOST=smtp.sfu.ca
EMAIL_PORT=587
EMAIL_USE_TLS=true
EMAIL_HOST_USER=agora-help
EMAIL_HOST_PASSWORD=the-password
DEFAULT_FROM_EMAIL=agora-help@sfu.ca
```

While you are there, look at the **Sign-in with SFU (CAS)** section:

- Leave it as it is, even if SFU has not registered Agora yet: SFU sign-in
  works meanwhile (with SFU's "not registered" notice on its sign-in page).
- If SFU already told you the student number attribute's name, put it after
  `CAS_STUDENT_ID_ATTRIBUTE=`. Otherwise leave it empty for now.
- To offer usernames and passwords only, with no SFU button, empty
  `CAS_SERVER_URL=`.

Do not change anything in the **Set by the install script** section. Any value with spaces
must stay in double quotes, like `CAS_LOGIN_LABEL`.

**No SMTP account yet?** Agora can start without one if you set
`DJANGO_EMAIL_BACKEND=django.core.mail.backends.console.EmailBackend` and
put real-looking values in the other email lines. Emails are then written to
the server log instead of sent, so password resets and emailed exports do
not reach anyone. Sign-in with SFU still works.

## 6. Deploy

```sh
sudo bash /home/agora/agora/deploy/server/3-deploy.sh
```

It builds a release from the latest commit on the branch, creates the
database tables, collects the stylesheets and scripts, starts the Agora
workers, and checks that the database and Redis answer. It ends with
`ready: the database and Redis answer`.

Agora runs as **four Daphne (ASGI) workers**, on ports 8090–8093 and
reachable only from the server itself. nginx takes every request on port
443 and hands it to whichever worker is least busy, which keeps live
lectures responsive with a full class. To see them:

```sh
systemctl list-units 'agora-web@*'       # four lines, each "active running"
sudo ss -ltnp | grep 127.0.0.1:809       # four daphne processes, ports 8090-8093
```

Open `https://<your hostname>` in a browser. You should see the sign-in page
with **Sign in with your SFU Computing ID**.

## 7. Make yourself an administrator

The simplest way is to make your own SFU account the administrator. It has
no Agora password at all, so it is protected by SFU's sign-in and SFU's
second factor.

1. On the sign-in page, click **Sign in with your SFU Computing ID** and sign
   in. You land on the course page.
2. On the server, promote that account. Replace `yourcomputingid`:

   ```sh
   sudo agora-manage shell -c "from django.contrib.auth.models import User; print(User.objects.filter(federated_identity__subject='yourcomputingid').update(is_staff=True, is_superuser=True), 'account promoted')"
   ```

   It should print `1 account promoted`. If it prints `0`, check the
   computing ID (lower case) and that you signed in once.
3. Reload Agora. The sidebar now shows **Institution**, and you can create
   courses.

**Alternatively**, make a username-and-password administrator with
`sudo agora-manage createsuperuser`. When it first signs in, Agora makes it
set up an authenticator app (second factor).

## 8. Finish: institution settings, checks, HSTS

**Institution settings.** In Agora, open **Institution** in the sidebar,
choose **Simon Fraser University** to fill in the name and colour, and set
the support email, the student policies link, and the time zone new courses
start in (`America/Vancouver`).

**Check that it all works:**

- [ ] `https://<your hostname>` shows the sign-in page with a valid padlock.
- [ ] `http://<your hostname>` moves you to `https://`.
- [ ] Signing in with your Computing ID works, and so does signing out.
      (Until SFU registers Agora, SFU's page first shows its "not
      registered" notice; that is expected.)
- [ ] Create a test course, enrol a second account with the course's
      enrolment code, start a lecture, raise a hand, run a poll.
- [ ] "Forgot your password?" on a username-and-password account sends an
      email (if you set up SMTP).
- [ ] `sudo agora-backup` ends with "backed up to /var/backups/agora".

**Turn on HSTS.** Once HTTPS has worked for a day or two, tell browsers to
always use HTTPS for this site. In `/etc/agora/agora.env` set:

```ini
DJANGO_HSTS_SECONDS=31536000
```

and run `sudo systemctl restart agora-web.target`. Browsers remember it for a
year, so only do this once you are sure HTTPS is staying.

You are done. Agora restarts by itself if the server reboots.

---

## When SFU approves Agora's registration

Until then, SFU sign-in already works and SFU's page shows a notice that
the application is not registered. Once SFU confirms the registration:

1. **Check the service URL they registered** is exactly
   `https://<your hostname>/account/cas/callback/`, trailing slash included.
   If it differs, sign-in starts failing with `INVALID_SERVICE`
   ([Troubleshooting](#we-couldnt-sign-you-in-that-way-after-the-sfu-sign-in-page)),
   so ask them to correct it.
2. **Sign in with your Computing ID.** The "not registered" notice should be
   gone.
3. **If they now release the student number,** put the attribute's name in
   `/etc/agora/agora.env`:

   ```sh
   sudo nano /etc/agora/agora.env          # CAS_STUDENT_ID_ATTRIBUTE=<name SFU gave you>
   sudo systemctl restart agora-web.target
   ```

Nothing else changes, and nobody needs a new account:

- **Accounts from before** are found by Computing ID, which does not
  change, so everyone keeps their account, courses and records.
- **Student numbers** are filled in on each person's next sign-in.
- **Names and emails** that SFU now releases are used for accounts created
  from then on. Earlier accounts keep the name the person typed on their
  first visit and the email `<computing id>@sfu.ca`; people can change their
  email on their profile page.

---

## Updating Agora

When new code is pushed to the branch:

```sh
sudo bash /home/agora/agora/deploy/server/3-deploy.sh
```

In order, it:

1. **pulls the new code** from GitHub;
2. **checks your settings.** If the new version uses a setting that
   `/etc/agora/agora.env` does not have yet, it stops before changing
   anything and shows the lines to add
   ([Adding a new setting](#adding-a-new-setting));
3. **backs up** the database, uploads and settings;
4. **builds** the new version and installs any new Python packages;
5. **updates the server's config files** to match the new version: the nginx
   site, the systemd units (the four workers, the lecture timer, the backup)
   and the `agora-backup` and `agora-manage` helpers. It replaces only the
   ones that changed, reloads nginx or systemd as needed, and lists what it
   updated. A new nginx site that fails nginx's own check is not used: the
   old one stays and the deploy stops;
6. **migrates** the database, **switches** to the new version and restarts
   the workers;
7. **checks** that Agora answers, and prints the one command that switches
   back to the previous version if something is wrong.

Switching back changes only the code: database changes stay (to undo those,
restore the backup it took, see below), and so do the updated config files.

To deploy a different branch, for example after `sfu-login` is merged into
`main`: `sudo bash /home/agora/agora/deploy/server/3-deploy.sh main`.

Deploy between classes if you can: the workers restart, which drops open
lecture pages for a few seconds (they reconnect by themselves).

**Change config in the repository, not on the server.** The server's copies
of `deploy/nginx.conf`, `deploy/systemd/*` and the helpers are replaced by
the repository's versions whenever they differ, so an edit made directly on
the server lasts only until the next deploy. Make the change in the
repository, push it, and deploy. (The one exception is
`/etc/agora/agora.env`, which deploys never change.)

### Adding a new setting

Sometimes a new version of Agora adds a setting. Your
`/etc/agora/agora.env` was copied from `.env.example` when you installed, so
it does not have the new line, and the deploy stops at its settings check
with something like:

```text
== settings ==
  This version adds settings that /etc/agora/agora.env does not have yet.
  Add these lines to it (sudo nano /etc/agora/agora.env), changing the value
  if you need to, then run this again. Nothing has been changed.

      # Let people create their own accounts from the sign-in page (false: only
      # administrators create them).
      SIGNUP_ENABLED=true
```

Nothing has gone live and nothing has changed, so there is no hurry. To add
it:

1. Open the settings file:

   ```sh
   sudo nano /etc/agora/agora.env
   ```

2. Paste the lines it showed, comment included, near the end of the file.
   Keep the value shown unless you want something else. A value with spaces
   goes in double quotes, like `CAS_LOGIN_LABEL="Sign in with your SFU Computing ID"`.
   Save with **Ctrl+O**, Enter; quit with **Ctrl+X**.
3. Run the deploy again:

   ```sh
   sudo bash /home/agora/agora/deploy/server/3-deploy.sh
   ```

The new version's `.env.example`, with every setting and what it does, is
at `/home/agora/agora/.env.example` once the deploy has pulled it. Keep a
setting even if you leave it empty (`CAS_STUDENT_ID_ATTRIBUTE=`): the check
looks for the name, and a deleted line counts as missing.

**If you are the one adding a setting to Agora's code,** add it to
`.env.example`, with a comment saying what it does and a sensible default.
That is the only place: new servers get it at install, and every existing
server is asked for it at its next deploy.

### Changing a setting

Edit the value in `/etc/agora/agora.env`, then restart the workers:

```sh
sudo nano /etc/agora/agora.env
sudo systemctl restart agora-web.target
```

No deploy is needed.

## Backups and restoring

A backup runs every night at about 03:30, and before every deploy. Each one
saves the database, uploaded photos, and the settings file to
`/var/backups/agora/` (readable by root only), and keeps 14 days.

**Copy them off the server.** A backup on the same disk does not survive the
disk. At least weekly, from your own computer:

```sh
ssh yourname@<host> 'sudo tar -C /var/backups -cf - agora' > agora-backups-$(date +%F).tar
```

Keep those copies somewhere safe: they include the settings file, which holds
the passwords and secret key.

**Restore** (replace the dates with the backup you want):

```sh
sudo systemctl stop agora-web.target agora-live-sessions.timer
sudo -u postgres dropdb agora
sudo -u postgres createdb --owner agora agora
sudo -u postgres pg_restore --dbname agora --no-owner --role agora \
    /var/backups/agora/agora-db-20270115-033012.dump
sudo tar -C /home/agora/agora-data -xzf /var/backups/agora/agora-media-20270115-033012.tar.gz
sudo systemctl start agora-web.target agora-live-sessions.timer
```

On a **new server**, run steps 1–4 first, copy the backed-up settings file
over `/etc/agora/agora.env`, set the database and Redis passwords from it
(see [Settings file already existed](#settings-file-already-existed)), then
restore as above and run step 6.

## How the server is secured

### The server itself

- **Firewall:** only SSH (22), HTTP (80) and HTTPS (443) are reachable from
  outside. The database, Redis and Agora's workers listen on the server only.
- **SSH:** keys only, no passwords, no root login. fail2ban blocks addresses
  that keep failing.
- **Updates:** security updates install themselves daily. A reboot is never
  automatic; see [Day to day](#day-to-day).

### Least privilege: who can touch what

- **You** (your admin account) use `sudo` for administration. Nothing runs as
  root except the setup and deploy scripts you start, and the nightly
  backup.
- **`agora`**, the account Agora runs as, has no password, no login shell
  and no `sudo`. It owns only Agora's own files: the code, its Python
  packages, uploads and logs.
- **At run time it gets even less.** The services run in a systemd sandbox
  (`deploy/systemd/`). The entire system, including the code and Python
  packages, is read-only to them. They can write only to the uploads folder
  and `/var/log/agora`. They cannot gain privileges (`NoNewPrivileges`, no
  capabilities), cannot see other users' temporary files, and cannot load
  kernel modules or change kernel settings. Even if someone found a flaw in
  Agora, they could not change its code or reach the rest of the server.
- **The settings file** `/etc/agora/agora.env`, which holds the secrets, is
  owned by root and readable only by the `agora` group (see below).
- **Root never runs anything the `agora` account could change** in the
  nightly backup and the `agora-manage` helper: both are installed as
  root-owned copies in `/usr/local/sbin`.
- **The database account** `agora` owns its own database and nothing else:
  it is not a PostgreSQL superuser and cannot create databases or roles.
- **Redis** has a password, so no other account on the server can read
  sessions or inject live-lecture messages.
- **nginx** (`www-data`) can read only the public stylesheets and scripts.
  Uploaded photos are not served by nginx at all: Agora serves them, after
  checking who is asking.

### Who can read the passwords

The database password, the Redis password and the secret key are readable
by root, and otherwise only by the one service that has to use each:

| Where | Readable by | Why that service |
| --- | --- | --- |
| `/etc/agora/agora.env` (`root:agora 0640`, in `/etc/agora`, `root:agora 0750`) | root, `agora` | Agora connects with them |
| `/etc/redis/redis.conf` (`redis:redis 0640`) | root, `redis` | Redis checks the Redis password |
| PostgreSQL | root, `postgres` | It keeps only a salted hash (SCRAM), never the password |
| `/var/backups/agora/` (`root:root 0700`) | root | |

Neither `agora` nor `redis` can log in, so in practice only someone with
root access (`sudo`) ever sees them. Your own account cannot read them
without `sudo`. The install script never shows them while you type, never
puts them on a command line (where `ps` would show them), and never prints
them. Before finishing, it checks these permissions and stops if any are
wrong. To check them yourself at any time:

```sh
sudo stat -c '%U:%G %a %n' /etc/agora /etc/agora/agora.env /etc/redis/redis.conf /var/backups/agora
```

### Agora itself

- HTTPS only, with modern TLS. Cookies are HTTPS-only. HSTS once you turn it
  on (step 8).
- Agora refuses to start with unsafe settings, such as debug mode, a weak
  secret key, wildcard hostnames or a missing setting (`deploy/preflight.sh`).
- SFU sign-in checks every ticket directly with `cas.sfu.ca` over HTTPS. An
  SFU account is never merged into an existing password account by name or
  email. Password accounts need an authenticator app.
- The web server logs never record query strings, which can hold tokens.

## Day to day

| Task | Command |
| --- | --- |
| Is it running? | `systemctl list-units 'agora-web@*'` (four Daphne workers, all "active running") |
| Restart (after editing settings) | `sudo systemctl restart agora-web.target` |
| Worker errors | `sudo journalctl -u 'agora-web@*' --since -1h` |
| Application logs | `sudo ls /var/log/agora/` |
| Scheduled lectures opening and closing | `journalctl -u agora-live-sessions --since -15min` (one line a minute) |
| Health | `curl https://<host>/health/ready/` prints `ready` |
| Last backups | `sudo ls -lh /var/backups/agora/` |
| Waiting for a reboot? | `cat /var/run/reboot-required 2>/dev/null` (reboot between classes) |
| Certificate | `sudo certbot certificates` (renews by itself) |
| Django command | `sudo agora-manage <command>` |

## Troubleshooting

### The certificate request failed (step 4)

Let's Encrypt could not reach
`http://<host>/.well-known/...`. Check that the hostname's DNS points at this
server (`dig +short <host>`), and that port 80 is open from the internet, not
just in this server's firewall (university and cloud firewalls too). Fix it
and run step 4 again.

If your institution gives you a certificate instead, put the certificate
chain at `/etc/letsencrypt/live/<host>/fullchain.pem` and the key at
`/etc/letsencrypt/live/<host>/privkey.pem` (key readable by root only), then
run step 4 again: it skips Let's Encrypt when a certificate is already
there. You then renew that certificate yourself.

### nginx: "socket() [::]:80 failed (97: Address family not supported by protocol)"

IPv6 is switched off on this server
(`test -d /proc/sys/net/ipv6 || echo off` prints `off`), and an enabled
nginx site asks to listen on it. Agora's own sites leave their IPv6 lines out
on such a server. To find the site that still asks:

```sh
sudo grep -Rn '\[::\]' /etc/nginx/sites-enabled /etc/nginx/conf.d
```

- **nginx's `default` site** (the install of nginx itself may have stopped
  with this error): `sudo sed -i '/listen \[::\]/d' /etc/nginx/sites-available/default`,
  then `sudo dpkg --configure -a`. Step 4 switches that site off later.
- **A site from an earlier installation:** switch it off with
  `sudo rm /etc/nginx/sites-enabled/<name>` (the file stays in
  `sites-available`).

Then `sudo nginx -t` and run the step again.

### Step 6 says "NOT READY", or the site shows "502 Bad Gateway"

The
workers did not start. The first lines of
`sudo journalctl -u 'agora-web@*' -n 50 --no-pager` say why, usually
`Agora deployment preflight failed: ...` followed by the setting to fix in
`/etc/agora/agora.env`. Fix it and run `sudo systemctl restart agora-web.target`.

### "We couldn't sign you in that way" after the SFU sign-in page

The reason
is in the log: `sudo journalctl -u 'agora-web@*' | grep -i cas | tail`.

- `INVALID_SERVICE`: the service URL SFU has registered is not exactly
  `https://<host>/account/cas/callback/`, often a missing trailing slash or a
  different hostname.
- `could not reach the server`: the server cannot make outbound HTTPS
  requests to `cas.sfu.ca`. Check with
  `curl -sI https://cas.sfu.ca/cas/login | head -1`.
- `INVALID_TICKET`: the ticket was used twice or expired, for example after
  pressing Back. Signing in again works.

### SFU sign-in button missing

`CAS_SERVER_URL` is empty in
`/etc/agora/agora.env`, or the workers were not restarted after setting it.

### Emails do not arrive

Look for SMTP errors in
`sudo journalctl -u 'agora-web@*' | grep -i smtp`. Check the host, port and
password, and that the server may send through that relay (some only accept
mail from listed addresses).

### Settings file already existed

Step 4 stops with "no agora database role, but /etc/agora/agora.env already
exists" (or the same for Redis). The settings file was kept from an earlier attempt or a
backup, but the database role or Redis password was not. Create them with
the passwords from the file: the database password is between `agora:` and
`@` in `DATABASE_URL`, and the Redis password is between `:` and `@` in
`REDIS_URL`.

```sh
sudo -u postgres psql -c "CREATE ROLE agora LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE"
sudo -u postgres psql -c "\password agora"         # paste the database password
printf '\n# Added by deploy/server/2-install-agora.sh\nrequirepass %s\n' 'THE-REDIS-PASSWORD' \
    | sudo tee -a /etc/redis/redis.conf >/dev/null
sudo systemctl restart redis-server
```

Then run step 4 again.

### A private repository

Give the server read-only access with a deploy key.
On the server:

```sh
sudo -u agora -H ssh-keygen -t ed25519 -N "" -f /home/agora/.ssh/id_ed25519
sudo cat /home/agora/.ssh/id_ed25519.pub
```

On GitHub, open the repository's **Settings → Deploy keys → Add deploy key**,
paste the key, and leave write access **off**. Then, in step 2, clone with
`git clone --branch sfu-login git@github.com:hezar1000/agora.git ~/agora-setup`
(using your own key), and in step 4 add
`--repo git@github.com:hezar1000/agora.git`.

## Where things are

| Path | What |
| --- | --- |
| `/etc/agora/agora.env` | Settings and secrets |
| `/home/agora/agora` | The `agora` account's copy of the code (deploys are built from it) |
| `/home/agora/agora-releases/` | One folder per deployed version; the live one and two older ones are kept |
| `/srv/agora/current` | Link to the live version |
| `/home/agora/venv` | Python packages |
| `/home/agora/agora-data/media` | Uploaded photos |
| `/var/log/agora/` | Application logs |
| `/var/backups/agora/` | Backups (root only) |
| `/etc/nginx/sites-available/agora.conf` | Web server settings |

For more on the moving parts (workers, releases, operations), see
[docs/DEPLOYING.md](../../docs/DEPLOYING.md).
