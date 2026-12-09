#!/usr/bin/env bash
# ==============================================================================
# HolyGravity — reference application run script
#
# Deploy an app in this directory with Docker Compose:
#
#   ./run.sh start      # build + start, then print access URLs
#   ./run.sh stop       # stop and remove the services
#   ./run.sh restart    # recreate the services, then print access URLs
#   ./run.sh list       # show services and published access URLs
#   ./run.sh help       # usage
#
# Defaults to docker-compose.yml next to this script. Override with
# `-f FILE` / `--file FILE` or the COMPOSE_FILE environment variable.
# ==============================================================================
set -Eeuo pipefail

SCRIPT_DIR="$(cd -P -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

COMPOSE_FILE="${COMPOSE_FILE:-docker-compose.yml}"
COMMAND=""

usage() {
    printf '%s\n' \
        'Usage: run.sh [-f FILE] <command>' \
        '' \
        'Commands:' \
        '  start    Build and start the Compose services, then print access URLs' \
        '  stop     Stop and remove the Compose services' \
        '  restart  Recreate the Compose services, then print access URLs' \
        '  list     Show services and published access URLs' \
        '  help     Show this help' \
        '' \
        'Options:' \
        '  -f, --file FILE   Compose file to use (default: docker-compose.yml)' \
        '' \
        'The COMPOSE_FILE environment variable is also honored.'
}

# Parse options that appear before the command. -f/--file may be repeated;
# the last value wins.
while [ "$#" -gt 0 ]; do
    case "$1" in
        -f|--file)
            if [ "$#" -lt 2 ]; then
                printf 'run.sh: %s requires a file argument\n' "$1" >&2
                exit 2
            fi
            COMPOSE_FILE="$2"
            shift 2
            ;;
        -h|--help)
            usage
            exit 0
            ;;
        *)
            COMMAND="$1"
            shift
            break
            ;;
    esac
done

if [ "$#" -gt 0 ]; then
    printf 'run.sh: unexpected argument: %s\n' "$1" >&2
    exit 2
fi

case "$COMMAND" in
    ''|help)
        usage
        exit 0
        ;;
    start|stop|restart|list)
        ;;
    *)
        printf 'run.sh: unknown command: %s\n' "$COMMAND" >&2
        usage >&2
        exit 2
        ;;
esac

# Only the real commands need Docker, so help works on any host.
if ! command -v docker >/dev/null 2>&1; then
    printf 'run.sh: Docker is required but "docker" was not found in PATH.\n' >&2
    printf 'Install Docker with the Compose plugin, then retry.\n' >&2
    exit 1
fi
if ! docker compose version >/dev/null 2>&1; then
    printf 'run.sh: the Docker Compose plugin ("docker compose") is not available.\n' >&2
    printf 'Install the Compose plugin, then retry.\n' >&2
    exit 1
fi

compose() {
    docker compose -f "$COMPOSE_FILE" "$@"
}

show_services_and_ports() {
    compose ps --all
    printf '\nPublished ports (access URLs):\n'
    compose ps --format '{{.Ports}}' 2>/dev/null \
        | tr ',' '\n' \
        | sed -nE 's/.*:([0-9]+)->[0-9]+\/(tcp|udp).*/http:\/\/127.0.0.1:\1/p' \
        | sort -u
}

case "$COMMAND" in
    start)
        compose up -d --build || exit $?
        show_services_and_ports
        ;;
    stop)
        compose down || exit $?
        ;;
    restart)
        compose down || exit $?
        compose up -d --build || exit $?
        show_services_and_ports
        ;;
    list)
        show_services_and_ports
        ;;
esac
