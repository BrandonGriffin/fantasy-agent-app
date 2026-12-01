"""`uv run serve-app`: the API and the built web app together on one port.

Listens on localhost only. To reach it from a phone, `tailscale serve` forwards your tailnet's
HTTPS address to this port, so nothing is opened on your home network. See docs/phone-access.md.
"""

import uvicorn

HOST = "127.0.0.1"
PORT = 8000


def main() -> None:
    uvicorn.run("fantasy_api.main:create_app", factory=True, host=HOST, port=PORT)
