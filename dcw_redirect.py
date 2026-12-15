import hashlib
import re
from urllib.parse import urlsplit


APP_SCHEME = "com.jaewoo.dcw"

STATE_PATTERN = re.compile(r"[0-9a-f]{64}")


def valid_state(state):
    return (
        isinstance(state, str)
        and STATE_PATTERN.fullmatch(state) is not None
    )


def return_uri(base_url, state, provider="kakao"):

    if not isinstance(base_url, str):
        raise ValueError("Invalid server URL")

    parts = urlsplit(base_url)

    if (
        parts.scheme != "https"
        or not parts.hostname
        or parts.username is not None
        or parts.password is not None
        or parts.query
        or parts.fragment
    ):
        raise ValueError("Invalid HTTPS configuration")

    if not valid_state(state) or provider not in ("kakao", "google"):
        raise ValueError("Invalid OAuth state")

    marker = hashlib.sha256(
        ("dcw-" + provider + "-return:" + state).encode("ascii")
    ).hexdigest()

    return (
        APP_SCHEME
        + ":/oauth/" + provider + "/"
        + marker
    )


def verify_return_uri(base_url, state, received_uri, provider="kakao"):

    if not isinstance(received_uri, str):
        return False

    try:
        expected = return_uri(base_url, state, provider)
    except ValueError:
        return False

    return received_uri == expected
