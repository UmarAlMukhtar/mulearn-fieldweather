"""HTTP regressions for the weather proxy, with a simulated provider."""

import io
import json
import threading
import unittest
from datetime import datetime
from http.client import HTTPConnection, IncompleteRead
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlencode, urlsplit

from server import ThreadingHTTPServer, WeatherHandler, WeatherService


# These values are synthetic. The tests do not contact OpenWeather.
TEST_KEY = "synthetic-test-key"
CITY = {"name": "Riverside", "state": "Example", "country": "US", "lat": 43.25, "lon": -72.5}
CURRENT = {"main": {"temp": 17.5, "humidity": 68}, "weather": [{"description": "clear sky"}]}
FORECAST = {"city": {"timezone": -18000}, "list": [{"dt": 1800000000, "main": {"temp": 18.0}}]}


class WeatherHttpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.http = ThreadingHTTPServer(("127.0.0.1", 0), WeatherHandler)
        cls.thread = threading.Thread(target=cls.http.serve_forever, kwargs={"poll_interval": 0.02})
        cls.thread.start()
        cls.addClassCleanup(cls.stop_server)

    @classmethod
    def stop_server(cls):
        cls.http.shutdown()
        cls.thread.join(timeout=3)
        cls.http.server_close()

    def setUp(self):
        self.http.weather = WeatherService(TEST_KEY)
        self.patches = self.enterContext(patch("server.build_opener"))
        self.provider = self.patches.return_value.open

    def request(self, path, method="GET"):
        connection = HTTPConnection("127.0.0.1", self.http.server_port, timeout=2)
        try:
            connection.request(method, path)
            response = connection.getresponse()
            return response.status, dict(response.getheaders()), response.read()
        finally:
            connection.close()

    def json_request(self, path):
        status, _, body = self.request(path)
        self.assertNotIn(TEST_KEY.encode(), body)
        return status, json.loads(body)

    def set_provider_payloads(self, *payloads):
        self.provider.side_effect = [io.BytesIO(json.dumps(payload).encode()) for payload in payloads]

    def assert_error(self, path, status, code):
        actual_status, payload = self.json_request(path)
        self.assertEqual(actual_status, status)
        self.assertEqual(payload["error"]["code"], code)
        self.assertTrue(payload["error"]["message"])

    def test_unconfigured_live_requests_do_not_call_provider(self):
        self.http.weather = WeatherService("")
        self.assertEqual(self.json_request("/api/config"), (200, {"configured": False}))
        self.assertEqual(self.json_request("/healthz"), (200, {"status": "ok"}))
        self.assert_error("/api/search?q=Riverside", 503, "not_configured")
        self.assert_error("/api/weather?lat=43&lon=-72", 503, "not_configured")
        self.provider.assert_not_called()

    def test_input_validation_precedes_upstream_requests(self):
        cases = (
            ("/api/search?q=", "invalid_city"),
            ("/api/search?q=a&q=b", "invalid_query"),
            ("/api/search?q=a%00b", "invalid_city"),
            ("/api/search?q=" + "a" * 101, "invalid_city"),
            ("/api/weather?lat=nan&lon=0", "invalid_coordinates"),
            ("/api/weather?lat=0&lon=-Infinity", "invalid_coordinates"),
            ("/api/weather?lat=90.01&lon=0", "invalid_coordinates"),
            ("/api/weather?lat=0&lon=-180.01", "invalid_coordinates"),
            ("/api/weather?lat=0", "invalid_coordinates"),
            ("/api/weather?lat=0&lon=0&units=kelvin", "invalid_units"),
            ("/api/weather?lat=0&lon=0&units=metric&units=imperial", "invalid_query"),
        )
        for path, code in cases:
            with self.subTest(path=path):
                self.assert_error(path, 400, code)
        self.provider.assert_not_called()

    def test_search_preserves_city_query_and_filters_provider_fields(self):
        self.set_provider_payloads([{**CITY, "local_names": {"es": "Ribera"}}], [])
        user_query = "Riverside,US & district?"
        search_path = "/api/search?" + urlencode({"q": user_query})
        self.assertEqual(self.json_request(search_path), (200, {"cities": [CITY]}))
        request = self.provider.call_args.args[0]
        url = urlsplit(request.full_url)
        self.assertEqual((url.scheme, url.netloc, url.path), (
            "https", "api.openweathermap.org", "/geo/1.0/direct",
        ))
        self.assertEqual(parse_qs(url.query), {
            "q": [user_query], "limit": ["5"], "appid": [TEST_KEY],
        })
        self.assertEqual(self.json_request("/api/search?q=No+matches"), (200, {"cities": []}))

    def test_weather_fetches_both_products_and_caches_by_units(self):
        self.set_provider_payloads(CURRENT, FORECAST, CURRENT, FORECAST)
        self.assertEqual(self.json_request("/api/config"), (200, {"configured": True}))
        path = "/api/weather?lat=43.25&lon=-72.5"
        status, fresh = self.json_request(path)
        self.assertEqual(status, 200)
        self.assertEqual(fresh["current"], CURRENT)
        self.assertEqual(fresh["forecast"], FORECAST)
        self.assertFalse(fresh["cached"])
        self.assertEqual(datetime.fromisoformat(fresh["fetchedAt"]).utcoffset().total_seconds(), 0)
        self.assertEqual(self.json_request(path), (200, {**fresh, "cached": True}))
        self.assertEqual(self.provider.call_count, 2)
        status, imperial = self.json_request(path + "&units=imperial")
        self.assertEqual(status, 200)
        self.assertFalse(imperial["cached"])
        self.assertEqual(self.provider.call_count, 4)
        expected_paths = ("/data/2.5/weather", "/data/2.5/forecast") * 2
        for call, expected_path, units in zip(
            self.provider.call_args_list, expected_paths, ("metric", "metric", "imperial", "imperial")
        ):
            with self.subTest(endpoint=expected_path, units=units):
                url = urlsplit(call.args[0].full_url)
                self.assertEqual((url.scheme, url.netloc, url.path), (
                    "https", "api.openweathermap.org", expected_path,
                ))
                self.assertEqual(parse_qs(url.query), {
                    "lat": ["43.25"], "lon": ["-72.5"], "units": [units], "appid": [TEST_KEY],
                })
                self.assertEqual(call.kwargs["timeout"], 8)

    def test_provider_http_errors_do_not_expose_url_or_body(self):
        for upstream_status, expected_status, code in (
            (401, 401, "provider_auth"),
            (429, 429, "provider_limit"),
            (503, 502, "provider_unavailable"),
        ):
            with self.subTest(upstream_status=upstream_status):
                self.provider.side_effect = HTTPError(
                    "https://api.openweathermap.org/?appid=" + TEST_KEY,
                    upstream_status,
                    "Synthetic debug details: " + TEST_KEY,
                    {},
                    io.BytesIO(TEST_KEY.encode()),
                )
                self.assert_error("/api/search?q=Riverside", expected_status, code)

    def test_transport_and_payload_errors_do_not_become_cached_successes(self):
        self.provider.side_effect = IncompleteRead(b'{"main":{', 10)
        self.assert_error("/api/weather?lat=43&lon=-72", 502, "provider_unavailable")
        self.set_provider_payloads(CURRENT, {"unexpected": "shape"})
        self.assert_error("/api/weather?lat=43&lon=-72", 502, "invalid_provider_data")
        self.set_provider_payloads(CURRENT, FORECAST)
        status, result = self.json_request("/api/weather?lat=43&lon=-72")
        self.assertEqual(status, 200)
        self.assertFalse(result["cached"])

    def test_nonpublic_paths_are_inaccessible_and_responses_restrict_origins(self):
        for path in ("/.env", "/server.py", "/../server.py", "/%2e%2e/.env", "/public/index.html"):
            with self.subTest(path=path):
                self.assert_error(path, 404, "not_found")
        status, headers, body = self.request("/api/config", method="HEAD")
        self.assertEqual(status, 200)
        self.assertEqual(body, b"")
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
        self.assertIn("connect-src 'self'", headers["Content-Security-Policy"])
        self.assertIn("frame-ancestors 'none'", headers["Content-Security-Policy"])
        self.assertNotIn("Access-Control-Allow-Origin", headers)
        self.provider.assert_not_called()


if __name__ == "__main__":
    unittest.main()
