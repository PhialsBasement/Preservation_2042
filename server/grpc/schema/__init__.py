"""Reconstructed message schemas for EA's gRPC services.

Grouped by the service family that uses them. Import the module
rather than the individual names so a controller reads as
`account.ViaAuthCodeResponse.build(...)`.
"""
from . import account, commerce, common, content, inventory, progression, \
    qos, social
from .descriptor import Descriptor, Kind, Row, Spec

__all__ = [
    "Descriptor", "Kind", "Row", "Spec",
    "account", "commerce", "common", "content", "inventory",
    "progression", "qos", "social",
]
