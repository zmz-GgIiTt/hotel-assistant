
"""Call the AMap Web Service API and normalize city-level POI results."""

import json
import re
from datetime import datetime, timezone
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener


BASE_URL = "https://restapi.amap.com"
SOURCE = "高德地图"
POI_ID = re.compile(r"[A-Za-z0-9_-]{1,48}")
PLACE_TYPES = {"food": "050000", "scenic": "110000"}
CATEGORY_WORDS = {
    "food": {"美食", "餐饮", "小吃", "餐馆", "餐厅", "饭店"},
    "scenic": {"景点", "景区", "旅游景点", "风景区"},
}
PAGE_SIZE = 6
MAX_RESPONSE = 512_000


class AMapError(ValueError):
    def __init__(self, code=""):
        self.code = code
        super().__init__(f"高德请求失败（{code}）" if code else "高德响应不可用")


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


opener = build_opener(_NoRedirect())


def place_category(keyword):
    return next((name for name, words in CATEGORY_WORDS.items() if keyword in words), "any")


def parse_coordinates(value):
    if not isinstance(value, str):
        return None
    try:
        longitude, latitude = (float(item) for item in value.split(","))
    except ValueError:
        return None
    if -180 <= longitude <= 180 and -90 <= latitude <= 90:
        return [longitude, latitude]
    return None


def city_name(value):
    return value.strip().removesuffix("市") if isinstance(value, str) else ""


class AMapClient:
    def __init__(self, key):
        self.key = key.strip()

    def get(self, path, **parameters):
        query = urlencode({**parameters, "key": self.key, "output": "json"})
        request = Request(BASE_URL + path + "?" + query, headers={"Accept": "application/json"})
        try:
            with opener.open(request, timeout=4) as response:
                payload = response.read(MAX_RESPONSE + 1)
            if len(payload) > MAX_RESPONSE:
                raise ValueError("AMap response too large")
            data = json.loads(payload)
        except (OSError, ValueError):
            raise AMapError() from None
        if not isinstance(data, dict):
            raise AMapError()
        if str(data.get("status")) != "1":
            code = str(data.get("infocode", ""))
            raise AMapError(code if re.fullmatch(r"[0-9]{5}", code) else "")
        return data

    @staticmethod
    def in_city(poi, city):
        name = city_name(city)
        if name.isascii() and name.isdecimal():
            adcode = poi.get("adcode")
            if len(name) == 6 and name.endswith("00") and isinstance(adcode, str):
                return adcode.startswith(name[:4])
            return poi.get("citycode") == name or adcode == name
        return city_name(poi.get("cityname")) == name

    def pois(self, city, path, **parameters):
        data = self.get(path, **parameters)
        raw_places = data.get("pois", [])
        if not isinstance(raw_places, list):
            raise AMapError()
        places = {}
        for poi in raw_places:
            if not isinstance(poi, dict) or not self.in_city(poi, city):
                continue
            poi_id = poi.get("id")
            name = poi.get("name")
            point = parse_coordinates(poi.get("location"))
            if not isinstance(poi_id, str) or not POI_ID.fullmatch(poi_id) or not point:
                continue
            if not isinstance(name, str) or not name.strip():
                continue
            address = poi.get("address")
            places.setdefault(poi_id, {
                "id": poi_id, "name": name.strip()[:120], "coordinates": point,
                "address": address.strip()[:160] if isinstance(address, str) else "",
                "source": SOURCE,
            })
        return list(places.values())[:PAGE_SIZE]

    def text_search(self, city, keyword):
        return self.pois(
            city, "/v5/place/text", keywords=keyword, region=city, city_limit="true", page_size=PAGE_SIZE,
        )

    def center_options(self, city, near):
        if isinstance(near, dict):
            poi_id = near["place_id"]
            return [
                place for place in self.pois(city, "/v5/place/detail", id=poi_id) if place["id"] == poi_id
            ]
        candidates = self.text_search(city, near)
        city_prefix = city_name(city)

        def local_name(name):
            return name.replace(" ", "").removeprefix(city_prefix)

        exact = [place for place in candidates if local_name(place["name"]) == local_name(near)]
        return exact or candidates

    def query_places(self, city, keyword, near, category):
        parameters = {"region": city, "city_limit": "true", "page_size": PAGE_SIZE}
        if category in PLACE_TYPES:
            parameters["types"] = PLACE_TYPES[category]
        if keyword and keyword not in CATEGORY_WORDS.get(category, ()):
            parameters["keywords"] = keyword
        path = "/v5/place/text"
        center = None
        if near:
            options = self.center_options(city, near)
            if len(options) != 1:
                message = "请从候选地标中选择周边搜索中心。" if options else "没找到这个地标，请换一个地名。"
                return {"kind": "clarify", "message": message, "places": options, "select_field": "near"}
            center = options[0]
            longitude, latitude = center["coordinates"]
            parameters.update(location=f"{longitude:.6f},{latitude:.6f}", radius=1500)
            path = "/v5/place/around"
        places = self.pois(city, path, **parameters)
        if not places:
            return {"message": "没有找到匹配地点，请调整关键词后再试。"}
        markers = [
            {"id": place["id"], "label": place["name"], "coordinates": place["coordinates"]}
            for place in places
        ]
        area = f"{center['name']}附近" if center else city
        names = "、".join(place["name"] for place in places[:3])
        return {
            "summary": f"在{area}找到 {len(places)} 个地点，包括{names}。",
            "source": SOURCE, "observed_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "places": places, "map": {"coord_system": "GCJ-02", "markers": markers},
        }
