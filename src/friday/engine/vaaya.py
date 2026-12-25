"""Vaaya free model catalogue and registration."""

from friday.core.registry import EngineRegistry
from friday.engine.public_chat import PublicChatEngine

PRIMARY = "vaaya/openai/gpt-oss-120b:free"
SMALL = "vaaya/openai/gpt-oss-20b:free"
DEEPSEEK = "vaaya/deepseek/deepseek-v4.1-flash:free"
GEMMA = "vaaya/google/gemma-4-26b-a4b-it:free"
CONTEXTS = {PRIMARY: 131072, DEEPSEEK: 1000000, GEMMA: 262144, SMALL: 131072}
CHAT_MODELS = tuple(CONTEXTS)
NATIVE_TOOL_MODELS = frozenset(CHAT_MODELS)


@EngineRegistry.register("vaaya")
class VaayaEngine(PublicChatEngine):
    """Only advertise the gateway with a key and a persistent, shared budget."""

    engine_id = "vaaya"
    display_name = "Vaaya"
    _url = "https://vaaya.ai/api/llm/v1/chat/completions"
    models = CHAT_MODELS
    effort_models = (PRIMARY, SMALL)
