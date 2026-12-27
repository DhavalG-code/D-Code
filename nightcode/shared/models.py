from typing import Literal
from pydantic import BaseModel

SupportedProvider = Literal["anthropic", "openai", "groq"]



class ModelPricing(BaseModel):
    input_usd_per_million_tokens: float
    output_usd_per_million_tokens: float
    # Some models switch to a higher rate for the whole request once the prompt is long.
    long_prompt_over_tokens: int | None = None
    long_prompt_pricing: "ModelPricing | None" = None


class SupportedChatModel(BaseModel):
    id: str
    provider: SupportedProvider
    litellm_model: str
    pricing: ModelPricing


SUPPORTED_CHAT_MODELS: tuple[SupportedChatModel, ...] = (
    SupportedChatModel(
        id="claude-opus-4-6",
        provider="anthropic",
        litellm_model="anthropic/claude-opus-4-6",
        pricing=ModelPricing(input_usd_per_million_tokens=5.0, output_usd_per_million_tokens=25.0),
    ),
    SupportedChatModel(
        id="claude-sonnet-4-6",
        provider="anthropic",
        litellm_model="anthropic/claude-sonnet-4-6",
        pricing=ModelPricing(input_usd_per_million_tokens=3.0, output_usd_per_million_tokens=15.0),
    ),
    SupportedChatModel(
        id="claude-haiku-4-5",
        provider="anthropic",
        litellm_model="anthropic/claude-haiku-4-5",
        pricing=ModelPricing(input_usd_per_million_tokens=1.0, output_usd_per_million_tokens=5.0),
    ),
    SupportedChatModel(
        id="claude-haiku-5-5",
        provider="anthropic",
        litellm_model="anthropic/claude-haiku-5-5",
        pricing=ModelPricing(
            input_usd_per_million_tokens=0.1,
            output_usd_per_million_tokens=0.5,
            long_prompt_over_tokens=100_000,
            long_prompt_pricing=ModelPricing(input_usd_per_million_tokens=0.5, output_usd_per_million_tokens=2.5),
        ),
    ),
    SupportedChatModel(
        id="gpt-5.4",
        provider="openai",
        litellm_model="openai/gpt-5.4",
        pricing=ModelPricing(input_usd_per_million_tokens=2.5, output_usd_per_million_tokens=15.0),
    ),
    SupportedChatModel(
        id="gpt-5.4-mini",
        provider="openai",
        litellm_model="openai/gpt-5.4-mini",
        pricing=ModelPricing(input_usd_per_million_tokens=0.75, output_usd_per_million_tokens=4.5),
    ),
    SupportedChatModel(
        id="gpt-5.4-nano",
        provider="openai",
        litellm_model="openai/gpt-5.4-nano",
        pricing=ModelPricing(input_usd_per_million_tokens=0.2, output_usd_per_million_tokens=1.25),
    ),
    # Groq: cheap and fast, intended for simple testing only.
    SupportedChatModel(
        id="gpt-oss-20b",
        provider="groq",
        litellm_model="groq/openai/gpt-oss-20b",
        pricing=ModelPricing(input_usd_per_million_tokens=0.17, output_usd_per_million_tokens=0.36),
    ),
    SupportedChatModel(
        id="gpt-oss-120b",
        provider="groq",
        litellm_model="groq/openai/gpt-oss-120b",
        pricing=ModelPricing(input_usd_per_million_tokens=0.33, output_usd_per_million_tokens=0.71),
    ),
)

DEFAULT_CHAT_MODEL_ID = "claude-opus-4-6"

def find_supported_chat_model(model_id : str) -> SupportedChatModel | None:
    return next((m for m in SUPPORTED_CHAT_MODELS if m.id == model_id), None)