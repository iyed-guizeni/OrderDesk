"""The demo personas of every sandbox. Léa's limit is low on purpose: the samples (about 650 to 1,350 €)
show both cases within a minute."""

from orderdesk.domain.persona import Persona

DEMO_PERSONAS = {
    "lea": Persona(key="lea", name="Léa", role="sales_assistant", approval_limit=1_000.0),
    "marc": Persona(key="marc", name="Marc", role="sales_manager", approval_limit=None),
}
