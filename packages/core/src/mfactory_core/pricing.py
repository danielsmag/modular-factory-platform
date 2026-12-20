"""What a run's tokens cost, as an estimate from a price per million tokens.

``PriceBook`` holds the prices of the models the platform ships agents for, and ``platform.toml``'s
``[prices."provider:model"]`` tables add to them or replace them. A model with no price has no cost: its run shows
tokens only. A price is a list price and a run's cost an estimate (a bill may have tiers, discounts or a cache time
that this does not know), and it is stored with the run when it is made, so a later change of price does not rewrite
what was already spent.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Final

from mfactory_core.usage import TokenUsage

PER = Decimal(1_000_000)
CENT_FRACTION: Final = Decimal("0.000001")
"""A cost is kept to a millionth of a dollar."""


@dataclass(frozen=True, slots=True)
class Price:
    """Dollars per million tokens."""

    input: Decimal
    output: Decimal
    cache_read: Decimal | None = None
    """What a token served from the prompt cache costs. None: the same as ``input``."""
    cache_write: Decimal | None = None
    """What a token written to the prompt cache costs. None: the same as ``input``."""

    def cost(self, usage: TokenUsage) -> Decimal:
        read: int = min(usage.cache_read_tokens, usage.input_tokens)
        written: int = min(usage.cache_write_tokens, usage.input_tokens - read)
        fresh: int = usage.input_tokens - read - written
        total: Decimal = (
            fresh * self.input
            + read * (self.cache_read if self.cache_read is not None else self.input)
            + written * (self.cache_write if self.cache_write is not None else self.input)
            + usage.output_tokens * self.output
        ) / PER
        return total.quantize(CENT_FRACTION, rounding=ROUND_HALF_UP)


def _price(input: str, output: str, cache_read: str, cache_write: str) -> Price:
    return Price(Decimal(input), Decimal(output), Decimal(cache_read), Decimal(cache_write))


BUILT_IN: Final[Mapping[str, Price]] = {
    # List prices of Anthropic's API (cache writes are the 5-minute rate, 1.25 times the input price), as of
    # December 2026. Haiku's is the rate for a prompt of up to 100,000 tokens: above that its price is five times
    # higher, so a long Haiku run is under-estimated.
    "anthropic:claude-opus-5-5": _price("4", "20", "0.20", "5"),
    "anthropic:claude-sonnet-5-5": _price("2", "10", "0.10", "2.50"),
    "anthropic:claude-haiku-5-5": _price("0.10", "0.50", "0.01", "0.125"),
    "anthropic:claude-fable-5-2": _price("8", "40", "0.20", "10"),
}


class PriceBook:
    """The built-in prices, with the home's own on top."""

    def __init__(self, overrides: Mapping[str, Price] | None = None) -> None:
        self._prices: dict[str, Price] = {**BUILT_IN, **(overrides or {})}

    def cost(self, model: str, usage: TokenUsage) -> Decimal | None:
        """The estimated cost in dollars of ``usage`` by ``model`` (``provider:model``), or None for an unknown one."""
        price: Price | None = self._prices.get(model)
        return None if price is None else price.cost(usage)
