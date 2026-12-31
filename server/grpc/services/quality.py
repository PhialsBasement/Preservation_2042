"""The QoS coordinator.

Two steps, distinguished by whether the client has measurements to
report. Step one mints a session and hands out the ping site list;
step two takes the round trips the client saw and returns the sites
in latency order, which is what the matchmaker later uses to pick a
region.

Ordering the client's own measurements is the whole job, so this is
computed rather than recalled: a client on a different continent
gets a different order from the same server.
"""
import random
import time

from ..schema import qos as shape

PHASE_RESULT = 2
PROTOCOL_VERSION = 3
# Glacier's coordinator: version 4, and its own probing
GLACIER_PROTOCOL_VERSION = 4
UNREACHABLE = 0xFFFF_FFFF
GLACIER_PROBE = {
    "metric": "rtt", "scope": "ALL", "probe_count": 8,
    "timeout_ms": 10000, "interval_ms": 200, "packet_size": 3500,
    "attempts": 2, "rounds": 4, "total_timeout_ms": 2000,
}
SESSION_LIMIT = 1 << 30


class QosService:
    def __init__(self, world=None, content=None):
        self.world = world
        self.content = content
        self.sessions = {}

    def client_call(self, request, observed_address: str = "127.0.0.1"):
        """Answer whichever step the client is asking for."""
        if request.results:
            return self._ranked(request, observed_address)
        return self._sites(request, observed_address)

    def _sites(self, request, address: str):
        """Step one: a session, where to measure, and how."""
        session_id = request.session_id or self._mint(request)
        from ...title import GLACIER, current
        if current() is GLACIER:
            return shape.ClientCallResponse.build(
                session_id=session_id,
                observed_address=f"v4[{address}]",
                sites=self._site_records(),
                settings=shape.ProbeSettings.build(**GLACIER_PROBE),
                version=GLACIER_PROTOCOL_VERSION,
            )
        probe = self.world.probe if self.world else None
        settings = shape.ProbeSettings.build(
            metric=probe.metric if probe else "rtt",
            scope=probe.scope if probe else "ALL",
            probe_count=probe.probe_count if probe else 10,
            timeout_ms=probe.timeout_ms if probe else 10000,
            interval_ms=probe.interval_ms if probe else 25,
            packet_size=probe.packet_size if probe else 1500,
            attempts=probe.attempts if probe else 2,
            total_timeout_ms=probe.total_timeout_ms if probe else 3000,
        )
        return shape.ClientCallResponse.build(
            session_id=session_id,
            observed_address=f"v4[{address}]",
            sites=self._site_records(),
            settings=settings,
            version=PROTOCOL_VERSION,
        )

    def _ranked(self, request, address: str):
        """Step two: the client's measurements, best first."""
        from ...title import GLACIER, current
        glacier = current() is GLACIER
        measured = []
        now = int(time.time())
        for result in request.results:
            report = shape.ProbeResult.read(result)
            samples = self._samples(report)
            # Glacier reports a site nobody reached as unreachable,
            # which sorts it last, rather than as zero
            missing = UNREACHABLE if glacier else 0
            measured.append((min(samples) if samples else missing,
                             sum(samples), report.site,
                             report.measured_at or now))
        # quickest first, then whichever was steadier overall
        measured.sort(key=lambda entry: (entry[0], entry[1]))
        latencies = [
            shape.SiteLatency.build(site=site, latency_ms=latency,
                                    measured_at=measured_at)
            for latency, _total, site, measured_at in measured
        ]
        return shape.ClientCallResponse.build(
            session_id=request.session_id,
            observed_address=f"v4[{address}]",
            phase=PHASE_RESULT,
            observed_endpoint=self._endpoint(request, address),
            latencies=latencies,
            version=GLACIER_PROTOCOL_VERSION if glacier else PROTOCOL_VERSION,
        )

    def _mint(self, request) -> int:
        """A session id the client echoes back on the second step."""
        session_id = random.randrange(1, SESSION_LIMIT)
        self.sessions[session_id] = request.profile
        return session_id

    def _samples(self, report) -> list:
        """Every round trip the client reported for one site."""
        samples = []
        for raw in report.samples:
            sample = shape.ProbeSample.read(raw)
            if sample.latency_ms:
                samples.append(sample.latency_ms)
        return samples

    def _endpoint(self, request, address: str) -> str:
        for result in request.results:
            report = shape.ProbeResult.read(result)
            if report.from_address:
                return report.from_address
        return f"v4[{address}]"

    def _site_records(self) -> list:
        """The probe table, from content when one was preserved."""
        if self.content and self.content.count("ping_sites"):
            return self.content.payloads("ping_sites")
        return [self._site(entry) for entry in self._ping_sites()]

    def _ping_sites(self) -> list:
        return self.world.ping_sites if self.world else []

    def _site(self, entry):
        return shape.PingSite.build(name=entry.name, address=entry.address,
                                    port=entry.port, token=entry.token,
                                    packet_size=entry.packet_size)
