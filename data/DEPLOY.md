# Deploying the online services

The services run in a container. One required setting, one
command.

    BF2042_ADVERTISE_HOST=203.0.113.10 docker compose up -d

That address is the one players reach the machine on. Everything
handed to a client is built from it, including where Blaze lives,
so a wrong value here is the difference between a login and an
error screen. A name works as well as an address.

State (careers, players, bans, the certificate) lands in `./state`
and outlives the container. A self signed certificate is made on
first run; the game client accepts it because its validation is
patched, and nothing else should ever trust it.

Host networking is the default. The client reaches a dozen ports,
and the gateway pairs each player with their Blaze login **by
address**, so the real client address has to arrive intact. The
compose file carries a published port list for boxes where host
networking is unwelcome.

## What the box needs

- **Port 443**, or a proxy in front (below). The game asks for 443
  on whatever address it was pointed at.
- The ports in the compose file: 4430, 9000, 11000, 10040, 10041,
  42127, 42230, 44325, and UDP 25198 for the announcer.
- Little else. It is Python; a small VPS is plenty.

Keep 27270 (RCON) off the internet. Reach it through an SSH
tunnel, or set a password with
`BF2042_EXTRA_ARGS="--rcon-password secret"`.

The same goes for 8042, the web panel. It answers on the box
itself until `BF2042_PANEL_PASSWORD` is set in `.env`. The
password crosses plain HTTP, so on a public box use the tunnel
anyway.

## Sharing 443 with a web server already on the box

Move the services off 443 and let the existing nginx hand the
game's hostnames over. Set `BF2042_HTTPS_PORT=8443`, then add one
vhost. Three details matter, and each one cost an evening:

- **Claim the EA names.** A default server with
  `ssl_reject_handshake on` refuses any name it has no vhost for,
  which is every EA hostname, and the client gives up after one
  attempt.
- **Serve the game's own certificate**, not the box's. The client
  is patched to accept that one.
- **Pass gRPC as gRPC.** `proxy_pass` downgrades it to HTTP/1.1
  and the gateway answers 404, so the client logs out. gRPC paths
  carry a dotted package first, which the REST paths never do.

```nginx
server {
    listen 443 ssl;
    http2 on;
    server_name ~^.+\.ea\.com$ ~^.+\.tnt-ea\.com$ ~^.+\.dice\.se$;

    ssl_certificate     /path/to/state/server.crt;
    ssl_certificate_key /path/to/state/server.key;

    location ~ "^/[^/]+\.[^/]+/[^/]+$" {
        grpc_pass grpcs://127.0.0.1:8443;
        grpc_ssl_verify off;
        grpc_set_header Host $host;
        grpc_set_header X-Forwarded-For $remote_addr;
    }

    location / {
        proxy_pass https://127.0.0.1:8443;
        proxy_ssl_verify off;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $remote_addr;
        proxy_buffering off;
    }
}
```

`X-Forwarded-For` is required, not decoration. Without it every
player arrives as the proxy, they all pair with the same login or
with none, and the client is refused with `no live session`. The
header is believed only from loopback or a docker bridge.

## Pointing a client at it

In the game folder, beside `dinput8.dll` and `bf2042_repl.dll`:

    BF2042_REPL=1
    BF2042_REDIRECT=203.0.113.10
    BF2042_CERTBYPASS=1
    BF2042_USERNAME=<name>

An address in `BF2042_REDIRECT` rather than `1` also tells the
identity claim where to go, so the player's name reaches the right
box. Add `BF2042_HTTPS_PORT=8443` when the services sit behind a
proxy on a non standard port, which moves the client's own 443
connections to match.

## Where the game server goes

On a machine with a GPU. The engine builds a graphics device
before anything can switch rendering off, so a box with no GPU
needs a software Vulkan driver and will struggle regardless. The
services and the game server can live on different machines: point
the game server's `BF2042_REDIRECT` at the services box, and tell
the services where to find it with
`BF2042_EXTRA_ARGS="--server-list <game server address>"`.

## When it goes wrong

| what you see | what it is |
| --- | --- |
| error at "connecting to online services" | 443 refused the handshake, or the advertised address is wrong |
| client connects, then logs out at once | the redirector sent it somewhere it cannot reach; check the advertised host |
| `no live session` in the log | the proxy is hiding the client address; forward `X-Forwarded-For` |
| gateway answers 404 for a real path | gRPC arrived as HTTP/1.1; use `grpc_pass` |
| logs in as the wrong player | the identity claim expired or was lost to a restart; claims live 300s in memory |
