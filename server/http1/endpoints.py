"""The REST surface the client hits before it reaches Blaze.

Boot order observed in captured traffic: fetch CA certificates, ask
the redirector where Blaze lives, exchange an OAuth token, pull the
client configuration, accept the legal documents, then start sending
telemetry.

The client configuration reply is the important one. It is the hinge
that points the client at a set of service URLs, so serving our own
base address here is what moves the client off EA's infrastructure
without patching the game.

Response shapes marked provisional were not fully observed in the
capture and are our own construction.
"""
import json
from dataclasses import dataclass, field
from pathlib import Path

ENDPOINTS_PATH = Path(__file__).resolve().parent.parent.parent \
    / "data" / "endpoints.json"
# names this server answers on that EA's map never carried
INVENTED = ("eadp.antaeus.grpc", "eadp.social.grpc", "kingston.client.grpc")


def load_endpoints() -> dict:
    """EA's service map, preserved by tools/extract_endpoints.py."""
    if ENDPOINTS_PATH.exists():
        return json.loads(ENDPOINTS_PATH.read_text())
    return {}


ENDPOINTS = load_endpoints()


def _is_address(value) -> bool:
    """Some entries are plain numbers, such as a timeout."""
    return isinstance(value, str) and "://" in value


def _rewrite(value, base: str):
    """One endpoint pointed at us, port and path kept."""
    if _is_address(value) is False:
        return value
    _scheme, _, rest = value.partition("://")
    host_port, slash, tail = rest.partition("/")
    _host, _, port = host_port.partition(":")
    out = f"{base}:{port}" if port else base
    return out + "/" + tail if slash else out


def endpoint_ports() -> set:
    """Every port the map tells the client to connect on."""
    found = set()
    for value in ENDPOINTS.values():
        if _is_address(value) is False:
            continue
        host_port = value.partition("://")[2].partition("/")[0]
        _host, _, port = host_port.partition(":")
        if port.isdigit() and int(port) > 0:
            found.add(int(port))
    return found


@dataclass
class ServiceConfig:
    """Where our services live, as advertised to the client."""

    base_url: str = "https://localhost"
    blaze_host: str = "127.0.0.1"
    blaze_port: int = 10040
    service_name: str = "bf-2021-pc-gen5"
    platform: str = "pc"
    environment: str = "prod"

    def url(self, path: str) -> str:
        return f"{self.base_url}{path}"


@dataclass
class Response:
    status: int = 200
    reason: str = "OK"
    headers: dict = field(default_factory=dict)
    body: bytes = b""

    @classmethod
    def json(cls, payload, status: int = 200) -> "Response":
        raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        return cls(status=status, headers={"Content-Type": "application/json"},
                   body=raw)

    @classmethod
    def text(cls, body: str, content_type: str = "text/html") -> "Response":
        return cls(headers={"Content-Type": content_type},
                   body=body.encode("utf-8"))

    @classmethod
    def empty(cls, status: int = 200) -> "Response":
        return cls(status=status)

    def to_bytes(self) -> bytes:
        lines = [f"HTTP/1.1 {self.status} {self.reason}"]
        headers = dict(self.headers)
        headers["Content-Length"] = str(len(self.body))
        headers.setdefault("Connection", "keep-alive")
        for name, value in headers.items():
            lines.append(f"{name}: {value}")
        head = "\r\n".join(lines) + "\r\n\r\n"
        return head.encode("latin-1") + self.body


class Router:
    """Longest prefix routing, which suits the client's URL shapes."""

    def __init__(self):
        self._routes = []

    def add(self, method: str, prefix: str, handler):
        self._routes.append((method.upper(), prefix, handler))
        self._routes.sort(key=lambda entry: len(entry[1]), reverse=True)

    def dispatch(self, method: str, path: str, session, body: bytes = b""):
        for route_method, prefix, handler in self._routes:
            if route_method == method.upper() and path.startswith(prefix):
                return handler(path, session, body)
        return Response.empty(404)


def build_router(config: ServiceConfig) -> Router:
    router = Router()

    def oauth_token(path, session, body):
        """Observed: a JSON object carrying access_token.

        Glacier's client passes the token on to Blaze and viaJWT and
        reads the account out of it, so it gets a JWT.
        """
        from .. import title as titles
        from .. import tokens
        minted = (tokens.nucleus_token(session)
                  if titles.current().auth == titles.AUTH_JWT
                  else f"AT0:{session.persona.persona_id}")
        token = session.access_token or minted
        session.access_token = token
        return Response.json({
            "access_token": token,
            "token_type": "Bearer",
            "expires_in": 14400,
            "id_token": None,
            "refresh_token": None,
        })

    def redirector(path, session, body):
        """Tells the client which Blaze instance to connect to (XML TDF)."""
        from ..blaze.redirector import Redirector
        from ..hold import wait_for_release
        wait_for_release("redirector")
        from .. import title as titles
        xml = Redirector(config.blaze_host, config.blaze_port).xml()
        headers = {"Content-Type": "application/xml"}
        if titles.current() is titles.GLACIER:
            # Glacier's redirector names itself in these
            headers.update({"X-BLAZE-COMPONENT": "redirector",
                            "X-BLAZE-COMMAND": "getServerInstance",
                            "X-BLAZE-ERRORCODE": "0",
                            "X-BLAZE-SEQNO": "0"})
        return Response(headers=headers, body=xml)

    def find_ca_certificates(path, session, body):
        return Response.empty(200)

    def client_config(path, session, body):
        """Every service the client will ever reach, pointed at us.

        This is the map the client reads its addresses out of, and
        anything missing from it is a service it can never dial. We
        used to answer with five names of our own, which is why the
        realtime messaging channel was resolved a thousand times a
        session and never connected to: it had no endpoint.

        The map is preserved from the capture and rewritten here,
        keeping each port, so a service EA put on 9000 stays on
        9000 and lands on us.
        """
        served = {name: _rewrite(value, config.base_url)
                  for name, value in ENDPOINTS.items()}
        for name in INVENTED:
            served.setdefault(name, config.base_url)
        return Response.json(served)

    def glacier() -> bool:
        from .. import title as titles
        return titles.current() is titles.GLACIER

    def legal_document(path, session, body):
        """The document asked for.

        The terms and the privacy policy are ours, for both games.
        Glacier asks for others too, such as EA Play's, and gets
        EA's document for the path, from content.
        """
        from .. import legal
        ours = legal.for_path(path)
        if ours is not None:
            return Response.text(ours, "text/html;charset=UTF-8")
        if glacier():
            key = path.split("/legalapp/", 1)[1].split("?")[0]
            content = getattr(router, "content", None)
            record = content.get("legal", key) if content else None
            if record is None:
                return Response.empty(404)
            return Response(headers={
                "Content-Type": "text/html;charset=UTF-8"},
                body=record.payload)
        return Response.text(legal.document(legal.TERMS))

    def telemetry(path, session, body):
        """Events are accepted and dropped.

        Glacier's river endpoints acknowledge in JSON.
        """
        if glacier():
            return Response.json({"status": "ok"})
        return Response.empty(200)

    def experiment_grouping(path, session, body):
        """Glacier's experiment lookup: this server runs none.

        Every key the client asks about is answered as inactive,
        which puts the player in each experiment's default.
        """
        try:
            asked = json.loads(body or b"{}").get("experimentKeys") or []
        except ValueError:
            asked = []
        return Response.json({"experiments": [{
            "experimentKey": key,
            "experimentId": 0,
            "variantId": 0,
            "variantName": "",
            "experimentStatus": "EXPERIMENT_NOT_ACTIVE",
            "testParameters": {},
            "info": {},
        } for key in asked]})

    def insights_events(path, session, body):
        """Glacier's client metrics, accepted and dropped."""
        import uuid
        raw = json.dumps({"success": True, "uuid": str(uuid.uuid4())})
        return Response(headers={"Content-Type": "text/json; charset=utf-8"},
                        body=raw.encode("utf-8"))

    def localization(path, session, body):
        """Glacier's translation bundle for the locale the path names.

        The path is the address getTranslationsV2 handed out; its
        token carries the locale and section. The bundle is kept as
        the CDN sends it, gzip compressed protobuf.
        """
        import base64
        token = path.split("/localization/", 1)[1].split("?")[0]
        try:
            decoded = base64.urlsafe_b64decode(
                token + "=" * (-len(token) % 4)).decode("utf-8")
        except (ValueError, UnicodeDecodeError):
            return Response.empty(404)
        parts = decoded.split("/")
        content = getattr(router, "content", None)
        record = None
        if content is not None and len(parts) >= 3:
            record = (content.get("localization", f"{parts[1]}/{parts[2]}")
                      or content.get("localization", f"en-US/{parts[2]}"))
        if record is None:
            return Response.empty(404)
        return Response(headers={"Content-Type": "application/protobuf",
                                 "Content-Encoding": "gzip",
                                 "Cache-Control": "max-age=3600"},
                        body=record.payload)

    router.add("POST", "/connect/token", oauth_token)
    router.add("POST", "/redirector/getServerInstance", redirector)
    router.add("GET", "/redirector/findCACertificates", find_ca_certificates)
    router.add("GET", "/application_id/", client_config)
    router.add("GET", "/legalapp/", legal_document)
    router.add("GET", "/localization/", localization)
    router.add("POST", "/pinEvents", telemetry)
    router.add("POST", "/genericEvents", telemetry)
    router.add("POST", "/bugsentry/", telemetry)
    router.add("POST", "/experimentation/v1/fetch-experiment-grouping",
               experiment_grouping)
    router.add("POST", "/v1/accounts/", insights_events)
    return router
