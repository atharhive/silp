"""Language-model adapters: config, HTTP client, router, usage recording, offline helpers."""

from silp_adapters.llm.client import LLMClient, LLMResponse, OpenAICompatClient
from silp_adapters.llm.config import ModelsConfig, load_models_config
from silp_adapters.llm.offline import (
    OllamaStatus,
    detect_ollama,
    missing_models,
    pull_hints,
    socket_guard,
)
from silp_adapters.llm.recorder import CallRecord, DbUsageRecorder, UsageRecorder
from silp_adapters.llm.router import ModelRouter

__all__ = [
    "CallRecord",
    "DbUsageRecorder",
    "LLMClient",
    "LLMResponse",
    "ModelRouter",
    "ModelsConfig",
    "OllamaStatus",
    "OpenAICompatClient",
    "UsageRecorder",
    "detect_ollama",
    "load_models_config",
    "missing_models",
    "pull_hints",
    "socket_guard",
]
