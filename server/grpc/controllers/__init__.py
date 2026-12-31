"""Importing this package registers every controller on the router."""
from . import anticheat, authentication, commerce, config, inventory, \
    play, preferences, progression, qos, server_progression, \
    server_quest, social

__all__ = [
    "anticheat",
    "authentication",
    "commerce",
    "config",
    "inventory",
    "play",
    "preferences",
    "progression",
    "qos",
    "server_progression",
    "server_quest",
    "social",
]
