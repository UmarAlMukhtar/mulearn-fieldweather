"""Weather dashboard and server-side OpenWeather API proxy."""

import json
import math
import os
import threading
import time
from collections import OrderedDict, deque
from datetime import datetime, timezone
from http.client import HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

PUBLIC = Path(__file__).resolve().parent / "public"
STATIC = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/styles.css": ("styles.css", "text/css; charset=utf-8"),
    "/example.json": ("example.json", "application/json"),
}
PROVIDER = "https://api.openweathermap.org"
CACHE_TTL = 300
MAX_CACHE_ITEMS = 128
MAX_RESPONSE_BYTES = 1024 * 1024


class ApiError(Exception):
    def __init__(self, status, code, message):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class WeatherService:
    def __init__(self, api_key):
        self.api_key = api_key
        self.cache = OrderedDict()
        self.request_times = deque()
        self.lock = threading.Lock()
        self.slots = threading.BoundedSemaphore(4)

    def cached(self, key, load):
        if not self.api_key:
            raise ApiError(
                503, "not_configured", "Live weather needs an OpenWeather API key."
            )
        with self.lock:
            now = time.monotonic()
            if key in self.cache:
                expires, data = self.cache.pop(key)
                if expires > now:
                    self.cache[key] = (expires, data)
                    return data, True
        if not self.slots.acquire(blocking=False):
            raise ApiError(429, "busy", "Weather requests are busy. Try again shortly.")
        try:
            data = load()
            with self.lock:
                self.cache[key] = (time.monotonic() + CACHE_TTL, data)
                while len(self.cache) > MAX_CACHE_ITEMS:
                    self.cache.popitem(last=False)
            return data, False
        finally:
            self.slots.release()

    def upstream(self, path, params):
        with self.lock:
            now = time.monotonic()
            while self.request_times and self.request_times[0] <= now - 60:
                self.request_times.popleft()
            if len(self.request_times) >= 30:
                raise ApiError(
                    429, "rate_limited", "Weather request limit reached. Try again shortly."
                )
            self.request_times.append(now)

        query = urlencode({**params, "appid": self.api_key})
        request = Request(f"{PROVIDER}{path}?{query}", headers={"Accept": "application/json"})
        try:
            with build_opener(NoRedirect()).open(request, timeout=8) as response:
                body = response.read(MAX_RESPONSE_BYTES + 1)
            if len(body) > MAX_RESPONSE_BYTES:
                raise ValueError("Provider response too large")
            return json.loads(body)
        except HTTPError as error:
            code = error.code
            error.close()
            if code in (401, 403):
                raise ApiError(
                    401, "provider_auth", "OpenWeather rejected the server API key."
                ) from None
            if code == 429:
                raise ApiError(
                    429, "provider_limit", "OpenWeather is rate limiting requests. Try again later."
                ) from None
            if code == 404:
                raise ApiError(
                    404, "not_found", "OpenWeather has no data for this location."
                ) from None
        except (OSError, HTTPException, ValueError):
            pass
        raise ApiError(
            502, "provider_unavailable", "OpenWeather did not return weather data. Try again shortly."
        )

    def search(self, city):
        def load():
            payload = self.upstream("/geo/1.0/direct", {"q": city, "limit": 5})
            if not isinstance(payload, list):
                raise invalid_provider_data()
            cities = []
            for item in payload[:5]:
                if not isinstance(item, dict) or not all(
                    isinstance(item.get(field), str) for field in ("name", "country")
                ):
                    raise invalid_provider_data()
                try:
                    lat = coordinate(item.get("lat"), -90, 90)
                    lon = coordinate(item.get("lon"), -180, 180)
                except ValueError:
                    raise invalid_provider_data() from None
                location = {"name": item["name"], "country": item["country"], "lat": lat, "lon": lon}
                if isinstance(item.get("state"), str) and item["state"]:
                    location["state"] = item["state"]
                cities.append(location)
            return {"cities": cities}

        return self.cached(("search", city.casefold()), load)[0]

    def weather(self, lat, lon, units):
        def load():
            params = {"lat": lat, "lon": lon, "units": units}
            current = self.upstream("/data/2.5/weather", params)
            forecast = self.upstream("/data/2.5/forecast", params)
            if not isinstance(current, dict) or not isinstance(current.get("main"), dict):
                raise invalid_provider_data()
            if not isinstance(forecast, dict) or not isinstance(forecast.get("list"), list):
                raise invalid_provider_data()
            return {
                "current": current,
                "forecast": forecast,
                "fetchedAt": datetime.now(timezone.utc).isoformat(),
            }

        data, hit = self.cached(("weather", lat, lon, units), load)
        return {**data, "cached": hit}


def invalid_provider_data():
    return ApiError(502, "invalid_provider_data", "OpenWeather returned an unexpected response.")


def coordinate(value, minimum, maximum):
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        raise ValueError("Invalid coordinate") from None
    if not math.isfinite(number) or not minimum <= number <= maximum:
        raise ValueError("Invalid coordinate")
    return number


def param(params, key, default=""):
    values = params.get(key, [default])
    if len(values) != 1:
        raise ApiError(400, "invalid_query", "Specify each query parameter once.")
    return values[0]


class WeatherHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        # Request lines may include user input. Keep them out of server logs.
        pass

    def do_GET(self):
        self.route()

    def do_HEAD(self):
        self.route()

    def route(self):
        try:
            target = urlsplit(self.path)
            if target.path == "/healthz":
                self.send_json(200, {"status": "ok"})
            elif target.path == "/api/config":
                self.send_json(200, {"configured": bool(self.server.weather.api_key)})
            elif target.path in ("/api/search", "/api/weather"):
                if self.command == "HEAD":
                    raise ApiError(405, "method_not_allowed", "Use GET for weather requests.")
                self.send_json(200, self.weather_response(target))
            elif target.path in STATIC:
                filename, content_type = STATIC[target.path]
                try:
                    body = (PUBLIC / filename).read_bytes()
                except FileNotFoundError:
                    raise ApiError(404, "not_found", "Page not found.") from None
                self.respond(200, content_type, body)
            else:
                raise ApiError(404, "not_found", "Page not found.")
        except ApiError as error:
            self.send_json(error.status, {"error": {"code": error.code, "message": error.message}})
        except ValueError:
            self.send_json(400, {"error": {"code": "invalid_query", "message": "Invalid request."}})
        except (BrokenPipeError, ConnectionResetError):
            pass

    def weather_response(self, target):
        params = parse_qs(target.query, keep_blank_values=True, max_num_fields=8)
        if target.path == "/api/search":
            city = param(params, "q").strip()
            if not 1 <= len(city) <= 100 or any(ord(char) < 32 or ord(char) == 127 for char in city):
                raise ApiError(400, "invalid_city", "Enter a city name between 1 and 100 characters.")
            return self.server.weather.search(city)
        units = param(params, "units", "metric")
        if units not in ("metric", "imperial"):
            raise ApiError(400, "invalid_units", "Choose metric or imperial units.")
        try:
            lat = coordinate(param(params, "lat"), -90, 90)
            lon = coordinate(param(params, "lon"), -180, 180)
        except ValueError:
            raise ApiError(400, "invalid_coordinates", "Choose a valid location.") from None
        return self.server.weather.weather(lat, lon, units)

    def send_json(self, status, payload):
        self.respond(status, "application/json; charset=utf-8", json.dumps(payload).encode())

    def respond(self, status, content_type, body):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'none'; script-src 'self'; "
                         "style-src 'self'; img-src 'self' data: https://home.openweathermap.org; "
                         "connect-src 'self'; "
                         "base-uri 'none'; form-action 'self'; frame-ancestors 'none'")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)


def main():
    host = os.environ.get("BIND", "127.0.0.1")
    port = int(os.environ.get("PORT", "8766"))
    with ThreadingHTTPServer((host, port), WeatherHandler) as server:
        server.weather = WeatherService(os.environ.get("OPENWEATHER_API_KEY", "").strip())
        print(f"Weather app listening on {host}:{port}", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    main()
