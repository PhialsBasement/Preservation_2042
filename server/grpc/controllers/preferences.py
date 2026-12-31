"""Localization, stored preferences, cross play and voice consent."""
from ..routing import router
from ..schema import account, common, content, inventory

LOCALIZATION = "/client.localization.ClientLocalization"
STORAGE = "/client.webstorage.ClientStorage"
SEARCH = "/client.search.ClientSearch"
VOIP = "/client.voip_moderation.VoipModeration"
MESSAGING = "/client.unifiedmessaging.ClientUnifiedMessaging"


@router.method(LOCALIZATION + "/getTranslations")
def get_translations(call):
    request = call.read(content.GetTranslationsRequest)
    held = content.TranslationStamp.read(request.stamp).revision
    return call.services.catalog.translations(held)


@router.method(STORAGE + "/setUserBits")
def set_user_bits(call):
    """Opaque client preferences, kept on the career."""
    request = call.read(account.SetUserBitsRequest)
    call.session.career.user_bits = request.bits
    call.session.career.touch()
    return common.Empty.build()


@router.method(SEARCH + "/updateCrossPlayStatus")
def update_cross_play_status(call):
    request = call.read(account.CrossPlayRequest)
    call.session.career.cross_play = bool(request.enabled)
    call.session.career.touch()
    return common.Empty.build()


@router.method(VOIP + "/GetConsent")
def get_consent(call):
    consent = call.session.career.consent
    flags = account.VoipConsentFlags.build(
        recording=int(consent.recording),
        moderation=int(consent.moderation),
        transcription=int(consent.transcription),
    )
    return account.GetConsentResponse.build(consent=flags)


@router.method(MESSAGING + "/fetchActions")
def fetch_actions(call):
    return call.services.catalog.actions()
