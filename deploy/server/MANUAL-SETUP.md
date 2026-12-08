# Setting up the server by hand, one command at a time

This guide does what `1-secure-host.sh`, `2-install-agora.sh` and
`3-deploy.sh` do, but as separate commands you type yourself. After each
step there is a **Check** that shows how to confirm it worked before you
move on, and what to do if it did not.

The server you end up with is identical to the one the scripts build: same
accounts, paths, permissions and services. So you can mix the two. For
example, set up by hand now and use `3-deploy.sh` for updates later, or
follow [README.md](README.md) for everything after the first deploy.

How to read each step:

- **Do**: the commands. Run them in order, one block at a time.
- **Check**: commands that prove the step worked, with what they should print.
  Do not go on until the check passes.
- **If it fails**: the usual causes.

Lines starting with `#` inside a command block are comments; you can paste
them, the shell ignores them.

Contents:

- [Before you start](#before-you-start)
- Part 1, secure the server: [steps 1–6](#part-1-secure-the-server)
- Part 2, install the software: [steps 7–11](#part-2-install-the-software)
- Part 3, the agora account and code: [steps 12–14](#part-3-the-agora-account-and-the-code)
- Part 4, passwords and settings: [steps 15–19](#part-4-passwords-and-settings)
- Part 5, HTTPS and nginx: [steps 20–21](#part-5-https-and-nginx)
- Part 6, services: [step 22](#part-6-services)
- Part 7, first deploy: [steps 23–28](#part-7-the-first-deploy)
- [After the first deploy](#after-the-first-deploy)
- [Updating Agora by hand](#updating-agora-by-hand)

---

## Before you start

You need the same things as for the scripts. They are explained in
[README.md, step 0](README.md#0-before-you-start):

- a freshly installed **Ubuntu 24.04 LTS** server;
- a **hostname** whose DNS A (and AAAA, if any) record points at the server;
- **ports 80 and 443** open to the server from the internet;
- an **SMTP account** for email (you can start without one, see step 18);
- the `sfu-login` branch **pushed to GitHub**.

### Variables used throughout

Many commands below use `$DOMAIN`, `$EMAIL`, `$BRANCH` and `$REPO`. Set them
now, replacing the hostname and email with yours:

```sh
DOMAIN=agora.sfu.ca
EMAIL=you@sfu.ca
BRANCH=sfu-login
REPO=https://github.com/hezar1000/agora.git
```

**Check:**

```sh
echo "domain=$DOMAIN email=$EMAIL branch=$BRANCH repo=$REPO"
```

It prints your four values, none empty.

> **Every time you log in again** (after a reboot, a dropped connection, or
> the next day), paste the four lines above again, and run `cd /`. The shell
> forgets them when you log out. If a command prints something like
> `https:///health/ready/` or `-d ""`, a variable is empty.

---

## Part 1: Secure the server

### Step 1. Log in with your own admin account

Work as an ordinary account that can use `sudo` and logs in with an SSH key,
never as `root`. Cloud servers usually give you one (often `ubuntu`) already;
if so, skip to the check.

**Do** (only if you have nothing but `root`). Log in as root, then, replacing
`yourname`:

```sh
adduser yourname                      # choose a strong password; sudo asks for it
usermod -aG sudo yourname
mkdir -p /home/yourname/.ssh
cp ~/.ssh/authorized_keys /home/yourname/.ssh/
chown -R yourname:yourname /home/yourname/.ssh
chmod 700 /home/yourname/.ssh
chmod 600 /home/yourname/.ssh/authorized_keys
```

Log out, and from **your own computer** log in as the new account:

```sh
ssh yourname@<your hostname>
```

**Check** (on the server, as your admin account):

```sh
whoami                     # your account name, not root
sudo whoami                # root
ls -l ~/.ssh/authorized_keys
```

The last line shows a file that is not empty (size above 0), owned by you,
with permissions `-rw-------`.

```sh
lsb_release -ds            # Ubuntu 24.04.x LTS
```

**If it fails:** no SSH key yet? On your own computer run
`ssh-keygen -t ed25519`, then `ssh-copy-id yourname@<server>`. If
`lsb_release` shows an older Ubuntu, reinstall with 24.04: older releases
ship a Python that is too old.

From here on, start every session with:

```sh
cd /
```

Commands that run as other accounts (`postgres`, `agora`) cannot read your
home folder, and print a harmless but confusing warning if you are in it.

### Step 2. Install all updates

**Do:**

```sh
sudo apt-get update
sudo apt-get full-upgrade -y
```

**Check:**

```sh
apt list --upgradable 2>/dev/null | tail -n +2
```

Prints nothing, or only a few packages Ubuntu is rolling out gradually
("phased updates"), which is normal.

```sh
[ -f /var/run/reboot-required ] && echo "REBOOT NEEDED" || echo "no reboot needed"
```

If it says `REBOOT NEEDED`, run `sudo reboot`, wait a minute, log back in,
`cd /`, and set the [variables](#variables-used-throughout) again.

### Step 3. Turn on automatic security updates

**Do:**

```sh
sudo apt-get install -y unattended-upgrades
printf 'APT::Periodic::Update-Package-Lists "1";\nAPT::Periodic::Unattended-Upgrade "1";\n' \
    | sudo tee /etc/apt/apt.conf.d/20auto-upgrades
```

**Check:**

```sh
apt-config dump | grep -E 'Periodic::(Update-Package-Lists|Unattended-Upgrade) '
```

Prints both settings with `"1"`:

```text
APT::Periodic::Update-Package-Lists "1";
APT::Periodic::Unattended-Upgrade "1";
```

```sh
systemctl is-enabled unattended-upgrades     # enabled
```

Security updates now install daily. The server is never rebooted
automatically; see [Day to day](README.md#day-to-day) for how to tell when a
reboot is waiting.

### Step 4. Turn on the firewall

Only SSH (22), HTTP (80) and HTTPS (443) will be reachable from outside.
**Allow SSH before enabling the firewall**, or you lock yourself out.

**Do:**

```sh
sudo apt-get install -y ufw
sudo ufw default deny incoming
sudo ufw default allow outgoing
sudo ufw allow OpenSSH
sudo ufw allow 80/tcp
sudo ufw allow 443/tcp
```

Before enabling, look at the rules you added:

```sh
sudo ufw show added
```

It must list `ufw allow OpenSSH`, `ufw allow 80/tcp` and `ufw allow 443/tcp`.
Only then:

```sh
sudo ufw enable            # answer y to "may disrupt existing ssh connections"
```

**Check:**

```sh
sudo ufw status verbose
```

```text
Status: active
Default: deny (incoming), allow (outgoing), deny (routed)
...
22/tcp (OpenSSH)           ALLOW IN    Anywhere
80/tcp                     ALLOW IN    Anywhere
443/tcp                    ALLOW IN    Anywhere
(and the same three again with (v6))
```

Then, **without closing your current session**, open a second terminal on
your own computer and log in again (`ssh yourname@<your hostname>`). It must
work.

**If it fails:** if the new login hangs, use the session that is still open
to run `sudo ufw allow OpenSSH` (or `sudo ufw disable`) and check again. If
your SSH runs on a port other than 22, allow that port instead
(`sudo ufw allow 2222/tcp`).

### Step 5. Install fail2ban

fail2ban blocks addresses that keep failing to log in over SSH.

**Do:**

```sh
sudo apt-get install -y fail2ban
sudo systemctl enable --now fail2ban
```

**Check:**

```sh
systemctl is-active fail2ban          # active
sudo fail2ban-client status sshd
```

The second command starts with `Status for the jail: sshd`. (Ubuntu turns
the SSH jail on by default.)

### Step 6. Make SSH accept keys only, and refuse root

This step turns off password logins. **First make sure your key works**, or
you lock yourself out.

**Check first:**

```sh
sudo journalctl -u ssh --since today | grep "Accepted publickey for $USER" | tail -1
```

It must print a line such as
`Accepted publickey for yourname from 203.0.113.5 port 51514 ssh2: ED25519 ...`.
If it prints nothing, or shows `Accepted password`, go back to
[step 1](#step-1-log-in-with-your-own-admin-account) and set up your key.

**Do:**

```sh
sudo tee /etc/ssh/sshd_config.d/01-agora-hardening.conf >/dev/null <<'EOF'
# Written by hand from deploy/server/MANUAL-SETUP.md (same as 1-secure-host.sh)
PermitRootLogin no
PasswordAuthentication no
KbdInteractiveAuthentication no
PubkeyAuthentication yes
X11Forwarding no
MaxAuthTries 4
EOF
```

The file name starts with `01-` on purpose: SSH keeps the first value it
reads for each setting, and cloud images turn passwords on in
`50-cloud-init.conf`, which is read later.

Test the configuration before applying it:

```sh
sudo mkdir -p /run/sshd
sudo sshd -t && echo "config OK"
```

Only if it prints `config OK`:

```sh
sudo systemctl try-reload-or-restart ssh
```

Your open session stays connected.

**Check** on the server:

```sh
sudo sshd -T | grep -E '^(permitrootlogin|passwordauthentication|kbdinteractiveauthentication|pubkeyauthentication|maxauthtries) '
```

```text
permitrootlogin no
pubkeyauthentication yes
passwordauthentication no
kbdinteractiveauthentication no
maxauthtries 4
```

(the order may differ). Then, from **your own computer**, keeping the old
session open:

```sh
ssh yourname@<your hostname> 'echo key login works'
# prints: key login works

ssh -o PubkeyAuthentication=no yourname@<your hostname>
# prints: Permission denied (publickey).

ssh root@<your hostname>
# prints: Permission denied (publickey).
```

**If it fails:** if `sshd -t` prints an error, delete the file
(`sudo rm /etc/ssh/sshd_config.d/01-agora-hardening.conf`) and check for a
typo. If the key login stops working, use the session that is still open to
delete the file and run `sudo systemctl restart ssh`.

---

## Part 2: Install the software

Each piece is installed and checked on its own. They are configured in
later steps.

### Step 7. PostgreSQL (the database)

**Do:**

```sh
sudo apt-get install -y postgresql
```

**Check:**

```sh
systemctl is-active postgresql                         # active
sudo -u postgres psql -tAc 'SELECT version()'          # PostgreSQL 16.x ...
sudo -u postgres psql -tAc 'SHOW listen_addresses'     # localhost
sudo ss -ltnp | grep ':5432'
```

The last command shows PostgreSQL listening on `127.0.0.1:5432` and
`[::1]:5432` only: reachable from this server, not from outside.

### Step 8. Redis (live lectures and sessions)

**Do:**

```sh
sudo apt-get install -y redis-server
```

**Check:**

```sh
systemctl is-active redis-server                 # active
redis-cli ping                                   # PONG
grep -E '^bind ' /etc/redis/redis.conf           # bind 127.0.0.1 -::1
sudo ss -ltnp | grep ':6379'                     # 127.0.0.1:6379 and [::1]:6379 only
```

Redis has no password yet; it gets one in [step 17](#step-17-give-redis-its-password).

### Step 9. nginx (the web server)

**Do:**

```sh
sudo apt-get install -y nginx
```

**Is IPv6 switched off on this server?** Some university servers have it
off. nginx then cannot listen on IPv6, and refuses to start with any site
that asks it to, including its own default site. Find out now:

```sh
test -d /proc/sys/net/ipv6 && echo "IPv6 on" || echo "IPv6 off"
```

If it says `IPv6 off`, the install above probably ended with an error
such as `nginx: [emerg] socket() [::]:80 failed (97: Address family not
supported by protocol)`. Remove the IPv6 line from the default site and
let the install finish:

```sh
sudo sed -i '/listen \[::\]/d' /etc/nginx/sites-available/default
sudo dpkg --configure -a
sudo systemctl start nginx
```

Steps 20 and 21 each have one line that does the same for Agora's sites.

**Check** on the server:

```sh
systemctl is-active nginx                         # active
curl -sI http://localhost | head -1               # HTTP/1.1 200 OK
```

Then the most useful check in this guide: on **your own computer**, open
`http://<your hostname>` in a browser (plain `http`). You should see
**Welcome to nginx!**. That proves, in one go, that your DNS points at this
server, port 80 is open all the way from the internet, and the firewall lets
it through, which is exactly what the HTTPS certificate in step 20 needs.

**If it fails:** if the browser cannot connect, check DNS on your computer
(`dig +short <your hostname>` should print the server's public address) and
ask whoever runs the network in front of the server (university or cloud
firewall) to allow inbound 80 and 443.

Now hide nginx's version number from visitors:

**Do:**

```sh
echo "server_tokens off;" | sudo tee /etc/nginx/conf.d/agora-hide-version.conf
sudo nginx -t
sudo systemctl reload nginx
```

**Check:**

```sh
curl -sI http://localhost | grep -i '^server'     # Server: nginx   (no version)
```

### Step 10. Python, git and curl

**Do:**

```sh
sudo apt-get install -y python3 python3-venv git curl ca-certificates
```

**Check:**

```sh
python3 --version                  # Python 3.12.x (anything 3.11 or newer)
python3 -m venv --help >/dev/null && echo "venv OK"
git --version
curl --version | head -1
```

### Step 11. certbot (HTTPS certificates)

**Do:**

```sh
sudo apt-get install -y certbot
```

**Check:**

```sh
certbot --version
systemctl list-timers certbot.timer
```

The timer line shows when certbot next runs: it renews certificates by
itself. The certificate itself comes in step 20.

---

## Part 3: The agora account and the code

### Step 12. Create the `agora` service account and its folders

Agora runs as its own account, `agora`: no password, no login shell, no
`sudo`. It owns Agora's code, uploads and logs, and nothing else.

**Do:**

```sh
sudo adduser --system --group --home /home/agora --shell /usr/sbin/nologin agora
sudo chmod 0711 /home/agora

sudo install -d -o agora -g agora -m 0750 /home/agora/agora-releases
sudo install -d -o agora -g agora -m 0755 /home/agora/agora-data
sudo install -d -o agora -g agora -m 0755 /home/agora/agora-data/staticfiles
sudo install -d -o agora -g agora -m 0750 /home/agora/agora-data/media
sudo install -d -o agora -g agora -m 0755 /srv/agora
sudo install -d -o agora -g agora -m 0750 /var/log/agora
sudo install -d -o root  -g agora -m 0750 /etc/agora
```

What each folder is for: [Where things are](README.md#where-things-are).

**Check:**

```sh
id agora
```

Shows only the `agora` group: `uid=...(agora) gid=...(agora) groups=...(agora)`.
It must **not** list `sudo`, `adm` or `root`.

```sh
getent passwd agora          # ends in :/home/agora:/usr/sbin/nologin
sudo passwd -S agora         # second word is L (locked: no password)
sudo stat -c '%-6U %-6G %a  %n' /home/agora /home/agora/agora-releases \
    /home/agora/agora-data /home/agora/agora-data/staticfiles \
    /home/agora/agora-data/media /srv/agora /var/log/agora /etc/agora
```

```text
agora  agora  711  /home/agora
agora  agora  750  /home/agora/agora-releases
agora  agora  755  /home/agora/agora-data
agora  agora  755  /home/agora/agora-data/staticfiles
agora  agora  750  /home/agora/agora-data/media
agora  agora  755  /srv/agora
agora  agora  750  /var/log/agora
root   agora  750  /etc/agora
```

### Step 13. Download the code

**Do:**

```sh
sudo -u agora -H git clone --branch "$BRANCH" "$REPO" /home/agora/agora
```

**Check:**

```sh
sudo -u agora -H git -C /home/agora/agora branch --show-current   # sfu-login
sudo -u agora -H git -C /home/agora/agora log -1 --oneline         # the latest commit you pushed
```

**If it fails:** `Authentication failed` or `Repository not found` means
the repository is private: see
[A private repository](README.md#a-private-repository), then use the
`git@github.com:...` address as `$REPO`.

### Step 14. Install the Python packages

They go into one virtual environment, `/home/agora/venv`, owned by `agora`.

**Do:**

```sh
sudo -u agora -H python3 -m venv /home/agora/venv
sudo -u agora -H /home/agora/venv/bin/pip install --upgrade pip
sudo -u agora -H /home/agora/venv/bin/pip install -r /home/agora/agora/requirements_new.txt
```

The last command takes a minute or two.

**Check:**

```sh
sudo -u agora -H /home/agora/venv/bin/pip check
# No broken requirements found.

sudo -u agora -H /home/agora/venv/bin/python -c 'import django, daphne, channels_redis, psycopg; print("Django", django.get_version())'
# Django 5.2.x
```

---

## Part 4: Passwords and settings

Agora reads all its settings from one file, `/etc/agora/agora.env`. It
starts as a copy of the repository's `.env.example`.

### Step 15. Create the settings file and fill in the secrets

**Do.** Copy the template, readable only by root and the `agora` group:

```sh
sudo install -o root -g agora -m 0640 /home/agora/agora/.env.example /etc/agora/agora.env
```

Put your hostname in the three lines that need it:

```sh
sudo sed -i "s/agora\.example\.edu/$DOMAIN/g" /etc/agora/agora.env
sudo grep -E '^(DJANGO_ALLOWED_HOSTS|DJANGO_CSRF_TRUSTED_ORIGINS|AGORA_PROBE_HOST)=' /etc/agora/agora.env
```

The second command shows your hostname in all three, with `https://` in
front of it in the CSRF line.

Now generate the three secrets:

```sh
python3 -c 'import secrets; print("database password:", secrets.token_hex(32)); print("redis password:   ", secrets.token_hex(32)); print("secret key:       ", secrets.token_urlsafe(64))'
```

**Leave this output on the screen.** You paste these values into the settings
file now, and the two passwords again in steps 16 and 17. They are
letters and digits only, so nothing needs escaping. (If you choose your own
passwords instead, use only letters and digits, at least 20 of them:
`@`, `:` and `/` would break the URLs below.)

Open the settings file:

```sh
sudo nano /etc/agora/agora.env
```

In the **Set by the install script** section at the top, replace the
`replace-me` parts of the first three lines, so they read:

```ini
DJANGO_SECRET_KEY=<the secret key>
DATABASE_URL=postgresql://agora:<the database password>@127.0.0.1:5432/agora
REDIS_URL=redis://:<the redis password>@127.0.0.1:6379/0
```

Note the `:` before the Redis password: Redis has no username. Do not touch
the email lines yet. Save with **Ctrl+O**, **Enter**; quit with **Ctrl+X**.

**Check:**

```sh
sudo grep -n 'replace-me' /etc/agora/agora.env
```

Only the email lines (`EMAIL_HOST`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`,
`DEFAULT_FROM_EMAIL`) may still appear. Then check the file reads correctly
in bash, the way the services read it:

```sh
sudo bash -c 'set -a; . /etc/agora/agora.env; set +a; echo "host=$AGORA_PROBE_HOST key_length=${#DJANGO_SECRET_KEY}"'
# host=agora.sfu.ca key_length=86
```

The key length must be at least 50. Any `command not found` error means a
line with spaces lost its double quotes.

### Step 16. Create the database and its account

The `agora` database account owns its own database and nothing else: it is
not a superuser and cannot create databases or accounts.

**Do:**

```sh
sudo -u postgres createuser --login --no-superuser --no-createdb --no-createrole --pwprompt agora
```

It asks twice for the password: paste the **database password** from
step 15 (nothing is shown as you paste). Then:

```sh
sudo -u postgres createdb --owner agora agora
```

**Check:**

```sh
sudo -u postgres psql -tAc "SELECT rolname, rolsuper, rolcreatedb, rolcreaterole FROM pg_roles WHERE rolname='agora'"
# agora|f|f|f

sudo -u postgres psql -tAc "SELECT pg_get_userbyid(datdba) FROM pg_database WHERE datname='agora'"
# agora
```

Now prove that the password in the settings file is the one the database
accepts, connecting exactly as Agora will:

```sh
sudo bash -c 'set -a; . /etc/agora/agora.env; exec /home/agora/venv/bin/python -c "import os, psycopg; print(psycopg.connect(os.environ[\"DATABASE_URL\"]).execute(\"SELECT current_user, current_database()\").fetchone())"'
# ('agora', 'agora')
```

**If it fails:** `password authentication failed` means the password typed
at `createuser` differs from the one in `DATABASE_URL`. Set it again with
`sudo -u postgres psql -c '\password agora'` and paste the one from the file.

### Step 17. Give Redis its password

Without one, any account on the server could read sessions or send
live-lecture messages.

**Do:**

```sh
sudo nano /etc/redis/redis.conf
```

Go to the very end of the file (**Alt+/**) and add these two lines,
with the **Redis password** from step 15:

```ini
# Added by deploy/server/2-install-agora.sh
requirepass <the redis password>
```

(Keep that comment line exactly: the install script looks for it, so that
running it later does not add a second password.) Save and quit, then:

```sh
sudo chown redis:redis /etc/redis/redis.conf
sudo chmod 0640 /etc/redis/redis.conf
sudo systemctl restart redis-server
```

**Check:**

```sh
systemctl is-active redis-server        # active
redis-cli ping                          # (error) NOAUTH Authentication required.
```

`NOAUTH` is what you want: Redis now refuses anyone without the password.
And Agora's password works:

```sh
sudo bash -c 'set -a; . /etc/agora/agora.env; exec /home/agora/venv/bin/python -c "import os, redis; print(redis.from_url(os.environ[\"REDIS_URL\"]).ping())"'
# True
```

Now clear the passwords off your screen:

```sh
clear
```

They are kept in `/etc/agora/agora.env` (and every backup of it). To see
them later: `sudo grep -E '^(DATABASE|REDIS)_URL=' /etc/agora/agora.env`.

### Step 18. Fill in the email settings

**Do:**

```sh
sudo nano /etc/agora/agora.env
```

In the **Email: fill in** section, replace every `replace-me` with your
SMTP details, for example:

```ini
EMAIL_HOST=smtp.sfu.ca
EMAIL_PORT=587
EMAIL_USE_TLS=true
EMAIL_HOST_USER=agora-help
EMAIL_HOST_PASSWORD=the-password
DEFAULT_FROM_EMAIL=agora-help@sfu.ca
```

Look over the **Sign-in with SFU (CAS)** section too: leave it as it is
unless SFU has given you the student number attribute's name (it goes after
`CAS_STUDENT_ID_ATTRIBUTE=`). More detail:
[README.md, step 5](README.md#5-fill-in-the-email-settings).

**No SMTP account yet?** Set
`DJANGO_EMAIL_BACKEND=django.core.mail.backends.console.EmailBackend`, and put
real-looking values (no `replace-me`, no `example`) in the other email
lines. Emails are then written to the log instead of sent.

**Check:**

```sh
sudo grep -nE 'replace-me|example\.edu' /etc/agora/agora.env
```

Prints **nothing**. And the file still reads cleanly:

```sh
sudo bash -c 'set -a; . /etc/agora/agora.env; set +a; echo "from=$DEFAULT_FROM_EMAIL via $EMAIL_HOST:$EMAIL_PORT"'
```

Optional, if you use SMTP: check that the server can reach the mail server
(`timeout 5 bash -c "</dev/tcp/smtp.sfu.ca/587" && echo reachable`, using
your host and port).

### Step 19. Check who can read the passwords

**Check:**

```sh
sudo stat -c '%U:%G %a  %n' /etc/agora /etc/agora/agora.env /etc/redis/redis.conf
```

```text
root:agora 750  /etc/agora
root:agora 640  /etc/agora/agora.env
redis:redis 640  /etc/redis/redis.conf
```

Exactly these, nothing more open. Your own account cannot read them without
`sudo`:

```sh
cat /etc/agora/agora.env     # Permission denied
```

**If it fails:** fix with `sudo chown` / `sudo chmod` to the values above.
Why these values: [Who can read the passwords](README.md#who-can-read-the-passwords).

---

## Part 5: HTTPS and nginx

### Step 20. Get the HTTPS certificate

Let's Encrypt proves you control the hostname by fetching a file from
`http://<your hostname>/.well-known/acme-challenge/`. Until the certificate
exists, a small temporary site answers only that.

**Do.** Make the folder the file is served from, and turn off nginx's
welcome page:

```sh
sudo install -d -m 0755 /var/www/letsencrypt
sudo rm -f /etc/nginx/sites-enabled/default
```

Write the temporary site (this uses `$DOMAIN`, so check it is set):

```sh
sudo tee /etc/nginx/sites-available/agora-acme.conf >/dev/null <<EOF
server {
    listen 80;
    listen [::]:80;
    server_name $DOMAIN;
    location /.well-known/acme-challenge/ { root /var/www/letsencrypt; }
    location / { return 404; }
}
EOF
# Without IPv6 (step 9), drop the IPv6 line. Does nothing if IPv6 is on.
test -d /proc/sys/net/ipv6 || sudo sed -i '/listen \[::\]/d' /etc/nginx/sites-available/agora-acme.conf
sudo ln -sfn /etc/nginx/sites-available/agora-acme.conf /etc/nginx/sites-enabled/agora-acme.conf
sudo nginx -t
sudo systemctl reload-or-restart nginx
```

If `nginx -t` reports `socket() [::]:80 failed`, another enabled site still
asks for IPv6. `sudo grep -Rn '\[::\]' /etc/nginx/sites-enabled /etc/nginx/conf.d`
shows which. A site left over from an earlier installation should be
switched off (`sudo rm /etc/nginx/sites-enabled/<name>`), not edited.

**Check** that the challenge folder is reachable from outside, with a test
file:

```sh
sudo install -d -m 0755 /var/www/letsencrypt/.well-known/acme-challenge
echo "it works" | sudo tee /var/www/letsencrypt/.well-known/acme-challenge/test
```

On **your own computer**, open
`http://<your hostname>/.well-known/acme-challenge/test`. It shows
`it works`. Then remove the test file:

```sh
sudo rm /var/www/letsencrypt/.well-known/acme-challenge/test
```

**Do.** First a rehearsal against Let's Encrypt's test service, which does
not count against their limits:

```sh
sudo certbot certonly --dry-run --webroot -w /var/www/letsencrypt -d "$DOMAIN" \
    --email "$EMAIL" --agree-tos --no-eff-email
```

Only if it ends with `The dry run was successful.`, get the real one:

```sh
sudo certbot certonly --webroot -w /var/www/letsencrypt -d "$DOMAIN" \
    --email "$EMAIL" --agree-tos --no-eff-email \
    --deploy-hook "systemctl reload nginx"
```

The `--deploy-hook` makes nginx pick up each renewed certificate.

**Check:**

```sh
sudo certbot certificates
```

Lists a certificate named after your hostname, `Domains: <your hostname>`,
with an expiry date about 90 days away.

```sh
sudo ls /etc/letsencrypt/live/$DOMAIN/
# cert.pem  chain.pem  fullchain.pem  privkey.pem  README

sudo certbot renew --dry-run
# ends: Congratulations, all simulated renewals succeeded
```

**If it fails:** see
[The certificate request failed](README.md#the-certificate-request-failed-step-4).
The usual cause is DNS or port 80; go back to the browser check in step 9.

### Step 21. Install Agora's nginx site

**Do.** Make the site from the repository's `deploy/nginx.conf`, with your
hostname in place of `agora.example.edu`, and swap it in for the temporary
one:

```sh
sudo sed "s/agora\.example\.edu/$DOMAIN/g" /home/agora/agora/deploy/nginx.conf \
    | sudo tee /etc/nginx/sites-available/agora.conf >/dev/null
# Without IPv6 (step 9), drop the IPv6 lines. Does nothing if IPv6 is on.
test -d /proc/sys/net/ipv6 || sudo sed -i '/listen \[::\]/d' /etc/nginx/sites-available/agora.conf
sudo rm -f /etc/nginx/sites-enabled/agora-acme.conf /etc/nginx/sites-available/agora-acme.conf
sudo ln -sfn /etc/nginx/sites-available/agora.conf /etc/nginx/sites-enabled/agora.conf
sudo nginx -t
```

Only if it says `syntax is ok` and `test is successful`:

```sh
sudo systemctl reload nginx
```

**Check:**

```sh
ls /etc/nginx/sites-enabled/                          # agora.conf, and nothing else
grep -c 'example\.edu' /etc/nginx/sites-available/agora.conf   # 0
curl -sI http://$DOMAIN/ | head -2
```

The last command shows `HTTP/1.1 308 Permanent Redirect`: plain HTTP now
sends everyone to HTTPS.

```sh
curl -sI --resolve "$DOMAIN:443:127.0.0.1" https://$DOMAIN/ | head -1
# HTTP/1.1 502 Bad Gateway
```

**502 is correct at this point.** It means HTTPS works, and nginx is
waiting for Agora's workers, which start in step 27. (`--resolve` makes curl
reach nginx on this machine, since some networks do not let a server reach
its own public address.) In a browser, `https://<your hostname>` shows the
padlock and a 502 page.

---

## Part 6: Services

### Step 22. Install the services, helpers and nightly backup

These are copied from the repository and owned by root, so the `agora`
account cannot change what root runs.

**Do:**

```sh
SRC=/home/agora/agora/deploy

# Agora's four workers, and the timer that opens and closes scheduled lectures
sudo install -o root -g root -m 0644 \
    $SRC/systemd/agora-web@.service $SRC/systemd/agora-web.target \
    $SRC/systemd/agora-live-sessions.service $SRC/systemd/agora-live-sessions.timer \
    /etc/systemd/system/

# The backup, and the helper that runs Django commands (sudo agora-manage ...)
sudo install -o root -g root -m 0755 $SRC/server/agora-backup $SRC/server/agora-manage /usr/local/sbin/
sudo install -o root -g root -m 0644 $SRC/server/agora-backup.service $SRC/server/agora-backup.timer /etc/systemd/system/

sudo systemctl daemon-reload
sudo systemctl enable agora-web.target agora-live-sessions.timer
sudo systemctl enable --now agora-backup.timer
```

Agora's workers are **enabled** (they start at boot) but **not started**:
there is no code to run until step 23.

**Check:**

```sh
systemctl is-enabled agora-web.target agora-live-sessions.timer agora-backup.timer
# enabled
# enabled
# enabled

ls -l /usr/local/sbin/agora-backup /usr/local/sbin/agora-manage
# both -rwxr-xr-x root root

systemctl list-timers agora-backup.timer
# NEXT shows tonight, around 03:30
```

---

## Part 7: The first deploy

Agora runs from a **release**: a folder holding one exact commit, under
`/home/agora/agora-releases/release-<commit>`. The link
`/srv/agora/current` points at the live one. Updates build a new release
next to it and move the link, so you can switch back.

### Step 23. Build the release

**Do:**

```sh
SHA=$(sudo -u agora -H git -C /home/agora/agora rev-parse --short=8 HEAD)
RELEASE=/home/agora/agora-releases/release-$SHA
echo "$RELEASE"
```

The last line prints the folder name, ending in 8 hex characters. Now
unpack that commit into it:

```sh
sudo -u agora -H git -C /home/agora/agora archive -o /home/agora/agora-releases/agora-$SHA.tar "$SHA"
sudo mkdir "$RELEASE"
sudo tar -xf /home/agora/agora-releases/agora-$SHA.tar -C "$RELEASE"
sudo rm /home/agora/agora-releases/agora-$SHA.tar
sudo chown -R agora:agora "$RELEASE"
sudo chmod -R u=rwX,g=rX,o= "$RELEASE"
sudo ln -sfn /home/agora/venv "$RELEASE/.venv"
```

The last line links the shared Python packages into the release.

**Check:**

```sh
sudo ls -l "$RELEASE" | head -20
```

Shows `manage.py`, the `agora` and `peer_*` folders, `deploy`, and
`.venv -> /home/agora/venv` (use `sudo ls -la` to see the dot-file).

```sh
sudo -u agora test -r "$RELEASE/manage.py" && echo "agora can read it"
```

> `$SHA` and `$RELEASE` are forgotten on logout like the other variables.
> If you reconnect during Part 7, set them again with the first two lines
> above.

### Step 24. Point `/srv/agora/current` at the release

Nothing is live yet, so this is safe now. It also lets you use
`sudo agora-manage` in the next steps, which runs Django in the live
release, as `agora`, with the production settings.

**Do:**

```sh
sudo ln -sfn "$RELEASE" /srv/agora/current
```

**Check:**

```sh
readlink -f /srv/agora/current       # the same path as $RELEASE
```

### Step 25. Create the database tables

**Do:**

```sh
sudo agora-manage migrate --noinput
```

It lists many `Applying <app>.<migration>... OK` lines.

**Check:**

```sh
sudo agora-manage migrate --check && echo "all migrations applied"
sudo agora-manage showmigrations | grep -c '\[ \]'      # 0  (no unapplied migrations)
```

**If it fails:** `password authentication failed` or `could not connect`:
go back to the check in [step 16](#step-16-create-the-database-and-its-account).

### Step 26. Collect the stylesheets and scripts

nginx serves these directly from `/home/agora/agora-data/staticfiles`.

**Do:**

```sh
sudo agora-manage collectstatic --noinput
sudo chmod -R o+rX /home/agora/agora-data/staticfiles
```

The `chmod` is needed: the files are written readable by `agora` only, and
nginx runs as `www-data`.

**Check:**

```sh
sudo find /home/agora/agora-data/staticfiles -type f ! -perm -o+r | wc -l    # 0
ls /home/agora/agora-data/staticfiles/css/agora-ui.css                          # exists
```

### Step 27. Run the preflight check, then start Agora

The workers run `deploy/preflight.sh` every time they start, and refuse to
start if a setting is unsafe or missing. Run it by hand first, so any
problem shows here rather than in a log:

**Check:**

```sh
sudo bash -c 'set -a; . /etc/agora/agora.env; set +a; export DJANGO_SETTINGS_MODULE=agora.settings; runuser -u agora -- bash /srv/agora/current/deploy/preflight.sh' \
    && echo "PREFLIGHT PASSED"
```

It ends with `PREFLIGHT PASSED`. Along the way Django may list a warning
about HSTS (`security.W004`): that is expected until you turn HSTS on in
[README.md, step 8](README.md#8-finish-institution-settings-checks-hsts).
Warnings are fine; a line starting `Agora deployment preflight failed:`
names the setting to fix in `/etc/agora/agora.env`.

**Do:**

```sh
sudo systemctl start agora-web.target
sudo systemctl start agora-live-sessions.timer
```

**Check:**

```sh
systemctl list-units 'agora-web@*'
```

Four lines, `agora-web@8090.service` to `agora-web@8093.service`, each
`loaded active running`.

```sh
sudo ss -ltnp | grep '127.0.0.1:809'
```

Four `daphne` processes, on ports 8090–8093, on `127.0.0.1` only.

```sh
curl -s --resolve "$DOMAIN:443:127.0.0.1" https://$DOMAIN/health/ready/
# ready
```

`ready` means the workers answer through nginx and can reach both the
database and Redis.

```sh
for path in / /health/ready/ /static/css/agora-ui.css; do
  printf '%-22s %s\n' "$path" "$(curl -s -o /dev/null -w '%{http_code}' --resolve "$DOMAIN:443:127.0.0.1" "https://$DOMAIN$path")"
done
```

`/` gives `200` or `302` (a redirect to the sign-in page); the other two
give `200`.

```sh
systemctl list-timers agora-live-sessions.timer     # next run within a minute
journalctl -u agora-live-sessions -n 3 --no-pager   # recent runs, no errors
```

**If it fails:** the first lines of
`sudo journalctl -u 'agora-web@*' -n 50 --no-pager` say why. See
[Step 6 says "NOT READY"](README.md#step-6-says-not-ready-or-the-site-shows-502-bad-gateway).
After fixing a setting: `sudo systemctl restart agora-web.target`.

### Step 28. Look at it, and take a first backup

**Check** in a browser: `https://<your hostname>` shows Agora's sign-in
page with a padlock and **Sign in with your SFU Computing ID**.

**Do:**

```sh
sudo agora-backup
```

**Check:** it ends with `backed up to /var/backups/agora: agora-db-...dump (...), media, settings`.

```sh
sudo ls -l /var/backups/agora/
sudo stat -c '%U:%G %a' /var/backups/agora       # root:root 700
```

---

## After the first deploy

The server is now in the same state as after `3-deploy.sh`. Continue with
[README.md](README.md):

- [7. Make yourself an administrator](README.md#7-make-yourself-an-administrator)
- [8. Finish: institution settings, checks, HSTS](README.md#8-finish-institution-settings-checks-hsts)

and keep [Day to day](README.md#day-to-day),
[Backups and restoring](README.md#backups-and-restoring) and
[Troubleshooting](README.md#troubleshooting) handy.

---

## Updating Agora by hand

`sudo bash /home/agora/agora/deploy/server/3-deploy.sh` does all of this in
one go (see [Updating Agora](README.md#updating-agora)). To do it step by
step instead, set the [variables](#variables-used-throughout) and `cd /`
first. Deploy between classes if you can: restarting the workers drops open
lecture pages for a few seconds.

### U1. Pull the new code

```sh
sudo -u agora -H git -C /home/agora/agora fetch --prune origin
sudo -u agora -H git -C /home/agora/agora checkout "$BRANCH"
sudo -u agora -H git -C /home/agora/agora pull --ff-only origin "$BRANCH"
```

**Check:**

```sh
sudo -u agora -H git -C /home/agora/agora log -1 --oneline     # the commit you expect
readlink -f /srv/agora/current                                  # the release live now
```

If the live release already ends in that commit's hash, there is nothing to
deploy.

### U2. Check for new settings

A new version may add a setting your `/etc/agora/agora.env` lacks.

**Check:**

```sh
diff <(sudo grep -oE '^[A-Z][A-Z0-9_]*=' /home/agora/agora/.env.example | sort) \
     <(sudo grep -oE '^[A-Z][A-Z0-9_]*=' /etc/agora/agora.env | sort)
```

No output means nothing is missing. A line starting with `<` names a setting
to add: find it, with its comment, in `/home/agora/agora/.env.example`, and
add it to `/etc/agora/agora.env` with `sudo nano`
([Adding a new setting](README.md#adding-a-new-setting)). Run the `diff`
again until it prints no `<` lines. (A `>` line is a setting only your file
has, which is harmless.)

### U3. Back up

Switching back to an older release does not undo database changes, so this
backup is the way back.

```sh
sudo agora-backup
```

**Check:** it ends with `backed up to /var/backups/agora: ...`.

### U4. Build the new release

Exactly as [step 23](#step-23-build-the-release): set `SHA` and `RELEASE`,
then run its unpacking commands. Do **not** run step 24: the link moves only
in U8, once the release is ready.

Old releases pile up. Keep the live one and two before it; list them newest
first and remove the rest:

```sh
ls -dt /home/agora/agora-releases/release-*
sudo rm -rf /home/agora/agora-releases/release-<old commit>     # for each one beyond the third
```

Never remove the one `readlink -f /srv/agora/current` names.

### U5. Install any new Python packages

```sh
sudo -u agora -H /home/agora/venv/bin/pip install -r "$RELEASE/requirements_new.txt"
```

**Check:**

```sh
sudo -u agora -H /home/agora/venv/bin/pip install --dry-run -r "$RELEASE/requirements_new.txt" | grep '^Would install'
# no output: everything the new release needs is installed
sudo -u agora -H /home/agora/venv/bin/pip check
# No broken requirements found.
```

### U6. Bring the server's config files up to date

The server runs copies of the repository's nginx site, systemd units and
helpers. The nginx site is made from `nginx.conf` with your hostname filled
in and, on a server without IPv6, the IPv6 lines left out, as in step 21.
This function prints it the way it should be on this server. Paste it
once:

```sh
nginx_site() {
  sudo sed "s/agora\.example\.edu/$DOMAIN/g" "$SRC/nginx.conf" |
    if test -d /proc/sys/net/ipv6; then cat; else sed '/listen \[::\]/d'; fi
}
```

Then compare each file with the new release:

```sh
SRC=$RELEASE/deploy
for f in agora-web@.service agora-web.target agora-live-sessions.service agora-live-sessions.timer; do
  sudo cmp -s "$SRC/systemd/$f" "/etc/systemd/system/$f" || echo "CHANGED: $f"
done
for f in agora-backup.service agora-backup.timer; do
  sudo cmp -s "$SRC/server/$f" "/etc/systemd/system/$f" || echo "CHANGED: $f"
done
for f in agora-backup agora-manage; do
  sudo cmp -s "$SRC/server/$f" "/usr/local/sbin/$f" || echo "CHANGED: $f"
done
nginx_site | sudo cmp -s - /etc/nginx/sites-available/agora.conf || echo "CHANGED: nginx site"
```

No output means nothing changed: go to U7. For each `CHANGED` line:

- **A unit** (`.service`, `.target`, `.timer`): copy it as in
  [step 22](#step-22-install-the-services-helpers-and-nightly-backup), e.g.
  `sudo install -o root -g root -m 0644 $SRC/systemd/agora-web@.service /etc/systemd/system/`.
  After copying all changed units, run `sudo systemctl daemon-reload`, and
  for each changed `.timer`, `sudo systemctl restart <name>.timer`.
- **A helper**: `sudo install -o root -g root -m 0755 $SRC/server/<name> /usr/local/sbin/`.
- **The nginx site**: keep the old one, install the new one, and test it
  before reloading:

  ```sh
  sudo cp -p /etc/nginx/sites-available/agora.conf /etc/nginx/sites-available/agora.conf.previous
  nginx_site | sudo tee /etc/nginx/sites-available/agora.conf >/dev/null
  sudo nginx -t && sudo systemctl reload nginx
  ```

  If `nginx -t` fails, put the old one back
  (`sudo cp -p /etc/nginx/sites-available/agora.conf.previous /etc/nginx/sites-available/agora.conf`)
  and stop here: nothing has gone live.

**Check:** run the comparison block again. It prints nothing.

### U7. Migrate and collect static files for the new release

`sudo agora-manage` runs the *live* release, so for the new one use this
small function, which runs `manage.py` from `$RELEASE` the same way. Paste
it once:

```sh
release_manage() {
  sudo bash -c 'cd "$1" && shift && set -a && . /etc/agora/agora.env && set +a && export DJANGO_SETTINGS_MODULE=agora.settings && exec runuser -u agora -- .venv/bin/python manage.py "$@"' _ "$RELEASE" "$@"
}
```

**Do:**

```sh
release_manage migrate --noinput
release_manage collectstatic --noinput
sudo chmod -R o+rX /home/agora/agora-data/staticfiles
```

The workers still run the old code, which keeps working while the new
tables are added.

**Check:**

```sh
release_manage migrate --check && echo "all migrations applied"
sudo find /home/agora/agora-data/staticfiles -type f ! -perm -o+r | wc -l    # 0
```

### U8. Switch to the new release

**Do:**

```sh
PREVIOUS=$(readlink -f /srv/agora/current)
echo "previous: $PREVIOUS"            # note this down, for switching back
sudo ln -sfn "$RELEASE" /srv/agora/current
sudo systemctl restart agora-web.target
sudo systemctl start agora-live-sessions.timer
```

**Check:** the same checks as [step 27](#step-27-run-the-preflight-check-then-start-agora):
four workers `active running`, and

```sh
curl -s --resolve "$DOMAIN:443:127.0.0.1" https://$DOMAIN/health/ready/     # ready
```

Then sign in through a browser and click around.

### U9. If something is wrong: switch back

```sh
sudo ln -sfn "$PREVIOUS" /srv/agora/current
sudo systemctl restart agora-web.target
```

This brings back the old code only. Database changes from U7 stay; if the
old code cannot work with them, restore the backup from U3
([Backups and restoring](README.md#backups-and-restoring)). Config files
updated in U6 also stay; put back `agora.conf.previous` if the nginx site
was the problem.
