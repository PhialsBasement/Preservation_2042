"""Quality of service coordination.

The coordinator runs in two steps. First the client asks where to
measure and gets a list of ping sites. Then it reports the round trip
it saw to each one and gets those sites back in latency order, which
is what the matchmaker later uses to pick a region.

Both steps are answered from the ping site table in the model, so
adding a region is a data change rather than a protocol change.
"""
from .descriptor import Descriptor, Kind

PingSite = Descriptor("PingSite", [
    (1, "name", Kind.TEXT),
    (2, "address", Kind.TEXT),
    (3, "port", Kind.VARINT),
    (4, "token", Kind.BYTES),
    (5, "packet_size", Kind.VARINT),
])

ProbeSettings = Descriptor("ProbeSettings", [
    (1, "metric", Kind.TEXT),
    (2, "scope", Kind.TEXT),
    (3, "probe_count", Kind.VARINT),
    (7, "timeout_ms", Kind.VARINT),
    (8, "interval_ms", Kind.VARINT),
    (9, "packet_size", Kind.VARINT),
    (10, "attempts", Kind.VARINT),
    # Glacier only; the name is ours
    (11, "rounds", Kind.VARINT),
    (12, "total_timeout_ms", Kind.VARINT),
])

ClientInfo = Descriptor("ClientInfo", [
    (1, "address", Kind.TEXT),
    (2, "platform", Kind.TEXT),
    (4, "connection", Kind.VARINT),
    (9, "client_id", Kind.VARINT),
])

ProbeSample = Descriptor("ProbeSample", [
    (1, "sent_at", Kind.VARINT),
    (2, "received_at", Kind.VARINT),
    (4, "latency_ms", Kind.VARINT),
])

ProbeResult = Descriptor("ProbeResult", [
    (1, "samples", Kind.MESSAGE, True),
    (2, "from_address", Kind.TEXT),
    (3, "site", Kind.TEXT),
    (4, "metric", Kind.TEXT),
    (5, "measured_at", Kind.VARINT),
])

SiteLatency = Descriptor("SiteLatency", [
    (1, "site", Kind.TEXT),
    (2, "latency_ms", Kind.VARINT),
    (5, "measured_at", Kind.VARINT),
])

ClientCallRequest = Descriptor("ClientCallRequest", [
    (1, "results", Kind.MESSAGE, True),
    (2, "profile", Kind.TEXT),
    (3, "session_id", Kind.VARINT),
    (4, "flags", Kind.VARINT),
    (5, "client", Kind.MESSAGE),
    (6, "capabilities", Kind.VARINT),
])

ClientCallResponse = Descriptor("ClientCallResponse", [
    (2, "session_id", Kind.VARINT),
    (3, "observed_address", Kind.TEXT),
    (4, "phase", Kind.VARINT),
    (6, "observed_endpoint", Kind.TEXT),
    (7, "sites", Kind.MESSAGE, True),
    (9, "settings", Kind.MESSAGE),
    (10, "latencies", Kind.MESSAGE, True),
    (11, "version", Kind.VARINT),
])
