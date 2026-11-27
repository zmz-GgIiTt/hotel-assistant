"""Read live travel data through a configurable, normalized HTTP provider."""

import json
import os
import threading
from collections import OrderedDict
from datetime import datetime
from time import monotonic
from urllib.parse import urlencode
from urllib.request import Request, urlopen


TRAVEL_LABELS = {"weather": "天气", "traffic": "交通", "crowd": "景点客流", "route": "路线"}


class TravelProvider:
    def __init__(self):
        self.url = os.environ.get("HOTEL_TRAVEL_URL", "")
        self.token = os.environ.get("HOTEL_TRAVEL_KEY", "")
        self.city = os.environ.get("HOTEL_CITY", "").strip()
        self.origin = os.environ.get("HOTEL_ORIGIN", "").strip()
        self.cache = OrderedDict()
        self.inflight = set()
        self.lock = threading.Lock()

    def fetch(self, parameters):
        separator = "&" if "?" in self.url else "?"
        headers = {"Accept": "application/json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        with urlopen(Request(self.url + separator + urlencode(parameters), headers=headers), timeout=4) as response:
            raw = response.read(65_537)
        if len(raw) > 65_536:
            raise ValueError("Travel response too large")
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise ValueError("Expected a travel data object")
        result = {}
        for field, limit in (("summary", 2400), ("source", 100), ("observed_at", 40)):
            value = data.get(field)
            if not isinstance(value, str) or not value.strip() or len(value) > limit:
                raise ValueError(f"Invalid travel field {field}")
            result[field] = value.strip()
        if datetime.fromisoformat(result["observed_at"]).utcoffset() is None:
            raise ValueError("Travel timestamp must include a timezone")
        return result

    def query(self, kind, destination, origin, ttl):
        if not self.url or not self.city:
            return {"message": "酒店尚未接入当地旅行数据，可向前台查询。"}
        parameters = {"kind": kind, "city": self.city, "destination": destination, "origin": origin}
        key = tuple(parameters.values())
        started = monotonic()
        with self.lock:
            cached = self.cache.get(key)
            if cached:
                self.cache.move_to_end(key)
                last_attempt, last_success, data = cached
                if data and started - last_success < ttl:
                    return {**data, "stale": False}
                if started - last_attempt < min(ttl, 30):
                    return self.fallback(data)
            if key in self.inflight:
                return self.fallback(cached[2] if cached else None)
            self.inflight.add(key)
        result = None
        try:
            result = self.fetch(parameters)
        except (OSError, ValueError):
            return self.fallback(cached[2] if cached else None)
        finally:
            with self.lock:
                self.inflight.discard(key)
                previous_success, previous_data = cached[1:] if cached else (0, None)
                self.cache[key] = (monotonic(), monotonic() if result else previous_success, result or previous_data)
                self.cache.move_to_end(key)
                if len(self.cache) > 256:
                    self.cache.popitem(last=False)
        return {**result, "stale": False}

    @staticmethod
    def fallback(data):
        if data:
            return {**data, "stale": True}
        return {"message": "旅行数据暂时无法获取，请稍后再试或联系前台。"}
