
"""Call AMap Web Services and normalize data for the hotel travel tools."""

import json
import re
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from urllib.parse import urlsplit, urlunsplit
from time import sleep

import httpx


BASE_URL = "https://restapi.amap.com"
SOURCE = "高德地图"
PHOTO_HOSTS = ("aos-cdn-image.amap.com", "aos-comment.amap.com", "store.is.autonavi.com")
POI_ID = re.compile(r"[A-Za-z0-9_-]{1,48}")
PLACE_TYPES = {"food": "050000", "scenic": "110000"}
CATEGORY_WORDS = {
    "food": {"美食", "餐饮", "小吃", "餐馆", "餐厅", "饭店"},
    "scenic": {"景点", "景区", "旅游景点", "风景区"},
}
PAGE_SIZE = 6
MAX_RESPONSE = 512_000
ROUTE_MODES = {"walking": "步行", "driving": "驾车"}
COORD_SYSTEMS = {"WGS84", "GCJ-02"}
CHINA_TIME = timezone(timedelta(hours=8))
GEOCODE_LEVELS = {"道路交叉路口", "兴趣点", "门牌号", "单元号", "公交地铁站点", "门址", "住宅区"}
MUNICIPALITIES = {"北京", "上海", "天津", "重庆"}


class AMapError(ValueError):
    def __init__(self, code=""):
        self.code = code
        super().__init__(f"高德请求失败（{code}）" if code else "高德响应不可用")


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


def coordinate_query(coordinates):
    longitude, latitude = coordinates
    return f"{longitude:.6f},{latitude:.6f}"


def integer_value(value):
    if type(value) is int:
        return value
    if isinstance(value, str) and re.fullmatch(r"-?[0-9]{1,9}", value):
        return int(value)
    return None


def fetched_time():
    return datetime.now(CHINA_TIME).isoformat(timespec="seconds")


def weather_time(value):
    if not isinstance(value, str):
        raise AMapError()
    try:
        stamp = datetime.fromisoformat(value)
    except ValueError:
        raise AMapError() from None
    return (stamp if stamp.tzinfo else stamp.replace(tzinfo=CHINA_TIME)).isoformat(timespec="seconds")


def place_photo(poi):
    photos = poi.get("photos")
    for photo in photos if isinstance(photos, list) else []:
        url = photo.get("url") if isinstance(photo, dict) else None
        if not isinstance(url, str) or len(url) > 1600:
            continue
        try:
            parts = urlsplit(url)
            port = parts.port
        except ValueError:
            continue
        if (
            parts.scheme in {"http", "https"} and parts.hostname in PHOTO_HOSTS and parts.path.startswith("/")
            and parts.username is None and parts.password is None and port in (None, 443)
        ):
            return urlunsplit(("https", parts.hostname, parts.path, parts.query, ""))
    return None


def city_name(value):
    return value.strip().removesuffix("市") if isinstance(value, str) else ""


class AMapClient:
    def __init__(self, key):
        self.key = key.strip()

    def get(self, path, **parameters):
        params = {**parameters, "key": self.key, "output": "json"}
        for attempt in range(2):
            try:
                with httpx.stream("GET", BASE_URL + path, params=params, timeout=4,
                                  follow_redirects=False, headers={"Accept": "application/json"}) as response:
                    response.raise_for_status()
                    payload = bytearray()
                    for block in response.iter_bytes():
                        payload.extend(block)
                        if len(payload) > MAX_RESPONSE:
                            raise AMapError()
                data = json.loads(payload)
                break
            except (httpx.TimeoutException, httpx.NetworkError, httpx.HTTPStatusError) as exc:
                temporary = not isinstance(exc, httpx.HTTPStatusError) or exc.response.status_code in (502, 503, 504)
                if attempt or not temporary:
                    raise AMapError() from None
                sleep(0.15)
            except (httpx.HTTPError, ValueError):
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
            place = {
                "id": poi_id, "name": name.strip()[:120], "coordinates": point,
                "address": address.strip()[:160] if isinstance(address, str) else "",
                "source": SOURCE,
            }
            if parameters.get("show_fields") == "photos" and (photo_url := place_photo(poi)):
                place["photo_url"] = photo_url
            places.setdefault(poi_id, place)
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
            return name.replace(" ", "").removeprefix(city if name.startswith(city) else city_prefix)

        exact = [place for place in candidates if local_name(place["name"]) == local_name(near)]
        return exact or candidates

    def query_places(self, city, keyword, near, category):
        parameters = {"region": city, "city_limit": "true", "page_size": PAGE_SIZE, "show_fields": "photos"}
        if category in PLACE_TYPES:
            parameters["types"] = PLACE_TYPES[category]
        if keyword and keyword not in CATEGORY_WORDS.get(category, ()):
            parameters["keywords"] = keyword
        path = "/v5/place/text"
        center = None
        if near:
            options = self.location_options(city, near, "查询中心")
            if len(options) != 1:
                return self.location_prompt("near", "周边搜索中心", options)
            center = options[0]
            parameters.update(location=coordinate_query(center["coordinates"]), radius=1500)
            path = "/v5/place/around"
        places = self.pois(city, path, **parameters)
        if not places:
            return {"message": "没有找到匹配地点，请调整关键词后再试。"}
        markers = [
            {"id": place["id"], "label": place["name"], "coordinates": place["coordinates"]}
            for place in places
        ]
        media = [
            {"url": url, "alt": place["name"], "source": SOURCE, "place_id": place["id"]}
            for place in places if (url := place.pop("photo_url", None))
        ]
        area = f"{center['name']}附近" if center else city
        names = "、".join(place["name"] for place in places[:3])
        return {
            "summary": f"在{area}找到 {len(places)} 个地点，包括{names}。",
            "source": SOURCE, "observed_at": fetched_time(),
            "places": places, "media": media, "map": {"coord_system": "GCJ-02", "markers": markers},
        }

    def location_options(self, city, value, label):
        if isinstance(value, dict) and "coordinates" in value:
            point = value["coordinates"]
            if value["coord_system"] == "WGS84":
                data = self.get("/v3/assistant/coordinate/convert", locations=coordinate_query(point), coordsys="gps")
                point = parse_coordinates(data.get("locations"))
                if point is None:
                    raise AMapError()
            return [{"name": label, "coordinates": point}]
        if isinstance(value, str) and re.search(r"[0-9０-９]+号", value):
            precise = self.address_options(city, value)
            if precise:
                return precise
        options = self.center_options(city, value)
        if options or isinstance(value, dict):
            return options
        return self.address_options(city, value)

    def address_options(self, city, address):
        data = self.get("/v3/geocode/geo", address=address, city=city)
        rows = data.get("geocodes")
        if not isinstance(rows, list):
            raise AMapError()
        options = {}
        for row in rows:
            if not isinstance(row, dict) or not self.in_city({**row, "cityname": row.get("city")}, city):
                continue
            point = parse_coordinates(row.get("location"))
            label = row.get("formatted_address") or address
            level = row.get("level")
            if point and isinstance(label, str) and isinstance(level, str) and level in GEOCODE_LEVELS:
                options.setdefault(tuple(point), {"name": label[:160], "coordinates": point})
        return list(options.values())

    def query_route(self, city, origin, destination, mode):
        points = []
        for field, label, value in (("origin", "起点", origin), ("destination", "终点", destination)):
            choices = self.location_options(city, value, label)
            if len(choices) != 1:
                return self.location_prompt(field, label, choices)
            points.append(choices[0])
        start, end = points
        origin_point = coordinate_query(start["coordinates"])
        destination_point = coordinate_query(end["coordinates"])
        if origin_point == destination_point:
            return {"kind": "clarify", "message": "起点和终点相同，请选择不同地点。", "select_field": "destination"}
        data = self.get(f"/v5/direction/{mode}", origin=origin_point, destination=destination_point, show_fields="cost,polyline")
        route = data.get("route")
        paths = route.get("paths", []) if isinstance(route, dict) else []
        for path in paths if isinstance(paths, list) else []:
            mapped = route_details(path, mode)
            if mapped:
                break
        else:
            return {"message": "高德没有返回可绘制的路线，可以试试其他起终点或出行方式。"}
        markers = [
            {"id": key, "label": place["name"], "coordinates": place["coordinates"]}
            for key, place in (("start", start), ("end", end))
        ]
        seconds = mapped["duration_s"]
        minutes = max(1, (seconds + 30) // 60) if seconds else 0
        return {
            "summary": f"从{start['name']}到{end['name']}，{ROUTE_MODES[mode]}约 {minutes} 分钟、{mapped['distance_m']} 米。",
            "source": SOURCE, "observed_at": mapped["computed_at"],
            "map": {"coord_system": "GCJ-02", "markers": markers, "route": mapped},
        }

    @staticmethod
    def location_prompt(field, label, choices):
        selectable = [item for item in choices if "id" in item]
        message = f"请从候选中选择{label}。" if selectable else f"请填写更具体的{label}，例如地标或门牌地址。"
        return {"kind": "clarify", "message": message, "places": selectable, "select_field": field}

    @lru_cache(maxsize=16)
    def city_code(self, city):
        data = self.get("/v3/config/district", keywords=city, subdistrict=0, extensions="base")
        rows = data.get("districts")
        if not isinstance(rows, list):
            raise AMapError()
        codes = set()
        for row in rows:
            if not isinstance(row, dict):
                continue
            name = city_name(row.get("name"))
            code = row.get("adcode")
            matches = city_name(city) in (name, code, row.get("citycode"))
            level = row.get("level")
            if matches and (level == "city" or (level == "province" and name in MUNICIPALITIES)):
                if isinstance(code, str) and re.fullmatch(r"[0-9]{6}", code):
                    codes.add(code)
        if len(codes) != 1:
            raise AMapError()
        return codes.pop()

    def query_weather(self, city, forecast):
        code = self.city_code(city)
        data = self.get("/v3/weather/weatherInfo", city=code, extensions="all" if forecast else "base")
        rows = data.get("forecasts" if forecast else "lives")
        if not isinstance(rows, list) or not rows or not isinstance(rows[0], dict):
            raise AMapError()
        first = rows[0]
        when = weather_time(first.get("reporttime"))
        if forecast:
            casts = first.get("casts")
            forecasts = [value for row in casts if (value := forecast_day(row))] if isinstance(casts, list) else []
            if not forecasts:
                raise AMapError()
            parts = [f"{day['date']} 白天{day['day_weather']} {day['day_temperature_c']}℃，夜间{day['night_weather']} {day['night_temperature_c']}℃"
                     for day in forecasts]
            summary = f"{city}天气预报。{'。'.join(parts)}。"
            weather = {"mode": "forecast", "days": forecasts}
        else:
            condition = first.get("weather")
            temperature = integer_value(first.get("temperature"))
            if not isinstance(condition, str) or not condition or temperature is None:
                raise AMapError()
            condition = condition[:30]
            summary = f"{city}当前{condition}，气温 {temperature}℃。"
            weather = {"mode": "live", "condition": condition, "temperature_c": temperature}
        return {"summary": summary, "source": SOURCE, "observed_at": when, "weather": weather}

    def query_traffic(self, city, road, near):
        if near:
            choices = self.location_options(city, near, "查询中心")
            if len(choices) != 1:
                return self.location_prompt("near", "查询中心", choices)
            center = choices[0]
            data = self.get("/v3/traffic/status/circle", location=coordinate_query(center["coordinates"]),
                            radius=1000, extensions="base")
            label = f"{center['name']}附近"
        else:
            data = self.get("/v3/traffic/status/road", name=road, adcode=self.city_code(city), extensions="base")
            label = road
        info = data.get("trafficinfo")
        description = info.get("description") if isinstance(info, dict) else None
        evaluation = info.get("evaluation") if isinstance(info, dict) else None
        status = integer_value(evaluation.get("status")) if isinstance(evaluation, dict) else None
        if not isinstance(description, str) or not description.strip() or status == 0:
            raise AMapError()
        fetched = fetched_time()
        return {
            "summary": f"{label}路况。{description.strip()[:1400]}",
            "source": SOURCE, "observed_at": fetched,
            "traffic": {"label": label, "status": status, "fetched_at": fetched},
        }


def route_details(path, mode):
    if not isinstance(path, dict) or not isinstance(path.get("cost"), dict):
        return None
    distance = integer_value(path.get("distance"))
    duration = integer_value(path["cost"].get("duration"))
    raw_steps = path.get("steps")
    if distance is None or duration is None or distance < 0 or duration < 0 or not isinstance(raw_steps, list):
        return None
    steps, polyline = [], []
    for step in raw_steps:
        if not isinstance(step, dict) or not isinstance(step.get("polyline"), str):
            return None
        points = [parse_coordinates(value) for value in step["polyline"].split(";")]
        length = integer_value(step.get("step_distance"))
        instruction = step.get("instruction")
        if any(point is None for point in points) or length is None or length < 0 or not isinstance(instruction, str):
            return None
        for point in points:
            if not polyline or point != polyline[-1]:
                polyline.append(point)
        steps.append({"instruction": instruction[:300], "distance_m": length})
    if len(polyline) < 2:
        return None
    return {
        "mode": mode, "polyline": polyline, "steps": steps, "distance_m": distance,
        "duration_s": duration, "computed_at": fetched_time(), "source": SOURCE,
    }


def forecast_day(row):
    if not isinstance(row, dict):
        return None
    try:
        day = date.fromisoformat(row.get("date"))
    except (ValueError, TypeError):
        return None
    day_temp = integer_value(row.get("daytemp"))
    night_temp = integer_value(row.get("nighttemp"))
    day_weather, night_weather = row.get("dayweather"), row.get("nightweather")
    if day_temp is None or night_temp is None or not all(isinstance(v, str) and v for v in (day_weather, night_weather)):
        return None
    return {
        "date": day.isoformat(), "day_weather": day_weather[:30], "night_weather": night_weather[:30],
        "day_temperature_c": day_temp, "night_temperature_c": night_temp,
    }
