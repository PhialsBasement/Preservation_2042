"""The content repository the services query.

Records live in collections keyed by id, which is what lets a service
answer "give me these five mixes" for ids the capture never asked
about. A missing collection yields nothing rather than raising, so a
server can run with a trimmed archive or none at all.
"""
from dataclasses import dataclass, field
from pathlib import Path

from ..protobuf.codec import Message
from .archive import read_archive


@dataclass
class Record:
    """One preserved content record."""

    collection: str
    identifier: str
    payload: bytes

    def message(self) -> Message:
        return Message.parse(self.payload)


@dataclass
class ContentStore:
    """Collections of records, addressable and editable."""

    collections: dict = field(default_factory=dict)

    def load(self, path) -> int:
        """Read an archive, merging it into the store."""
        source = Path(path)
        if not source.exists():
            return 0
        loaded = 0
        for collection, identifier, payload in read_archive(source):
            self.put(collection, identifier, payload)
            loaded += 1
        return loaded

    def put(self, collection: str, identifier: str, payload: bytes) -> Record:
        record = Record(collection, str(identifier), bytes(payload))
        self.collections.setdefault(collection, {})[record.identifier] = record
        return record

    def remove(self, collection: str, identifier: str) -> bool:
        bucket = self.collections.get(collection)
        if not bucket:
            return False
        return bucket.pop(str(identifier), None) is not None

    def get(self, collection: str, identifier: str):
        bucket = self.collections.get(collection) or {}
        return bucket.get(str(identifier))

    def list(self, collection: str) -> list:
        bucket = self.collections.get(collection) or {}
        return list(bucket.values())

    def select(self, collection: str, identifiers) -> list:
        """Records for the ids asked for, skipping ones we lack."""
        found = []
        for identifier in identifiers:
            record = self.get(collection, identifier)
            if record is not None:
                found.append(record)
        return found

    def payloads(self, collection: str) -> list:
        return [record.payload for record in self.list(collection)]

    def count(self, collection: str) -> int:
        return len(self.collections.get(collection) or {})

    def summary(self) -> dict:
        return {name: len(bucket)
                for name, bucket in sorted(self.collections.items())}
