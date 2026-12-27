from decimal import Decimal, ROUND_CEILING
from nightcode.shared.models import SUPPORTED_CHAT_MODELS, find_supported_chat_model

TOKENS_PER_MILLION = Decimal("1000000")
USD_PER_CREDIT = Decimal("0.01")


def _validate_token_count(name: str, value: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"Credit conversion requires non-negative integer {name}")
    return value


def calculate_credits_for_usage(
    *,
    provider: str,
    model_id: str,
    input_tokens: int,
    output_tokens: int,
) -> int:
    in_t = _validate_token_count("input_tokens", input_tokens)
    out_t = _validate_token_count("output_tokens", output_tokens)

    model = find_supported_chat_model(model_id)
    if model is None or model.provider != provider:
        if not any(m.provider == provider for m in SUPPORTED_CHAT_MODELS):
            raise ValueError(f"Unsupported billing provider: {provider}")
        raise ValueError(f"Unsupported billing model: {model_id}")

    pricing = model.pricing
    if pricing.long_prompt_pricing and in_t > (pricing.long_prompt_over_tokens or 0):
        pricing = pricing.long_prompt_pricing
    in_price = Decimal(str(pricing.input_usd_per_million_tokens))
    out_price = Decimal(str(pricing.output_usd_per_million_tokens))
    cost_usd = (Decimal(in_t) * in_price + Decimal(out_t) * out_price) / TOKENS_PER_MILLION
    if cost_usd <= 0:
        return 0

    credits = int((cost_usd / USD_PER_CREDIT).to_integral_value(rounding=ROUND_CEILING))
    return max(1, credits)
