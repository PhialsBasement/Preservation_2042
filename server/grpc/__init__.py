"""gRPC surface: framing, routing, controllers and services.

    framing      length prefixed messages on an HTTP/2 stream
    routing      method to controller, plus the call context
    schema       reconstructed message shapes, used both ways
    controllers  thin adapters, one module per service family
    services     the layer that decides answers from the model
    gateway      what the transport calls
"""
from .framing import decode_messages, encode_message, response_headers, \
    response_trailers
from .gateway import Gateway, Reply
from .routing import Call, RpcError, router

__all__ = [
    "Call",
    "Gateway",
    "Reply",
    "RpcError",
    "decode_messages",
    "encode_message",
    "response_headers",
    "response_trailers",
    "router",
]
