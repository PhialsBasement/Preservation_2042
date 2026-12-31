"""Application services: the layer between wire and model.

Controllers stay thin because everything that decides an answer
lives here, and nothing here knows about HTTP/2 or gRPC framing.
"""
from dataclasses import dataclass

from .careers import CareerService
from .catalog import CatalogService
from .commerce import CommerceService
from .identity import IdentityService
from .inventory import InventoryService
from .progression import ProgressionService
from .quality import QosService
from .quests import QuestService
from .social import SocialService


@dataclass
class Services:
    """Every service, sharing one world and one content store."""

    world: object = None
    content: object = None

    def __post_init__(self):
        self.careers = CareerService(self.world, self.content)
        self.identity = IdentityService(self.world, self.content)
        self.inventory = InventoryService(self.world, self.content)
        self.progression = ProgressionService(self.world, self.content)
        self.commerce = CommerceService(self.world, self.content)
        # a purchase queues an inventory event, so commerce
        # needs the service that hands those to the client
        self.commerce.inventory = self.inventory
        self.social = SocialService(self.world, self.content)
        self.catalog = CatalogService(self.world, self.content)
        self.quests = QuestService(self.world, self.content)
        self.catalog.quest_service = self.quests
        self.quests.inventory = self.inventory
        self.qos = QosService(self.world, self.content)


__all__ = [
    "CareerService",
    "CatalogService",
    "CommerceService",
    "IdentityService",
    "InventoryService",
    "ProgressionService",
    "QosService",
    "Services",
    "SocialService",
]
