"""Bounded read retries, no automatic mutation retries or credential redirects."""
import json
import time
import urllib.error
import urllib.request


class ProviderError(RuntimeError):
    def __init__(self, status):
        self.status = status
        super().__init__("Provider request failed (HTTP " + str(status) + ")")


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def request_json(method, url, data=None, token=None, *, deadline=None):
    headers = {"Accept": "application/json", "User-Agent": "LumaLab-release"}
    if token:
        headers["Authorization"] = "Bearer " + token
    payload = None if data is None else json.dumps(data).encode()
    if payload is not None:
        headers["Content-Type"] = "application/json"
    opener = urllib.request.build_opener(NoRedirect)
    for attempt in range(4 if method == "GET" else 1):
        remaining = 30 if deadline is None else deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("Provider deadline exceeded")
        try:
            request = urllib.request.Request(url, data=payload, headers=headers, method=method)
            with opener.open(request, timeout=min(30, remaining)) as response:
                return json.load(response)
        except urllib.error.HTTPError as error:
            # Authentication, quotas (other than request rate), and all mutations stop immediately.
            if method != "GET" or error.code not in (429, 500, 502, 503, 504) or attempt == 3:
                raise ProviderError(error.code) from None
            delay = error.headers.get("Retry-After", "")
            if delay.isdigit() and int(delay) > 60:
                raise ProviderError(error.code) from None
            pause = int(delay) if delay.isdigit() else 2 ** (attempt + 1)
            if deadline is not None and time.monotonic() + pause >= deadline:
                raise TimeoutError("Provider deadline exceeded") from None
            time.sleep(pause)
        except (urllib.error.URLError, TimeoutError, OSError):
            if method != "GET" or attempt == 3:
                raise TimeoutError("Provider transport failed") from None
            pause = 2 ** (attempt + 1)
            if deadline is not None and time.monotonic() + pause >= deadline:
                raise TimeoutError("Provider deadline exceeded") from None
            time.sleep(pause)
