"""Authentication and client configuration shapes."""
from .common import PlatformInfo  # noqa: F401  (re-exported for callers)
from .descriptor import Descriptor, Kind

ViaAuthCodeRequest = Descriptor("ViaAuthCodeRequest", [
    (1, "auth_code", Kind.TEXT),
    (2, "redirect_uri", Kind.TEXT),
    (5, "flow", Kind.VARINT),
    (6, "locale", Kind.TEXT),
    (7, "client_version", Kind.TEXT),
    (10, "platform", Kind.MESSAGE),
    (11, "platform_account_id", Kind.TEXT),
])

ViaAuthCodeResponse = Descriptor("ViaAuthCodeResponse", [
    (1, "session_id", Kind.TEXT),
    (3, "player", Kind.MESSAGE),
    (5, "external", Kind.MESSAGE),
])

# Glacier: the EA access token in, the gateway's token out
ViaJwtRequest = Descriptor("ViaJwtRequest", [
    (1, "token", Kind.TEXT),
    (2, "flow", Kind.VARINT),
    (3, "locale", Kind.TEXT),
    (4, "client_version", Kind.TEXT),
    (6, "platform", Kind.MESSAGE),
    (7, "product_version", Kind.MESSAGE),
    (8, "alias", Kind.TEXT),
])

ProductVersion = Descriptor("ProductVersion", [
    (1, "version", Kind.TEXT),
])

# the build the client runs, and the one it is told to run
VersionOverride = Descriptor("VersionOverride", [
    (1, "original", Kind.TEXT),
    (2, "override", Kind.TEXT),
    (3, "resolution", Kind.VARINT),
])

ViaJwtResponse = Descriptor("ViaJwtResponse", [
    (1, "gateway_token", Kind.TEXT),
    (2, "player", Kind.MESSAGE),
    (4, "version", Kind.MESSAGE),
    (5, "persona_token", Kind.TEXT),
    (6, "client_version", Kind.TEXT),
])

GetConfigRequest = Descriptor("GetConfigRequest", [
    (1, "name", Kind.TEXT),
    (2, "platform_account_id", Kind.TEXT),
])

GetConfigRevisionRequest = Descriptor("GetConfigRevisionRequest", [
    (2, "revision", Kind.TEXT),
])

ConfigEntry = Descriptor("ConfigEntry", [
    (1, "name", Kind.TEXT),
    (2, "revision", Kind.TEXT),
    (3, "settings", Kind.MESSAGE),
    (4, "digest", Kind.BYTES),
    (5, "presets", Kind.MESSAGE),
    (6, "limits", Kind.MESSAGE),
    (7, "tags", Kind.MESSAGE, True),
])

GetConfigResponse = Descriptor("GetConfigResponse", [
    (1, "config", Kind.MESSAGE),
])

CrossPlayRequest = Descriptor("CrossPlayRequest", [
    (1, "enabled", Kind.VARINT),
])

SetUserBitsRequest = Descriptor("SetUserBitsRequest", [
    (1, "bits", Kind.BYTES),
])

VoipConsentFlags = Descriptor("VoipConsentFlags", [
    (1, "recording", Kind.VARINT),
    (2, "moderation", Kind.VARINT),
    (3, "transcription", Kind.VARINT),
])

GetConsentResponse = Descriptor("GetConsentResponse", [
    (1, "consent", Kind.MESSAGE),
])
