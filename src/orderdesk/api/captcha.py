"""The captcha in front of "Try the demo": Cloudflare Turnstile (free), checked on the server.

The browser widget gives a one-time token; we ask Cloudflare whether it is valid. Without TURNSTILE_SECRET_KEY the
captcha is off (local development); production must set it. Cloudflare's test keys allow testing both answers.
"""

import json
import logging
import urllib.parse
import urllib.request
from collections.abc import Callable

log = logging.getLogger(__name__)

VERIFY_URL = "https://challenges.cloudflare.com/turnstile/v0/siteverify"
TIMEOUT_SECONDS = 5
MAX_TOKEN_CHARS = 2048  # Cloudflare's documented maximum

CaptchaCheck = Callable[[str | None, str | None], bool]  # (token, client ip) -> passed?


def captcha_off(_token: str | None, _ip: str | None) -> bool:
    return True


def make_turnstile_check(secret: str, url: str = VERIFY_URL) -> CaptchaCheck:
    def check(token: str | None, ip: str | None) -> bool:
        if not token or len(token) > MAX_TOKEN_CHARS:
            return False
        fields = {"secret": secret, "response": token}
        if ip:
            fields["remoteip"] = ip
        request = urllib.request.Request(url, data=urllib.parse.urlencode(fields).encode(), method="POST")
        try:
            with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:  # noqa: S310 - fixed https URL
                answer = json.load(response)
        except (OSError, ValueError) as error:
            log.warning("captcha check failed: %s", type(error).__name__)
            return False  # fail closed: no sandbox without a confirmed captcha
        return answer.get("success") is True

    return check


def make_captcha_check(secret: str | None) -> CaptchaCheck:
    if secret is None:
        log.warning("TURNSTILE_SECRET_KEY is not set: the captcha is OFF (local development only)")
        return captcha_off
    return make_turnstile_check(secret)
