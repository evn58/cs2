import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from curl_cffi import BrowserType

from src.config import BROWSER_IMPERSONATE, HLTV_MVP_EVENTS_URL
from src.utils.client import CloudflareChallengeError, StealthHLTVClient


class StealthHLTVClientTests(unittest.TestCase):
    def setUp(self):
        self.client = StealthHLTVClient(
            auto_auth=False,
            min_delay=0,
            max_delay=0,
            max_retries=1,
        )

    def tearDown(self):
        self.client.close()

    def test_browser_profile_is_supported_by_installed_curl_cffi(self):
        supported = {item.value for item in BrowserType}
        self.assertIn(BROWSER_IMPERSONATE, supported)

    def test_headers_use_captured_ua_without_conflicting_client_hints(self):
        user_agent = (
            "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36"
        )
        self.client.user_agent = user_agent

        headers = self.client.build_headers(referer="https://www.hltv.org/results")

        self.assertEqual(headers["User-Agent"], user_agent)
        self.assertEqual(headers["Referer"], "https://www.hltv.org/results")
        self.assertFalse(
            [name for name in headers if name.lower().startswith("sec-ch-ua")]
        )

    def test_get_disables_curl_cffi_default_browser_headers(self):
        response = Mock(status_code=200, text="<html><body>OK</body></html>")
        session = Mock()
        session.get.return_value = response
        self.client._session.close()
        self.client._session = session

        result = self.client.get(HLTV_MVP_EVENTS_URL)

        self.assertEqual(result, response.text)
        request = session.get.call_args.kwargs
        self.assertIs(request["default_headers"], False)
        self.assertFalse(
            [
                name
                for name in request["headers"]
                if name.lower().startswith("sec-ch-ua")
            ]
        )

    def test_single_attempt_does_not_start_an_unused_cdp_refresh(self):
        response = Mock(status_code=403, text="<title>Just a moment...</title>")
        session = Mock()
        session.get.return_value = response
        self.client._session.close()
        self.client._session = session
        self.client.auto_auth = True

        with patch.object(self.client, "_init_session") as refresh:
            with self.assertRaises(CloudflareChallengeError):
                self.client.get(HLTV_MVP_EVENTS_URL)

        refresh.assert_not_called()

    def test_challenge_with_cache_path_falls_back_to_cdp_fetch(self):
        response = Mock(status_code=403, text="<title>Just a moment...</title>")
        session = Mock()
        session.get.return_value = response
        self.client._session.close()
        self.client._session = session

        cache_path = Path("/nonexistent/match_2367336.html")
        with patch(
            "src.utils.client.fetch_page_html", return_value="<html>real</html>"
        ) as fetch:
            result = self.client.get(
                "https://www.hltv.org/matches/2367336/x", cache_path=cache_path
            )

        self.assertEqual(result, "<html>real</html>")
        fetch.assert_called_once_with(
            url="https://www.hltv.org/matches/2367336/x",
            cache_path=cache_path,
            referer=None,
        )

    def test_forced_refresh_does_not_hide_cdp_failures(self):
        with patch(
            "src.utils.client.get_or_create_session",
            side_effect=RuntimeError("CDP failed"),
        ):
            with self.assertRaisesRegex(RuntimeError, "CDP failed"):
                self.client._init_session(force=True, target_url=HLTV_MVP_EVENTS_URL)

    def test_forced_refresh_validates_the_challenged_url(self):
        session_data = {
            "user_agent": "Captured Chrome UA",
            "cookies": {"cf_clearance": "test-only"},
        }
        with patch(
            "src.utils.client.get_or_create_session", return_value=session_data
        ) as get_session:
            self.client._init_session(force=True, target_url=HLTV_MVP_EVENTS_URL)

        get_session.assert_called_once_with(
            force=True, target_url=HLTV_MVP_EVENTS_URL
        )
        self.assertEqual(self.client.user_agent, "Captured Chrome UA")


if __name__ == "__main__":
    unittest.main()
