"""What a model run cost, in tokens. A leaf module: the agents and the jobs both use it."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class TokenUsage:
    """The tokens one agent run used, summed over its model calls."""

    input_tokens: int = 0
    """Read by the model: the prompt, the tools' results, and the conversation so far, once for each call. It
    includes ``cache_read_tokens`` and ``cache_write_tokens``."""
    output_tokens: int = 0
    """Written by the model."""
    cache_read_tokens: int = 0
    """Of the input, what the provider served from its prompt cache, at a lower price."""
    cache_write_tokens: int = 0
    """Of the input, what the provider wrote to its prompt cache, at a higher price."""

    @property
    def total(self) -> int:
        return self.input_tokens + self.output_tokens
