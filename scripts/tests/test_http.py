from io import BytesIO
import unittest
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError

from scripts.provider_http import ProviderError, request_json


class HttpTests(unittest.TestCase):
    def setUp(self):
        self.opener = MagicMock()
        self.patch = patch('scripts.provider_http.urllib.request.build_opener', return_value=self.opener)
        self.patch.start()
        self.addCleanup(self.patch.stop)

    def test_expired_deadline_never_sends_request(self):
        with self.assertRaises(TimeoutError):
            request_json('GET', 'https://api.render.com/v1/services', deadline=0)
        self.opener.open.assert_not_called()

    def test_auth_quota_and_mutations_are_never_retried(self):
        for method, code in [('GET', 401), ('GET', 403), ('GET', 402), ('POST', 503)]:
            self.opener.open.reset_mock()
            self.opener.open.side_effect = HTTPError('https://api.render.com', code, 'private', {}, None)
            with self.subTest(method=method, code=code), self.assertRaises(ProviderError):
                request_json(method, 'https://api.render.com/v1/services')
            self.assertEqual(self.opener.open.call_count, 1)

    def test_transient_read_is_retried_and_returns_json(self):
        response = MagicMock()
        response.__enter__.return_value = BytesIO(b'{"id":"srv-stage"}')
        self.opener.open.side_effect = [HTTPError('https://api.render.com', 503, 'private', {}, None), response]
        with patch('scripts.provider_http.time.sleep') as sleep:
            self.assertEqual(request_json('GET', 'https://api.render.com/v1/services/srv-stage'), {'id': 'srv-stage'})
        sleep.assert_called_once()
        self.assertEqual(self.opener.open.call_count, 2)

    def test_rate_limit_exceeding_retry_budget_stops(self):
        self.opener.open.side_effect = HTTPError('https://api.render.com', 429, 'private', {'Retry-After': '120'}, None)
        with patch('scripts.provider_http.time.sleep') as sleep, self.assertRaises(ProviderError):
            request_json('GET', 'https://api.render.com/v1/services')
        sleep.assert_not_called()


if __name__ == '__main__':
    unittest.main()
