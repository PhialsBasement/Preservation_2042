"""The Blaze redirector.

Before the client talks to Blaze it asks the redirector where Blaze
lives. The redirector answers over HTTP with an XML-encoded TDF
ServerInstanceInfo carrying the Blaze address. We point it at our own
Blaze server, so the client connects to us for the session: plain
for Kingston, TLS for Glacier, as each title's live redirector says.

The same component answers as Blaze RPCs too: getServerInstance, its
HTTP twin getServerInstanceHttp, and the two CA certificate queries,
which hand out the certificate this server presents.
"""
import ssl
from pathlib import Path

from .. import title as titles
from .commands import Component
from .session import dispatcher
from ..model.servers import pack_ipv4

REDIRECTOR = Component.REDIRECTOR
REDIR = "Blaze::Redirector::"
CERT_PATH = (Path(__file__).resolve().parent.parent.parent
             / "data" / "server.crt")
# Blaze::Redirector::ServerAddress, member 0 is ipAddress
IP_ADDRESS = 0


def _ip_to_u32(dotted: str) -> int:
    parts = [int(p) for p in dotted.split(".")]
    return (parts[0] << 24) | (parts[1] << 16) | (parts[2] << 8) | parts[3]


class Redirector:
    def __init__(self, blaze_host: str, blaze_port: int,
                 secure: bool = None):
        self.blaze_host = blaze_host
        self.blaze_port = blaze_port
        # Glacier's redirector says secure=1 and serves Blaze
        # over TLS; Kingston's is plain
        self.secure = titles.current().blaze_tls if secure is None \
            else secure

    def xml(self) -> bytes:
        body = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<serverinstanceinfo>\n'
            '    <address member="0">\n'
            '        <valu>\n'
            f'            <hostname>{self.blaze_host}</hostname>\n'
            f'            <ip>{_ip_to_u32(self.blaze_host)}</ip>\n'
            f'            <port>{self.blaze_port}</port>\n'
            '        </valu>\n'
            '    </address>\n'
            f'    <secure>{int(self.secure)}</secure>\n'
            '    <trialservicename></trialservicename>\n'
            '    <defaultdnsaddress>0</defaultdnsaddress>\n'
            '</serverinstanceinfo>\n'
        )
        return body.encode("utf-8")

    def http_response(self) -> bytes:
        body = self.xml()
        head = (
            "HTTP/1.1 200 OK\r\n"
            "Content-Type: application/xml\r\n"
            f"Content-Length: {len(body)}\r\n"
            "Connection: keep-alive\r\n\r\n"
        )
        return head.encode("latin-1") + body


def server_instance_info(session):
    """Where Blaze lives, the same answer the XML redirector gives."""
    world = session.world
    address = session.builder.union(REDIR + "ServerAddress", IP_ADDRESS, {
        "HOST": world.blaze_host,
        "IP": pack_ipv4(world.blaze_host),
        "PORT": world.blaze_port,
    })
    return session.build(REDIR + "ServerInstanceInfo", {
        "ADDR": address,
        "SECU": titles.current().blaze_tls,
        "TSVN": "",
        "XDNS": 0,
    })


def certificates(session):
    """The certificate this server presents, as DER."""
    der = ssl.PEM_cert_to_DER_cert(CERT_PATH.read_text())
    return session.build(REDIR + "CACertificateResponse", {"CERT": [der]})


@dispatcher.on(REDIRECTOR, 0x01)
@dispatcher.on(REDIRECTOR, 0x11)
def get_server_instance(session, request):
    return server_instance_info(session)


@dispatcher.on(REDIRECTOR, 0x09)
@dispatcher.on(REDIRECTOR, 0x0A)
def get_ca_certificates(session, request):
    return certificates(session)
