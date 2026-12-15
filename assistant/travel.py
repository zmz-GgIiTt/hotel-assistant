"""Read live travel data through a configurable, normalized HTTP provider."""

import hashlib
import json
import os
import threading
from collections import OrderedDict
from datetime import datetime
from time import monotonic, time
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from redis import Redis, RedisError

from assistant.amap import AMapClient, AMapError


class TravelProvider:
    def __init__(self):
        self.url = os.environ.get("HOTEL_TRAVEL_URL", "")
        self.token = os.environ.get("HOTEL_TRAVEL_KEY", "")
        self.city = os.environ.get("HOTEL_CITY", "").strip()
        self.origin = os.environ.get("HOTEL_ORIGIN", "").strip()
        self.amap = AMapClient(os.environ.get("HOTEL_AMAP_WEB_KEY", ""))
        redis_url = os.environ.get("HOTEL_REDIS_URL", "")
        self.redis = Redis.from_url(redis_url, socket_timeout=0.3, socket_connect_timeout=0.3,
                                    retry_on_timeout=False) if redis_url else None
        self.cache = OrderedDict()
        self.inflight = set()
        self.lock = threading.Lock()

    def fetch(self, parameters):
        kind, city = parameters["kind"], parameters["city"]
        destination, origin = parameters["destination"], parameters["origin"]
        if kind == "places":
            return self.amap.query_places(city, destination, origin, parameters["category"])
        if self.amap.key:
            if kind == "route":
                return self.amap.query_route(city, origin, destination, parameters["mode"])
            if kind == "weather":
                return self.amap.query_weather(city, parameters["forecast"])
            if kind == "traffic":
                return self.amap.query_traffic(city, destination, origin)
        return self.fetch_legacy({key: parameters[key] for key in ("kind", "city", "destination", "origin")})

    def fetch_legacy(self, parameters):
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

    def shared_fetch(self, key, parameters, ttl):
        # Never put a guest location, a route or a hotel order into the shared cache.
        if not self.redis or not self.amap.key or parameters["kind"] not in ("weather", "places", "traffic"):
            return self.fetch(parameters)
        if isinstance(parameters["origin"], dict) or isinstance(parameters["destination"], dict):
            return self.fetch(parameters)
        hashed = hashlib.sha256(f"{ttl}:{key}".encode()).hexdigest()
        cache_key = "hotel:amap:v1:" + hashed
        try:
            raw = self.redis.get(cache_key)
            if raw:
                value = json.loads(raw)
                if isinstance(value, dict) and isinstance(value.get("summary"), str):
                    age = time() - float(value.get("_stored_at", 0))
                    if 0 <= age < ttl:
                        return value
        except (RedisError, ValueError, TypeError, OSError):
            return self.fetch(parameters)
        result = self.fetch(parameters)
        if "summary" in result:
            try:
                self.redis.setex(cache_key, ttl, json.dumps({**result, "_stored_at": time()}, ensure_ascii=False))
            except (RedisError, OSError):
                pass
        return result

    def query(self, kind, destination, origin, ttl, *, category="any", mode="walking", forecast=False):
        configured = self.amap.key or (self.url if kind != "places" else "")
        if not configured or not self.city:
            return {"message": "酒店尚未接入当地旅行数据，可向前台查询。"}
        if not self.amap.key and (isinstance(origin, dict) or isinstance(destination, dict) or forecast):
            return {"message": "当前旅行数据供应商暂不支持此查询方式。"}
        parameters = {"kind": kind, "city": self.city, "destination": destination, "origin": origin}
        if kind == "places":
            parameters["category"] = category
        elif kind == "route":
            parameters["mode"] = mode
        elif kind == "weather":
            parameters["forecast"] = forecast
        ttl = min(ttl, {"weather": 900, "traffic": 120, "route": 300, "places": 1800}[kind])
        key = json.dumps(parameters, sort_keys=True, ensure_ascii=False)
        started = monotonic()
        with self.lock:
            cached = self.cache.get(key)
            if cached:
                self.cache.move_to_end(key)
                last_attempt, last_success, data = cached
                if data and started - last_success > ttl + 300:
                    data = None
                    cached = (last_attempt, 0, None)
                if data and started - last_success < ttl:
                    return {**data, "stale": False}
                if started - last_attempt < min(ttl, 30):
                    return self.fallback(data)
            if key in self.inflight:
                return self.fallback(cached[2] if cached else None)
            self.inflight.add(key)
        result = None
        age = 0
        try:
            result = self.shared_fetch(key, parameters, ttl)
            if "_stored_at" in result:
                age = max(0, time() - float(result.pop("_stored_at")))
        except AMapError as error:
            if error.code == "10009" and (not cached or not cached[2]):
                return {"message": "酒店的高德 Web 服务凭据平台不匹配，请联系前台。"}
            return self.fallback(cached[2] if cached else None)
        except (OSError, ValueError):
            return self.fallback(cached[2] if cached else None)
        finally:
            with self.lock:
                self.inflight.discard(key)
                previous_success, previous_data = cached[1:] if cached else (0, None)
                self.cache[key] = (monotonic(), monotonic() - age if result else previous_success, result or previous_data)
                self.cache.move_to_end(key)
                if len(self.cache) > 256:
                    self.cache.popitem(last=False)
        return {**result, "stale": False}

    @staticmethod
    def fallback(data):
        if data:
            return {**data, "stale": True}
        return {"message": "旅行数据暂时无法获取，请稍后再试或联系前台。"}
