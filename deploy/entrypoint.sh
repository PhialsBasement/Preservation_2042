#!/bin/sh
set -eu

# The address players reach this box on. Everything the client is
# handed is built from it, including where Blaze lives, so a wrong
# one here is the difference between a login and an error screen.
if [ -z "${BF2042_ADVERTISE_HOST:-}" ]; then
    echo "BF2042_ADVERTISE_HOST is not set." >&2
    echo "Set it to the address players reach this machine on," >&2
    echo "for example 203.0.113.10 or play.example.com." >&2
    exit 2
fi

STATE="${BF2042_STATE:-/state}"
mkdir -p "$STATE/careers"

CERT="$STATE/server.crt"
KEY="$STATE/server.key"
if [ ! -f "$CERT" ] || [ ! -f "$KEY" ]; then
    echo "making a self signed certificate in $STATE"
    openssl req -x509 -newkey rsa:2048 -nodes -days 3650 \
        -keyout "$KEY" -out "$CERT" \
        -subj "/CN=$BF2042_ADVERTISE_HOST" \
        -addext "subjectAltName=DNS:*.ea.com,DNS:*.tnt-ea.com,DNS:*.dice.se"
    chmod 600 "$KEY"
fi

PORT="${BF2042_HTTPS_PORT:-443}"
# only a non standard port belongs in the advertised URL: the
# client appends nothing, so :443 would be spelled out for no
# reason and a name with a port reads worse in a log
if [ "$PORT" = "443" ]; then
    ADVERTISE="https://$BF2042_ADVERTISE_HOST"
else
    ADVERTISE="https://$BF2042_ADVERTISE_HOST:$PORT"
fi

echo "advertising $ADVERTISE"

exec python3 -u run.py \
    --host 0.0.0.0 \
    --https-port "$PORT" \
    --advertise "$ADVERTISE" \
    --careers "$STATE/careers" \
    --players "$STATE/players.json" \
    --bans "$STATE/bans.json" \
    --cert "$CERT" \
    --key "$KEY" \
    --no-self-host \
    --rcon-port "${BF2042_RCON_PORT:-27270}" \
    --host-admin-port "${BF2042_HOST_ADMIN_PORT:-27280}" \
    ${BF2042_EXTRA_ARGS:-}
