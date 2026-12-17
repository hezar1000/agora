# Agora

Agora is an in-class participation tracking and grading system: live hand
raising and selection, participation records and grading schemes, polls,
messages, and accounts with a second factor. It is described in the
[Agora paper](https://www.cs.ubc.ca/~kevinlb/papers/2024-Agora.pdf).

Agora grew out of the [MTA](https://www.cs.ubc.ca/~kevinlb/papers/2024-SIGCSE-MTA2.pdf)
peer-review codebase; MTA itself lives in its own repository.

## Documentation

This is the `ubc-login` branch: the Agora of `agora-2.0` and `sfu-login`,
set up for UBC, with sign-in through CWL (SAML). See
[Sign-in with UBC CWL](docs/DEPLOYING.md#sign-in-with-ubc-cwl).

- [Setting up a server](deploy/server/README.md): from a fresh Ubuntu 24.04
  server to a secured, running Agora with SFU sign-in, plus updates, backups
  and troubleshooting. Start here.
- [Deploying Agora](docs/DEPLOYING.md): the reference underneath it: what
  runs, where it lives, every setting (including CWL and CAS sign-in), releases,
  operations, and setting Agora up for your institution.
- [Classroom microphone](docs/CLASSROOM_MICROPHONE.md)
- [`.env.example`](.env.example): every production setting.
- [`deploy/`](deploy/): nginx config, systemd units, preflight checks, the
  release scripts, and the server setup scripts (`deploy/server/`).

## Interface

The pages are server-rendered Django templates on Bootstrap 5.3, which still
supplies the grid and the scripted components (modals, dropdowns, tooltips,
the phone menu). How everything looks lives in one stylesheet,
`peer_home/static/css/agora-ui.css`: design tokens (colour, type, spacing),
Bootstrap re-themed through its CSS variables, and Agora's own components
(the app shell, panels, stats, course tiles, the four participation lists).

- **Institution colour.** The accent colour is the brand colour set on the
  Institution page, so each deployment looks like its own.
- **Light and dark.** Every page follows the system setting, and a switch in
  the sidebar overrides it per browser. Use the tokens (`var(--agora-surface)`,
  `var(--agora-text-2)`, `var(--list-green)` ...) rather than fixed colours,
  or a new page will not follow the theme.
- **Type.** Inter, served from `peer_home/static/vendor/inter/` (SIL Open
  Font License), so nothing is fetched from a font CDN.

## Local development

Use Python 3.11 or newer, with a Redis server running locally (live lectures
and sign-in rate limits go through it):

```sh
python -m venv .venv && . .venv/bin/activate
pip install -r requirements_new.txt
export DJANGO_ALLOW_INSECURE_LOCAL_DEFAULTS=1 DJANGO_DEBUG=1 MFA_ENFORCED=0
python manage.py migrate
python manage.py createsuperuser
python manage.py make_participation_demo --instructor <that username>
python manage.py runserver
```

`DJANGO_ALLOW_INSECURE_LOCAL_DEFAULTS` gives SQLite, Redis on localhost and a
throwaway secret key, so nothing else needs configuring. The demo
command fills two courses with students and lectures (`--remove` takes them
out again). Sign in as the superuser and open **Institution** in the sidebar (the menu button on a phone)
to name your institution and choose its defaults. Run the tests with `python manage.py test`; CI also runs them
against PostgreSQL.

CWL sign-in needs UBC's provider to know the server, so it is not
something to try locally; the tests stand in for the provider
(`peer_account/test_saml.py`). To try SFU sign-in locally, also set `CAS_SERVER_URL=https://cas.sfu.ca/cas`
and `CAS_LOGIN_LABEL="Sign in with your SFU Computing ID"`; the sign-in page
then shows both buttons.

For production, follow [Setting up a server](deploy/server/README.md).
Production refuses to start when required secrets, hostnames, or the database
URL are missing.
