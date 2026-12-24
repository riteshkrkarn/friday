"""Reviewed Workers AI text chat models. Discovery alone cannot enable billing."""

from dataclasses import dataclass


@dataclass(frozen=True)
class ChatModel:
    # Neurons per million tokens, equivalent to micro-Neurons per token.
    input_rate: int
    output_rate: int
    tools: bool = False
    efforts: tuple[str, ...] = ()


DEFAULT_MODEL = "cloudflare/openai/gpt-oss-120b"
GPT_EFFORTS = ("high", "medium", "low")

# Workers AI account catalog and https://developers.cloudflare.com/workers-ai/platform/pricing/
# reviewed 2026-12-24. Use uncached prices. See docs/testing/cloudflare-models.md.
CHAT_MODELS = {
    DEFAULT_MODEL: ChatModel(31_818, 68_182, tools=True, efforts=GPT_EFFORTS),
    "cloudflare/openai/gpt-oss-20b": ChatModel(
        18_182, 27_273, tools=True, efforts=GPT_EFFORTS
    ),
    "cloudflare/meta/llama-3.3-70b-instruct-fp8-fast": ChatModel(
        26_668, 204_805, tools=True
    ),
    "cloudflare/meta/llama-4-scout-17b-16e-instruct": ChatModel(
        24_545, 77_273, tools=True
    ),
    "cloudflare/meta/llama-3.2-11b-vision-instruct": ChatModel(4_410, 61_493),
    "cloudflare/zai-org/glm-4.7-flash": ChatModel(5_500, 36_400, tools=True),
    "cloudflare/ibm-granite/granite-4.0-h-micro": ChatModel(1_542, 10_158, tools=True),
    "cloudflare/qwen/qwen3.8-27b": ChatModel(
        40_909, 290_909, tools=True, efforts=("xhigh", "medium", "low")
    ),
    "cloudflare/qwen/qwen2.5-coder-32b-instruct": ChatModel(60_000, 90_909),
    "cloudflare/google/gemma-4-26b-a4b-it": ChatModel(9_091, 27_273, tools=True),
    "cloudflare/aisingapore/gemma-sea-lion-v4-27b-it": ChatModel(31_876, 50_488),
    "cloudflare/mistralai/mistral-small-3.1-24b-instruct": ChatModel(
        31_876, 50_488, tools=True
    ),
    "cloudflare/daily-co/phonellm-mini-alpha-2": ChatModel(5_455, 21_818, tools=True),
    # LoRA lacks a published Neuron row. Reserve the highest published
    # text rates for admission, then settle against reported usage.
    "cloudflare/mistral/mistral-7b-instruct-v0.2-lora": ChatModel(127_273, 606_061),
}
NATIVE_TOOL_MODELS = frozenset(key for key, spec in CHAT_MODELS.items() if spec.tools)
MANUAL_MODELS = frozenset(CHAT_MODELS) - {DEFAULT_MODEL}
