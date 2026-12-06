"""Server-side OAuth callback settings. No routes are registered here."""
import os
from urllib.parse import urlsplit


def get_callback_uri(provider: str) -> str:
    keys = {'google': 'GOOGLE_REDIRECT_URI', 'kakao': 'KAKAO_REDIRECT_URI'}
    key = keys[provider]
    uri = os.environ.get(key, '').strip()
    parts = urlsplit(uri)
    if (parts.scheme != 'https' or not parts.hostname or parts.username or parts.password
            or parts.path != f'/api/auth/{provider}/callback' or parts.query or parts.fragment):
        raise ValueError(f'Set {key} to the exact HTTPS callback URI registered with the provider.')
    return uri
