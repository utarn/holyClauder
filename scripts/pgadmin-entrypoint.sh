#!/bin/sh
# ==============================================================================
# HolyGravity — pgAdmin entrypoint wrapper
#
# pgAdmin reads server passwords from a per-user .pgpass file, not from
# servers.json (the JSON loader silently ignores password fields). The image's
# own PGPASS_FILE copy runs only when the config database is first created, so
# rotating POSTGRES_PASSWORD would leave a stale saved password. This wrapper
# regenerates the default connection and the .pgpass file on every start, then
# hands off to the stock pgAdmin entrypoint.
#
# Compose sets SCRIPT_NAME=/database; the terminal router forwards the prefix
# unchanged and sets the matching X-Script-Name header.
# ==============================================================================
set -eu

: "${POSTGRES_PASSWORD:?POSTGRES_PASSWORD is required}"
: "${PGADMIN_DEFAULT_EMAIL:?PGADMIN_DEFAULT_EMAIL is required}"
POSTGRES_USER="${POSTGRES_USER:-holygravity}"
POSTGRES_DB="${POSTGRES_DB:-holygravity}"
PGADMIN_SERVER_JSON_FILE="${PGADMIN_SERVER_JSON_FILE:-/var/lib/pgadmin/servers.json}"

if [ ! -d /var/lib/pgadmin ] || [ ! -w /var/lib/pgadmin ]; then
    printf '[pgadmin-entrypoint] ERROR: /var/lib/pgadmin is not writable by uid %s; reset the pgadmin_data volume.\n' "$(id -u)" >&2
    exit 1
fi

# Match pgAdmin's web/pgadmin/utils/paths.py:preprocess_username so the file
# lands in the logged-in user's storage directory.
storage_user="$(printf '%s' "$PGADMIN_DEFAULT_EMAIL" | sed -e 's|@|_|g' -e 's|/|slash|g' -e 's|\\|slash|g')"
case "$storage_user" in
    [0-9]*) storage_user="pga_user_${storage_user}" ;;
esac
storage_dir="/var/lib/pgadmin/storage/${storage_user}"
mkdir -p "$storage_dir"

# Generate the default connection. The password is deliberately absent; pgAdmin
# reads it from the .pgpass file named by ConnectionParameters.passfile.
/venv/bin/python3 - "$PGADMIN_SERVER_JSON_FILE" "$POSTGRES_DB" "$POSTGRES_USER" <<'PY'
import json
import sys

path, database, username = sys.argv[1:4]
config = {
    "Servers": {
        "1": {
            "Name": "HolyGravity",
            "Group": "Servers",
            "Host": "postgres",
            "Port": 5432,
            "MaintenanceDB": database,
            "Username": username,
            "ConnectionParameters": {
                "sslmode": "prefer",
                "connect_timeout": 10,
                "passfile": ".pgpass",
            },
        }
    }
}
with open(path, "w", encoding="utf-8") as handle:
    json.dump(config, handle, indent=2)
    handle.write("\n")
PY

# pgpass format: host:port:database:user:password. Rewritten every start.
umask 077
printf '%s:%s:%s:%s:%s\n' \
    "postgres" "5432" "$POSTGRES_DB" "$POSTGRES_USER" "$POSTGRES_PASSWORD" \
    > "${storage_dir}/.pgpass"
chmod 600 "${storage_dir}/.pgpass"
umask 022

exec /entrypoint.sh
