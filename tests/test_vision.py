"""Check the visual model's SSE and search-hint schema at the provider boundary."""

import json
import unittest
from io import BytesIO
from unittest.mock import patch

from assistant.vision import VisionClient, VisionError


class VisionTest(unittest.TestCase):
    @patch("assistant.vision.opener.open")
    def test_stream_validates_search_hints(self, open_request):
        client = VisionClient()
        client.base_url = "https://sample.cn-beijing.maas.aliyuncs.com/compatible-mode/v1"
        client.key, client.model = "fixture-key", "qwen3.8-omni-flash"
        hint = {"category": "landmark", "keyword": "西安钟楼"}
        event = {"choices": [{"delta": {"content": json.dumps(hint)}, "finish_reason": "stop"}]}
        body = "data: " + json.dumps(event) + "\n\ndata: [DONE]\n\n"
        open_request.return_value = BytesIO(body.encode())
        self.assertEqual(client.inspect("", [b"fixture-jpeg"]).keyword, "西安钟楼")
        request = open_request.call_args.args[0]
        data = json.loads(request.data)
        self.assertEqual(data["modalities"], ["text"])
        self.assertTrue(data["messages"][1]["content"][0]["image_url"]["url"].startswith("data:image/jpeg;base64,"))
        event["choices"][0]["delta"]["content"] = '{"category":"request","keyword":"fixture"}'
        open_request.return_value = BytesIO(("data: " + json.dumps(event) + "\n\n").encode())
        with self.assertRaises(VisionError):
            client.inspect("", [b"fixture-jpeg"])
