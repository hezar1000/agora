"""The project package's old name, kept so a server set up from main keeps
running on the ubc-login branch.

UBC's server has systemd units (and possibly cron jobs or shells) that name
``mta2.settings`` and ``mta2.asgi:application``. The package is ``agora``
now; these modules only forward to it, so nothing that still uses the old
names fails to start. New configuration should name ``agora`` directly.
"""
