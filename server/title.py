"""Which game this server is answering for.

Two titles share one Blaze stack. Kingston is Battlefield 2042 and
Glacier is Battlefield 6 (its gRPC services live under Santiago).
Their login paths differ in a handful of places, all read off
captured traffic, and every one of them is a field here:

    Blaze          Kingston plain on 10040; Glacier behind TLS, as
                   the redirector's secure=1 says
    login          Kingston carries a one time code in AUTH;
                   Glacier carries an EA JWT in TOKN, with AUTH empty
    preAuth        Glacier adds HPLT and a login queue token, LQTK
    login reply    Glacier returns the session key in the Fire2
                   metadata, and a login queue block, LQSZ
    gRPC           Kingston's services are /client.*, Glacier's
                   /santiago.client.*, and Glacier authenticates by
                   viaJWT, then sends a bearer token on every call
    config         fetchClientConfig asks for release, or glacier-mp

One process serves one title, chosen at startup, so the choice is
held here rather than threaded through every handler.
"""
import json
from dataclasses import dataclass, field
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data"
GLACIER_DATA = DATA / "glacier"

AUTH_CODE = "code"
AUTH_JWT = "jwt"


def _load(path: Path) -> dict:
    return json.loads(path.read_text())


@dataclass(frozen=True)
class Title:
    """Everything that differs between the two games' logins."""

    key: str
    codename: str
    game: str
    auth: str
    blaze_tls: bool
    # the client prepends it to /client.*; stripped on arrival
    grpc_prefix: str
    telemetry_name: str
    namespace: str
    platform: int
    # where players, careers and bans are kept by default
    state_dir: Path
    # authored content records: quests, offers, ranks and so on
    content_path: Path
    # Kingston's preAuth and configs are data; Glacier's
    # are built in server/blaze/glacier.py
    preauth_path: Path = None
    configs_path: Path = None
    schema_overlay: Path = None
    # a union's type in a list: 0x03, or Glacier's 0x06
    union_list_type: int = 0x03
    # ports this title reaches beyond the endpoint map's
    extra_ports: tuple = ()
    # UDP port of the ping site reflector, 0 for none
    qos_port: int = 0
    login_queue: bool = False
    session_key_in_metadata: bool = False
    extra_login_fields: bool = False
    _cache: dict = field(default_factory=dict, compare=False, repr=False)

    def preauth(self) -> dict:
        if "preauth" not in self._cache:
            self._cache["preauth"] = _load(self.preauth_path)
        return self._cache["preauth"]

    def configs(self) -> dict:
        """fetchClientConfig answers, keyed by CFID."""
        if "configs" not in self._cache:
            self._cache["configs"] = _load(self.configs_path)
        return self._cache["configs"]

    def local_path(self, path: str) -> str:
        """A gRPC method path as the router names it."""
        if self.grpc_prefix and path.startswith("/" + self.grpc_prefix):
            return "/" + path[len(self.grpc_prefix) + 1:]
        return path


KINGSTON = Title(
    key="kin",
    codename="Kingston",
    game="Battlefield 2042",
    preauth_path=DATA / "preauth.json",
    configs_path=DATA / "client_configs.json",
    auth=AUTH_CODE,
    blaze_tls=False,
    grpc_prefix="",
    telemetry_name="telemetry-2042",
    namespace="cem_ea_id",
    platform=4,
    state_dir=DATA,
    content_path=DATA / "content.bfa",
)

GLACIER = Title(
    key="gla",
    codename="Glacier",
    game="Battlefield 6",
    auth=AUTH_JWT,
    blaze_tls=True,
    grpc_prefix="santiago.",
    telemetry_name="telemetry-3-common",
    namespace="steam",
    platform=24,
    state_dir=GLACIER_DATA,
    content_path=GLACIER_DATA / "content.bfa",
    schema_overlay=GLACIER_DATA / "schema_overlay.txt",
    union_list_type=0x06,
    # realtime messaging, and its websocket for EA's overlay
    extra_ports=(9000, 8095),
    qos_port=21000,
    login_queue=True,
    session_key_in_metadata=True,
    extra_login_fields=True,
)

TITLES = {title.key: title for title in (KINGSTON, GLACIER)}

_current = KINGSTON


def use(title: Title) -> Title:
    """Serve this title for the rest of the process."""
    global _current
    _current = title
    return title


def current() -> Title:
    return _current
