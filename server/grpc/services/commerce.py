"""Entitlements, trial state and the storefront."""
import hashlib

from ..schema import commerce as shape


class CommerceService:
    def __init__(self, world=None, content=None, inventory=None):
        self.world = world
        self.content = content
        self.inventory = inventory

    def licenses(self, session):
        """What the career is entitled to, expiry included."""
        entries = []
        for licence in session.career.licenses:
            window = None
            if licence.expires_at:
                window = shape.LicenseWindow.build(
                    expires_at=licence.expires_at)
            entries.append(shape.License.build(name=licence.name,
                                               window=window))
        return shape.GetActiveLicensesResponse.build(licenses=entries)

    def trial_info(self, session):
        """A full licence means there is no trial to report."""
        return shape.GetTrialInfoResponse.build(
            trial=shape.TrialInfo.build())

    def offers(self):
        """The storefront: sections, offers, and their rewards."""
        index = self._single("store_index")
        stamp = self._single("store_stamp")
        return shape.StoreOffersResponse.build(
            revision=self._revision(),
            index=index,
            offers=self._payloads("store_offers"),
            rewards=self._payloads("store_rewards"),
            stamp=stamp,
        )

    def purchase(self, session, request):
        """Buy an offer, charging the wallet.

        The reply wraps one outcome. Refusing to answer at all is
        what the menu reported as an undefined error, so a real
        result goes back either way.
        """
        career = session.career
        payment = shape.Payment.read(request.payment)
        quoted = shape.Price.read(payment.price)
        # the client states a price, but the storefront we serve is
        # the authority on what an offer costs
        listed = self._listed_price(request.offer_alias)
        currency = (listed or quoted).currency or "PREMIUM"
        price = (listed or quoted).amount
        print(f"  purchase {request.offer_alias} for {price} {currency}"
              f" (balance {career.balance(currency)})")
        if price and career.balance(currency) < price:
            return shape.PurchaseOfferResponse.build(
                result=shape.PurchaseResult.build(
                    insufficient_payment=shape.PurchaseSuccessful.build()))
        if price:
            career.credit(currency, -price)
        granted = self._granted_items(request.offer_alias)
        for item_id in granted:
            if item_id not in career.owned_items:
                career.owned_items.append(item_id)
        self.inventory.record_purchase(career, currency, -price, granted)
        career.touch()
        print(f"  purchased: granted {len(granted)} items, "
              f"{currency} now {career.balance(currency)}")
        return shape.PurchaseOfferResponse.build(
            result=shape.PurchaseResult.build(
                successful=shape.PurchaseSuccessful.build()))

    def _granted_items(self, alias: str) -> list:
        """The items an offer hands over when bought."""
        offer = self._offer(alias)
        if offer is None:
            return []
        contents = shape.OfferContents.read(offer.contents)
        return [shape.GrantedItem.read(raw).item_id
                for raw in contents.items
                if shape.GrantedItem.read(raw).item_id]

    def _offer(self, alias: str):
        if not (alias and self.content):
            return None
        for record in self.content.list("store_offers"):
            offer = shape.StoreOffer.read(record.payload)
            if shape.OfferProduct.read(offer.product).product_id == alias:
                return offer
        return None

    def _listed_price(self, alias: str):
        """What our storefront charges for this offer."""
        if not (alias and self.content):
            return None
        offer = self._offer(alias)
        if offer is None:
            return None
        found = shape.Price.read(shape.Payment.read(offer.price).price)
        return found if found.currency else None

    def _payloads(self, collection: str) -> list:
        return self.content.payloads(collection) if self.content else []

    def _single(self, collection: str):
        records = self._payloads(collection)
        return records[0] if records else None

    def store_catalog(self, locale: str = ""):
        return shape.GetStoreCatalogResponse.build(
            sections=self._payloads("store_catalog"))

    def _revision(self) -> str:
        """Which catalogue the storefront was built against."""
        from .inventory import catalogue_revision
        stamped = catalogue_revision(self.content)
        if stamped:
            return stamped
        digest = hashlib.sha1()
        for record in (self.content.list("store_offers")
                       if self.content else []):
            digest.update(record.identifier.encode("utf-8"))
        return digest.hexdigest()
