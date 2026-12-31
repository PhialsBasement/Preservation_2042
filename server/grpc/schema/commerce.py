"""Licenses, trial state and the storefront."""
from .descriptor import Descriptor, Kind

LicenseWindow = Descriptor("LicenseWindow", [
    (1, "expires_at", Kind.VARINT),
])

License = Descriptor("License", [
    (1, "name", Kind.TEXT),
    (2, "window", Kind.MESSAGE),
])

GetActiveLicensesResponse = Descriptor("GetActiveLicensesResponse", [
    (1, "licenses", Kind.MESSAGE, True),
])

GetTrialInfoResponse = Descriptor("GetTrialInfoResponse", [
    (1, "trial", Kind.MESSAGE),
])

TrialInfo = Descriptor("TrialInfo", [
    (1, "active", Kind.VARINT),
    (2, "seconds_remaining", Kind.VARINT),
])

GetStoreCatalogRequest = Descriptor("GetStoreCatalogRequest", [
    (2, "locale", Kind.TEXT),
    (3, "page_size", Kind.VARINT),
    (4, "cursor", Kind.BYTES),
])

GetStoreCatalogResponse = Descriptor("GetStoreCatalogResponse", [
    (1, "sections", Kind.MESSAGE, True),
])

StoreOffersResponse = Descriptor("StoreOffersResponse", [
    (1, "revision", Kind.TEXT),
    (2, "index", Kind.MESSAGE),
    (3, "offers", Kind.MESSAGE, True),
    (4, "rewards", Kind.MESSAGE, True),
    (5, "stamp", Kind.MESSAGE),
])

OfferList = Descriptor("OfferList", [
    (1, "offers", Kind.MESSAGE, True),
])

# read from the client: request carries the alias and the payment,
# and the reply wraps one outcome, success being the first variant
PurchaseOfferRequest = Descriptor("PurchaseOfferRequest", [
    (1, "offer_alias", Kind.TEXT),
    (2, "payment", Kind.MESSAGE),
    (3, "context", Kind.MESSAGE),
])

PurchaseSuccessful = Descriptor("PurchaseSuccessful", [])

PurchaseResult = Descriptor("PurchaseResult", [
    (1, "successful", Kind.MESSAGE),
    (2, "not_found", Kind.MESSAGE),
    (3, "invalid_payment", Kind.MESSAGE),
    (4, "insufficient_payment", Kind.MESSAGE),
    (5, "hit_constraints", Kind.MESSAGE),
    (6, "ineligible", Kind.MESSAGE),
    (7, "economy_changed", Kind.MESSAGE),
])

PurchaseOfferResponse = Descriptor("PurchaseOfferResponse", [
    (1, "result", Kind.MESSAGE),
])

GrantedItem = Descriptor("GrantedItem", [
    (1, "item_id", Kind.TEXT),
])

OfferContents = Descriptor("OfferContents", [
    (1, "items", Kind.MESSAGE, True),
])

OfferProduct = Descriptor("OfferProduct", [
    (1, "product_id", Kind.TEXT),
    (2, "catalog_id", Kind.TEXT),
])

StoreOffer = Descriptor("StoreOffer", [
    (1, "product", Kind.MESSAGE),
    (2, "name_sid", Kind.TEXT),
    (3, "description_sid", Kind.TEXT),
    (8, "contents", Kind.MESSAGE),
    (9, "price", Kind.MESSAGE),
])

Price = Descriptor("Price", [
    (1, "currency", Kind.TEXT),
    (2, "amount", Kind.VARINT),
])

# the payment names a price table and carries the price itself
Payment = Descriptor("Payment", [
    (1, "price_table", Kind.TEXT),
    (2, "price", Kind.MESSAGE),
])

RankOfferQuery = Descriptor("RankOfferQuery", [
    (1, "keys", Kind.MESSAGE, True),
])
