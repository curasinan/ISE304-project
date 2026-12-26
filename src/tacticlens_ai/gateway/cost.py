"""Cost of a model call, from this project's own price table.

LiteLLM's bundled price list is not used: it does not know every model this
project names, and it reports a cost of zero for a model it does not know.
"""

from decimal import ROUND_CEILING

from tacticlens_ai.gateway.config import ModelConfig

_CHARS_PER_TOKEN = 3


def cost_micro_usd(model: ModelConfig, *, input_tokens: int, output_tokens: int) -> int:
    """Cost in micro-USD, rounded up so that a part of a millionth is never lost."""
    if input_tokens < 0 or output_tokens < 0:
        raise ValueError("token counts cannot be negative")
    input_price, output_price = model.input_usd_per_mtok, model.output_usd_per_mtok
    threshold = model.long_prompt_threshold_tokens
    if (
        threshold is not None
        and input_tokens > threshold
        and model.long_input_usd_per_mtok is not None
        and model.long_output_usd_per_mtok is not None
    ):
        input_price, output_price = model.long_input_usd_per_mtok, model.long_output_usd_per_mtok
    # US dollars per million tokens is the same number as micro-USD per token.
    exact = input_tokens * input_price + output_tokens * output_price
    return int(exact.to_integral_value(rounding=ROUND_CEILING))


def estimate_tokens(chars: int) -> int:
    """A rough token count for text of this length, used only when the provider reports none.

    One token per three characters, rounded up. For English and Turkish prose this
    is on the high side, which is the safe direction for a cost estimate.
    """
    return -(-chars // _CHARS_PER_TOKEN)
