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
)


def load_local_config(path):
    values = dotenv_values(path, encoding="utf-8-sig", interpolate=False)
    for key in HOTEL_ENV_KEYS:
        value = values.get(key)
        if value is not None:
            os.environ.setdefault(key, value)
