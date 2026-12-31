"""HTTP/1.1 endpoints: OAuth, redirector, client config, telemetry."""
from .endpoints import Router, ServiceConfig, build_router, endpoint_ports

__all__ = ["Router", "ServiceConfig", "build_router", "endpoint_ports"]
