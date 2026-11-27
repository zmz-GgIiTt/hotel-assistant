"""Check dotenv precedence and that only supported settings are loaded."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend.config import HOTEL_ENV_KEYS, load_local_config


class ConfigTest(unittest.TestCase):
    def test_file_settings_and_environment_precedence(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / ".env"
            path.write_text(
                "HOTEL_PORT=9000\nHOTEL_ADMIN_KEY='test # value'\n"
                "HOTEL_LLM_KEY='literal-${HOTEL_PORT}'\n"
                "HOTEL_TRAVEL_URL=https://unused.example\n"
                "DB_PASSWORD=unrelated\n",
                encoding="utf-8-sig",
            )
            with patch.dict(os.environ, {"HOTEL_PORT": "8001", "HOTEL_TRAVEL_URL": ""}, clear=True):
                load_local_config(path)
                self.assertEqual(os.environ["HOTEL_PORT"], "8001")
                self.assertEqual(os.environ["HOTEL_ADMIN_KEY"], "test # value")
                self.assertEqual(os.environ["HOTEL_LLM_KEY"], "literal-${HOTEL_PORT}")
                self.assertEqual(os.environ["HOTEL_TRAVEL_URL"], "")
                self.assertNotIn("DB_PASSWORD", os.environ)

    def test_example_lists_all_supported_keys_with_blank_secrets(self):
        example = Path(__file__).resolve().parents[1] / ".env.example"
        with patch.dict(os.environ, {}, clear=True):
            load_local_config(example)
            self.assertEqual(set(os.environ), set(HOTEL_ENV_KEYS))
            for key in (
                "HOTEL_ADMIN_KEY", "HOTEL_LLM_KEY", "HOTEL_TRAVEL_KEY",
                "HOTEL_NEO4J_PASSWORD", "HOTEL_BAILIAN_API_KEY", "HOTEL_AMAP_WEB_KEY",
                "HOTEL_AMAP_JS_KEY", "HOTEL_AMAP_JS_SECURITY_CODE",
            ):
                self.assertEqual(os.environ[key], "")
            self.assertEqual(os.environ["HOTEL_EMBEDDING_DIMENSIONS"], "1024")
