"""Rivalia Distribution: a FICTIONAL distributor of FONTARA taps and showers. All data is synthetic."""

import datetime

from orderdesk.domain.catalogue import Customer, PastOrder, PastOrderLine, Product
from orderdesk.domain.pack import SampleEmail

RIVALIA_MAILBOX = "commandes@rivalia.example"

RIVALIA_PROFILE = """Company: Rivalia Distribution, French distributor of FONTARA taps and shower systems.
Products: basin and bath-shower mixers (Arvea series), thermostatic shower columns and hand showers (Velona series),
concealed shower sets, spare parts such as ceramic cartridges, diverters and stainless steel hoses.
Products exist in several finishes (chrome, matt black, brushed stainless steel, brushed gold, bronze).
References look like FA21010, FV31010 or PR-C35.
Clients: professionals: plumbing companies, bathroom showrooms and installers, in France and abroad.
Not clients: private individuals (consumers) asking where to buy -> other.
After-sales for this company: leaks, faulty cartridges, finish defects, installation problems, warranty claims.

Examples:
- "Ci-joint notre bon de commande 7712 : 2 mitigeurs Arvea noir mat." -> new_order
- "Please send 10 cartridges for the concealed shower sets, PO 8812." -> new_order
- Subject "Re: Votre commande 7712": "Finalement, prenez la finition or brossé au lieu du chrome." -> amendment
- "Quel est votre délai pour 6 colonnes de douche Velona en bronze ?" -> quote_request
- "Le mitigeur posé chez notre client fuit au niveau de la cartouche, il est sous garantie." -> after_sales
- "Cartouche défectueuse sur le FV31010, merci d'en envoyer une nouvelle." -> after_sales, also_contains [new_order]
- "Bonjour, je suis un particulier, où puis-je acheter vos robinets à Lyon ?" -> other"""

RIVALIA_PRODUCTS = [
    Product(
        code="FA21010",
        name="Mitigeur lavabo Arvea",
        family="Mitigeur lavabo Arvea",
        finish="chrome",
        uom="piece",
        list_price=159.0,
    ),
    Product(
        code="FA21011",
        name="Mitigeur lavabo Arvea",
        family="Mitigeur lavabo Arvea",
        finish="noir mat",
        uom="piece",
        list_price=159.0,
    ),
    Product(
        code="FA21012",
        name="Mitigeur lavabo Arvea",
        family="Mitigeur lavabo Arvea",
        finish="inox brossé",
        uom="piece",
        list_price=159.0,
    ),
    Product(
        code="FA21013",
        name="Mitigeur lavabo Arvea",
        family="Mitigeur lavabo Arvea",
        finish="or brossé",
        uom="piece",
        list_price=159.0,
    ),
    Product(
        code="FA21020",
        name="Mitigeur bain-douche Arvea",
        family="Mitigeur bain-douche Arvea",
        finish="chrome",
        uom="piece",
        list_price=239.0,
    ),
    Product(
        code="FA21021",
        name="Mitigeur bain-douche Arvea",
        family="Mitigeur bain-douche Arvea",
        finish="noir mat",
        uom="piece",
        list_price=239.0,
    ),
    Product(
        code="FV31010",
        name="Colonne de douche thermostatique Velona",
        family="Colonne de douche thermostatique Velona",
        finish="chrome",
        uom="piece",
        list_price=429.0,
    ),
    Product(
        code="FV31011",
        name="Colonne de douche thermostatique Velona",
        family="Colonne de douche thermostatique Velona",
        finish="noir mat",
        uom="piece",
        list_price=429.0,
    ),
    Product(
        code="FV31012",
        name="Colonne de douche thermostatique Velona",
        family="Colonne de douche thermostatique Velona",
        finish="bronze",
        uom="piece",
        list_price=429.0,
    ),
    Product(
        code="FV31020",
        name="Douchette Velona",
        family="Douchette Velona",
        finish="chrome",
        uom="piece",
        list_price=35.0,
    ),
    Product(
        code="FV31021",
        name="Douchette Velona",
        family="Douchette Velona",
        finish="noir mat",
        uom="piece",
        list_price=35.0,
    ),
    Product(
        code="FE41010",
        name="Ensemble de douche encastré Arvea",
        family="Ensemble de douche encastré Arvea",
        finish="chrome",
        uom="piece",
        list_price=489.0,
    ),
    Product(
        code="PR-C35",
        name="Cartouche céramique 35 mm",
        family="Cartouche céramique 35 mm",
        finish=None,
        uom="piece",
        list_price=11.0,
    ),
    Product(
        code="PR-C40",
        name="Cartouche céramique 40 mm",
        family="Cartouche céramique 40 mm",
        finish=None,
        uom="piece",
        list_price=14.0,
    ),
    Product(
        code="PR-INV3",
        name="Inverseur 3 voies",
        family="Inverseur 3 voies",
        finish="chrome",
        uom="piece",
        list_price=55.0,
    ),
    Product(code="PR-FLX", name="Flexible inox", family="Flexible inox", finish=None, uom="meter", list_price=7.5),
]

RIVALIA_CUSTOMERS = {
    "achats@plomberie-durand.example": Customer(id=1, name="Plomberie Durand"),
    "orders@bathhouse-supply.example": Customer(id=2, name="Bathhouse Supply"),
    "contact@showroom-lumiere.example": Customer(id=3, name="Showroom Lumière"),
}

_BY_CODE = {product.code: product for product in RIVALIA_PRODUCTS}


def _order(order_id: str, day: datetime.date, *lines: tuple[str, float], client_ref: str | None = None) -> PastOrder:
    return PastOrder(
        order_id=order_id,
        date=day,
        client_ref=client_ref,
        lines=[
            PastOrderLine(code=code, name=_BY_CODE[code].name, finish=_BY_CODE[code].finish, quantity=quantity)
            for code, quantity in lines
        ],
    )


RIVALIA_PAST_ORDERS = {
    1: [
        _order("SO-1042", datetime.date(2026, 10, 15), ("FV31010", 4), ("PR-C35", 10), client_ref="DUR-0917"),
        _order("SO-0988", datetime.date(2026, 9, 2), ("FA21010", 6)),
    ],
    2: [_order("SO-1051", datetime.date(2026, 10, 28), ("FA21011", 3), ("FV31021", 3), client_ref="PO-5520")],
    3: [_order("SO-1003", datetime.date(2026, 9, 20), ("FE41010", 1), ("FA21021", 2))],
}

RIVALIA_SAMPLES = [
    SampleEmail(
        key="fr-order",
        language="fr",
        sender_name="Julien Martin",
        sender="achats@plomberie-durand.example",
        subject="Commande chantier Villeurbanne",
        body=(
            "Bonjour,\n\n"
            "Merci de nous préparer :\n"
            "- 3 mitigeurs lavabo Arvea noir mat\n"
            "- 2 colonnes de douche thermostatiques Velona chrome\n\n"
            "Notre référence : DUR-1203.\n\n"
            "Cordialement,\n"
            "Julien Martin\n"
            "Plomberie Durand\n"
        ),
    ),
    SampleEmail(
        key="fr-same-as-last-time",
        language="fr",
        sender_name="Julien Martin",
        sender="achats@plomberie-durand.example",
        subject="Réassort colonnes de douche",
        body=(
            "Bonjour,\n\n"
            "Pouvez-vous nous renvoyer les mêmes colonnes de douche que la dernière fois, "
            "4 pièces, avec 10 cartouches céramique 35 mm ?\n\n"
            "Merci,\n"
            "Julien Martin\n"
            "Plomberie Durand\n"
        ),
    ),
    SampleEmail(
        key="en-order",
        language="en",
        sender_name="Emma Clarke",
        sender="orders@bathhouse-supply.example",
        subject="New order - PO 5581",
        body=(
            "Hi,\n\n"
            "Please send us:\n"
            "- 4 Arvea basin mixers, brushed stainless steel\n"
            "- 6 Velona hand showers, matt black\n\n"
            "PO 5581.\n\n"
            "Thanks,\n"
            "Emma Clarke\n"
            "Bathhouse Supply\n"
        ),
    ),
    SampleEmail(
        key="en-codes",
        language="en",
        sender_name="Emma Clarke",
        sender="orders@bathhouse-supply.example",
        subject="Order - PO 5590",
        body=(
            "Hello,\n\n"
            "Please send us FA21020 x2 and PR-C40 x12.\n\n"
            "PO 5590.\n\n"
            "Thanks,\n"
            "Emma Clarke\n"
            "Bathhouse Supply\n"
        ),
    ),
    # Changes to an order: send "fr-order" or "en-order" first and approve it, so a draft quotation exists.
    SampleEmail(
        key="fr-amendment",
        language="fr",
        sender_name="Julien Martin",
        sender="achats@plomberie-durand.example",
        subject="Modification de notre commande",
        body=(
            "Bonjour,\n\n"
            "Sur notre dernière commande, pouvez-vous passer les colonnes de douche Velona en noir mat "
            "au lieu du chrome, et mettre 4 mitigeurs au lieu de 3 ?\n\n"
            "Merci,\n"
            "Julien Martin\n"
            "Plomberie Durand\n"
        ),
    ),
    SampleEmail(
        key="en-cancellation",
        language="en",
        sender_name="Emma Clarke",
        sender="orders@bathhouse-supply.example",
        subject="Cancellation - PO 5581",
        body=(
            "Hi,\n\n"
            "The project has been postponed: please cancel our order PO 5581.\n\n"
            "Sorry for the trouble,\n"
            "Emma Clarke\n"
            "Bathhouse Supply\n"
        ),
    ),
]
