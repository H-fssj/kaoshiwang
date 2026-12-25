"""Container health check.

The X-Forwarded-Proto header makes the check work even if
SECURE_SSL_REDIRECT is enabled for a public deployment.
"""

import sys
import urllib.request

request = urllib.request.Request(
    "http://127.0.0.1:8000/healthz/",
    headers={"X-Forwarded-Proto": "https"},
)
try:
    with urllib.request.urlopen(request, timeout=5) as response:
        sys.exit(0 if response.status == 200 else 1)
except Exception:
    sys.exit(1)
