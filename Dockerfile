FROM python:3.12-slim

# openssl makes the self signed certificate on first run, when
# none was supplied
RUN apt-get update \
 && apt-get install -y --no-install-recommends openssl \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

COPY run.py /app/run.py
COPY server /app/server
COPY tools /app/tools
COPY data /app/data
COPY deploy/entrypoint.sh /app/entrypoint.sh
RUN chmod +x /app/entrypoint.sh

# careers, players and bans live here so they outlive the
# container. the image ships the schema and the content archive
VOLUME ["/state"]

ENV BF2042_ADVERTISE_HOST="" \
    BF2042_HTTPS_PORT=443 \
    BF2042_RCON_PORT=27270 \
    BF2042_HOST_ADMIN_PORT=27280 \
    BF2042_EXTRA_ARGS=""

ENTRYPOINT ["/app/entrypoint.sh"]
