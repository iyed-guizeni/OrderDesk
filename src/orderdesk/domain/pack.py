from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Literal

from orderdesk.domain.catalogue import Customer, PastOrder, Product


@dataclass(frozen=True)
class SampleEmail:
    """An email the visitor can send to their sandbox, playing the client."""

    key: str
    language: Literal["fr", "en"]  # for the visitor's language filter
    sender_name: str
    sender: str
    subject: str
    body: str


@dataclass(frozen=True)
class BusinessPack:
    """Everything a sandbox company is made of. Plain data, the same for every sandbox."""

    name: str
    profile: str
    mailbox: str
    products: Sequence[Product]
    customers: Mapping[str, Customer]
    past_orders: Mapping[int, Sequence[PastOrder]]
    aliases: Mapping[tuple[int, str], str] = field(default_factory=dict)
    samples: Sequence[SampleEmail] = ()
