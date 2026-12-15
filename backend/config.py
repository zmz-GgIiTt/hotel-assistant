"""Load the hotel application's supported settings from a local dotenv file."""

import os

from dotenv import dotenv_values


HOTEL_ENV_KEYS = (
    "HOTEL_HOST",
    "HOTEL_PORT",
    "HOTEL_ADMIN_KEY",
    "HOTEL_SECURE_COOKIE",
    "HOTEL_LLM_URL",
    "HOTEL_LLM_MODEL",
    "HOTEL_LLM_KEY",
    "HOTEL_TRAVEL_URL",
    "HOTEL_CITY",
    "HOTEL_ORIGIN",
    "HOTEL_TRAVEL_KEY",
    "HOTEL_QWEN_URL", "HOTEL_QWEN_MODEL", "HOTEL_QWEN_KEY",
    "HOTEL_DEEPSEEK_URL", "HOTEL_DEEPSEEK_MODEL", "HOTEL_DEEPSEEK_KEY",
    "HOTEL_REDIS_URL", "HOTEL_MILVUS_URI", "HOTEL_MILVUS_TOKEN",
    "HOTEL_NEO4J_URI",
    "HOTEL_NEO4J_USERNAME",
    "HOTEL_NEO4J_PASSWORD",
    "HOTEL_NEO4J_DATABASE",
    "HOTEL_BAILIAN_BASE_URL",
    "HOTEL_BAILIAN_API_KEY",
    "HOTEL_VISION_MODEL",
    "HOTEL_EMBEDDING_PROVIDER",
    "HOTEL_EMBEDDING_MODEL",
    "HOTEL_EMBEDDING_DIMENSIONS",
    "HOTEL_AMAP_WEB_KEY",
    "HOTEL_AMAP_JS_KEY",
    "HOTEL_AMAP_JS_SECURITY_CODE",
    "HOTEL_AMAP_JS_PROXY_URL",
)


def load_local_config(path):
    values = dotenv_values(path, encoding="utf-8-sig", interpolate=False)
    for key in HOTEL_ENV_KEYS:
        value = values.get(key)
        if value is not None:
            os.environ.setdefault(key, value)
