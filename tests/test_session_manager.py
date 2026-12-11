import unittest
from unittest.mock import patch

from src.config import HLTV_MVP_EVENTS_URL
from src.utils.session_manager import (
    _attached_session_id,
    _page_is_verified,
    get_or_create_session,
)


class SessionManagerTests(unittest.TestCase):
    def setUp(self):
        self.cookies = {"cf_clearance": "test-only"}
        self.valid_state = {
            "title": "CS2 events | HLTV.org",
            "url": HLTV_MVP_EVENTS_URL,
            "readyState": "complete",
            "text": "Events " * 30,
            "hasContent": True,
            "hasRequiredContent": True,
        }

    def test_accepts_rendered_target_page_with_clearance(self):
        self.assertTrue(
            _page_is_verified(
                self.valid_state, self.cookies, HLTV_MVP_EVENTS_URL
            )
        )

    def test_rejects_challenge_even_when_clearance_cookie_exists(self):
        state = dict(
            self.valid_state,
            title="Just a moment...",
            text="Enable JavaScript and cookies to continue",
        )
        self.assertFalse(
            _page_is_verified(state, self.cookies, HLTV_MVP_EVENTS_URL)
        )

    def test_rejects_stats_page_without_event_rows(self):
        state = dict(self.valid_state, hasRequiredContent=False)
        self.assertFalse(
            _page_is_verified(state, self.cookies, HLTV_MVP_EVENTS_URL)
        )

    def test_extracts_session_id_from_cdp_result(self):
        response = {"id": 3, "result": {"sessionId": "session-123"}}
        self.assertEqual(_attached_session_id(response), "session-123")

    def test_rejects_legacy_params_session_id_location(self):
        with self.assertRaises(RuntimeError):
            _attached_session_id({"id": 3, "params": {"sessionId": "wrong"}})

    def test_forced_session_refresh_forwards_target_url(self):
        expected = {"user_agent": "UA", "cookies": self.cookies}
        with patch(
            "src.utils.session_manager.acquire_cf_session", return_value=expected
        ) as acquire:
            result = get_or_create_session(
                force=True, target_url=HLTV_MVP_EVENTS_URL
            )

        self.assertEqual(result, expected)
        acquire.assert_called_once_with(target_url=HLTV_MVP_EVENTS_URL)


if __name__ == "__main__":
    unittest.main()
