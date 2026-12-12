import io
import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

from routing_feeds import fetch, headers_quota


class RoutingFeedTests(unittest.TestCase):
    def setUp(self):
        self.profile = {
            "base_url": "https://openrouter.ai/api/v1",
            "models": ["a", "b", "c", "d", "e"],
            "api_key": "***",
        }

    def test_directory_and_budget_only_on_approved_origins(self):
        with patch("routing_feeds._get") as getter:
            for source, url in [
                ("openrouter", "https://openrouter.ai.evil.invalid/api/v1"),
                ("openrouter", "https://openrouter.ai:8443/api/v1"),
                ("openrouter", "https://openrouter.ai/api/v1/other"),
                ("deepseek", "https://else.invalid/v1"),
                ("deepseek", "https://api.deepseek.com@localhost/v1"),
                ("compatible", "http://else.invalid/v1"),
                ("compatible", "https://cloud.invalid/v1?destination=other"),
            ]:
                with self.assertRaises(ValueError):
                    fetch(dict(self.profile, base_url=url), source)
            getter.assert_not_called()

    def test_openrouter_uncapped_and_capped(self):
        catalog = {
            "data": [
                {"id": "a", "pricing": {"prompt": "0.0000015", "completion": 0.000002}},
                {"id": "b", "pricing": {"prompt": "0", "completion": 0}},
                {"id": "c", "pricing": {"prompt": -1, "completion": -1}},
                {"id": "d", "pricing": {"prompt": 0, "completion": 0, "request": 0.1}},
                {"id": "e", "pricing": {"prompt": "nan", "completion": 1}},
                {"id": "unknown", "pricing": {"prompt": 1, "completion": 1}},
            ]
        }
        for info, expected in [
            ({"limit_remaining": None}, None),
            ({"limit_remaining": 4, "effective_budget": {"remaining_usd": "0.25"}}, 0.25),
            ({"limit_remaining": -1}, 0),
        ]:
            with patch("routing_feeds._get", side_effect=[catalog, {"data": info}]) as getter:
                result = fetch(self.profile, "openrouter")
                self.assertEqual(getter.call_args_list[0].args, ("https://openrouter.ai/api/v1/models",))
                self.assertEqual(getter.call_args_list[1].args[0], "https://openrouter.ai/api/v1/key")
                self.assertEqual(
                    result["prices"], {"a": {"input": 1.5, "output": 2}, "b": {"input": 0, "output": 0}}
                )
                self.assertEqual(result.get("remaining_money"), expected)
                self.assertNotIn("quota_failed", result)
        for failure in (ValueError(), {}, {"data": {"limit_remaining": "not a number"}}):
            with patch("routing_feeds._get", side_effect=[catalog, failure]):
                result = fetch(self.profile, "openrouter")
                self.assertTrue(result["quota_failed"])
                self.assertIn("a", result["prices"])

    def test_deepseek_currency_and_unavailable(self):
        profile = dict(self.profile, base_url="https://api.deepseek.com/v1")
        payload = {
            "balance_infos": [
                {"currency": "CNY", "total_balance": "0.00"},
                {"currency": "USD", "total_balance": "1.25"},
            ]
        }
        with patch("routing_feeds._get", return_value=payload) as getter:
            result = fetch(profile, "deepseek")
            self.assertEqual(getter.call_args.args[0], "https://api.deepseek.com/user/balance")
            self.assertEqual(result["currency"], "USD")
            self.assertEqual(result["remaining_money"], 1.25)
            payload["is_available"] = False
            self.assertEqual(fetch(profile, "deepseek")["remaining_money"], 0)
            payload["balance_infos"][0]["total_balance"] = "12"
            with self.assertRaises(ValueError):
                fetch(profile, "deepseek")

    @patch("routing_feeds.time.time", return_value=1000)
    def test_rate_headers(self, _):
        headers = {"X-RateLimit-Remaining-Tokens": "24", "x-ratelimit-reset-tokens": "6m0s"}
        self.assertEqual(headers_quota(headers), {"remaining_tokens": 24, "reset_at": 1360})
        headers.update(
            {"x-ratelimit-remaining-project-tokens": "0", "x-ratelimit-reset-project-tokens": "1s500ms"}
        )
        self.assertEqual(headers_quota(headers), {"remaining_tokens": 0, "reset_at": 1001.5})
        self.assertEqual(headers_quota({"x-ratelimit-remaining-tokens": "-1"}), {})
        self.assertEqual(
            headers_quota({"x-ratelimit-remaining-tokens": "31", "x-ratelimit-reset-tokens": "unknown"}),
            {"remaining_tokens": 31},
        )

    def test_compatible_and_no_redirect(self):
        paths = []

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_GET(self):
                paths.append(self.path)
                if self.path == "/v1/models":
                    self.send_response(200)
                    self.end_headers()
                    self.wfile.write(
                        json.dumps(
                            {
                                "currency": "CNY",
                                "data": [
                                    {"id": "a", "pricing": {"input_per_million": 0.2, "output_per_million": 2}}
                                ],
                            }
                        ).encode()
                    )
                else:
                    self.send_response(302)
                    self.send_header("Location", "/third-party")
                    self.end_headers()

        with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                url = f"http://127.0.0.1:{server.server_port}"
                result = fetch(dict(self.profile, base_url=url + "/v1"), "compatible")
                self.assertEqual(result["prices"]["a"], {"input": 0.2, "output": 2})
                self.assertEqual(result["currency"], "CNY")
                with self.assertRaisesRegex(ValueError, "HTTP 302"):
                    fetch(dict(self.profile, base_url=url + "/redirect"), "compatible")
                self.assertEqual(paths, ["/v1/models", "/redirect/models"])
            finally:
                server.shutdown()
                thread.join()

    def test_size_limit_and_safe_errors(self):
        for body in (b"raw-provider-message", b"x" * (256 * 1024 + 1)):
            stream = io.BytesIO(body)
            stream.status = 200
            with patch("routing_feeds.build_opener") as opener:
                opener.return_value.open.return_value = stream
                with self.assertRaises(ValueError) as error:
                    fetch(dict(self.profile, base_url="https://api.deepseek.com/v1"), "deepseek")
                self.assertNotIn("raw-provider-message", str(error.exception))
                self.assertNotIn(self.profile["api_key"], str(error.exception))
