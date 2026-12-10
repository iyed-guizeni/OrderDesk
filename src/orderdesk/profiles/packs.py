from orderdesk.catalogue.memory import MemoryCatalogue
from orderdesk.domain.pack import BusinessPack, SampleEmail
from orderdesk.profiles.demo_catalogue import DEMO_ALIASES, DEMO_CUSTOMERS, DEMO_PAST_ORDERS, DEMO_PRODUCTS
from orderdesk.profiles.ondyna import ONDYNA_PROFILE
from orderdesk.profiles.rivalia import (
    RIVALIA_CUSTOMERS,
    RIVALIA_MAILBOX,
    RIVALIA_PAST_ORDERS,
    RIVALIA_PRODUCTS,
    RIVALIA_PROFILE,
    RIVALIA_SAMPLES,
)

ONDYNA_SAMPLE = SampleEmail(
    key="fr-order",
    language="fr",
    sender_name="Julien Morel",
    sender="achats@sanitaire-rhone.example",
    subject="Commande showroom Lyon",
    body=(
        "Bonjour,\n\n"
        "Merci de nous expédier :\n"
        "- 2 mitigeurs lavabo Profilo chrome\n"
        "- 1 colonne de douche thermostatique noir mat\n\n"
        "Cordialement,\n"
        "Julien Morel\n"
        "Sanitaire Rhône\n"
    ),
)

RIVALIA_PACK = BusinessPack(
    name="rivalia",
    profile=RIVALIA_PROFILE,
    mailbox=RIVALIA_MAILBOX,
    products=RIVALIA_PRODUCTS,
    customers=RIVALIA_CUSTOMERS,
    past_orders=RIVALIA_PAST_ORDERS,
    samples=RIVALIA_SAMPLES,
)
ONDYNA_PACK = BusinessPack(
    name="ondyna",
    profile=ONDYNA_PROFILE,
    mailbox="commandes@ondyna.example",
    products=DEMO_PRODUCTS,
    customers=DEMO_CUSTOMERS,
    past_orders=DEMO_PAST_ORDERS,
    aliases=DEMO_ALIASES,
    samples=[ONDYNA_SAMPLE],
)
PACKS = {"rivalia": RIVALIA_PACK, "ondyna": ONDYNA_PACK}
DEFAULT_PACK = "rivalia"


def get_pack(name: str) -> BusinessPack:
    try:
        return PACKS[name]
    except KeyError as exc:
        raise ValueError(f"unknown business pack: {name}") from exc


def make_pack_catalogue(pack: BusinessPack) -> MemoryCatalogue:
    return MemoryCatalogue(pack.products, pack.customers, pack.aliases, pack.past_orders)
