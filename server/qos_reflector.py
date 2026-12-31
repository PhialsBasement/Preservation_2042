"""The UDP ping sites Glacier's client measures latency against.

The QoS coordinator hands out each site's address, port and a
sixteen byte token. The client then sends that site 77 byte
"qos2" probes, each signed with HMAC-SHA256 over its first 45 bytes
keyed by the token, and times the signed answers:

    0   "qos2", version 2
    6   probe session id, six bytes
    12  the site's clock, in ms, filled by the site
    16  sizes
    22  probe number
    23  how many probes of this session the site has seen
    24  flags
    26  address family, 2 for IPv4
    27  the client's port, as the site sees it
    29  the client's address, as the site sees it
    45  signature

Every site this server names is this reflector, so the latencies a
client measures are to this server.
"""
import hashlib
import hmac
import socket
import struct
import threading
import time

MAGIC = b"qos2"
PROBE_SIZE = 77
SIGNED = 45
SESSION = slice(6, 12)
IPV4 = 2


class QosReflector:
    """Answers signed probes for every ping site in the world."""

    def __init__(self, world, host: str = "0.0.0.0", port: int = 0):
        self.world = world
        self.host = host
        self.port = port
        self.seen = {}
        self.sock = None

    def tokens(self) -> list:
        return [site.token for site in self.world.ping_sites if site.token]

    def answer(self, probe: bytes, address) -> bytes:
        """The signed reply to one probe, or b"" for anything else."""
        if len(probe) != PROBE_SIZE or probe[:4] != MAGIC:
            return b""
        token = next((key for key in self.tokens()
                      if hmac.compare_digest(
                          hmac.new(key, probe[:SIGNED],
                                   hashlib.sha256).digest(),
                          probe[SIGNED:])), None)
        if token is None:
            return b""
        session = bytes(probe[SESSION])
        count = self.seen.get(session, 0)
        self.seen[session] = count + 1
        reply = bytearray(probe[:SIGNED])
        struct.pack_into(">I", reply, 12, int(time.time() * 1000) & 0xFFFFFFFF)
        reply[23] = count & 0xFF
        host, port = address[0], address[1]
        reply[26] = IPV4
        struct.pack_into(">H", reply, 27, port & 0xFFFF)
        reply[29:33] = socket.inet_aton(host)
        signature = hmac.new(token, bytes(reply), hashlib.sha256).digest()
        return bytes(reply) + signature

    def start(self):
        """Listen on the port every ping site names."""
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind((self.host, self.port))
        thread = threading.Thread(target=self._serve, daemon=True)
        thread.start()
        return thread

    def _serve(self):
        while True:
            probe, address = self.sock.recvfrom(2048)
            reply = self.answer(probe, address)
            if reply:
                self.sock.sendto(reply, address)
