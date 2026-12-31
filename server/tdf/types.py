"""TDF wire type codes.

Every code here was confirmed against captured Battlefield 2042
traffic. GENERIC was proved by two independent frames whose schema
declared the member as map<string,generic>.

TimeValue members were observed encoded as INTEGER, so no separate
code is defined for them.
"""
from enum import IntEnum


class TdfType(IntEnum):
    """The type byte that follows a tag on the wire."""

    INTEGER = 0x00
    STRING = 0x01
    BLOB = 0x02
    STRUCT = 0x03
    LIST = 0x04
    MAP = 0x05
    UNION = 0x06
    INT_LIST = 0x07
    OBJECT_TYPE = 0x08
    OBJECT_ID = 0x09
    FLOAT = 0x0A
    GENERIC = 0x0C


STRUCT_TERMINATOR = 0x00

UNION_ABSENT = 0x7F

METADATA_SENTINEL = "CNTX"
