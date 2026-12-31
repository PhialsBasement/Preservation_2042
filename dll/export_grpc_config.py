"""Embed the private backend's release config for standalone headless startup."""
import json
from pathlib import Path

root = Path(__file__).resolve().parent.parent
# Kingston's fetchClientConfig answers, once inline in handlers.py
# and now data. the DLL's headless startup embeds the release block
CONFIG_PATH = root / "data/client_configs.json"
release = json.loads(CONFIG_PATH.read_text())["release"]
for key in ("clientGrpcUrl", "clientGrpcTenancy", "gatewayClientId",
            "gatewayStatsCategory"):
    if not isinstance(release.get(key), str) or not release[key]:
        raise ValueError(f"release config requires {key}")
lines = ["/* Generated from data/client_configs.json; do not edit. */",
         "typedef struct { const char *key, *value; } HeadlessConfigEntry;",
         "static const HeadlessConfigEntry HEADLESS_RELEASE_CONFIG[] = {"]
for key, value in sorted(release.items()):
    if not isinstance(key, str) or not isinstance(value, str):
        raise ValueError("release config must contain string pairs")
    lines.append("    {%s, %s}," % (json.dumps(key), json.dumps(value)))
lines += ["};", ""]
output = root / "dll/runtime/headless_release_config.h"
output.write_text("\n".join(lines))
