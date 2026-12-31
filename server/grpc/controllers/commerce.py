"""client.store, client.licenses and first party commerce."""
from ..routing import router
from ..schema import commerce

STORE = "/client.store.ClientStore"
TRIAL = "/client.store.ClientTrial"
LICENSES = "/client.licenses.ClientLicenses"
FIRST_PARTY = "/client.first_party.ClientFirstPartyCommerce"


@router.method(LICENSES + "/getActiveLicenses")
def get_active_licenses(call):
    return call.services.commerce.licenses(call.session)


@router.method(TRIAL + "/getTrialInfo")
def get_trial_info(call):
    return call.services.commerce.trial_info(call.session)


@router.method(STORE + "/getOffers")
def get_offers(call):
    return call.services.commerce.offers()


@router.method(STORE + "/purchaseOffer")
def purchase_offer(call):
    request = call.read(commerce.PurchaseOfferRequest)
    return call.services.commerce.purchase(call.session, request)


@router.method(FIRST_PARTY + "/getStoreCatalog")
def get_store_catalog(call):
    request = call.read(commerce.GetStoreCatalogRequest)
    return call.services.commerce.store_catalog(request.locale)
