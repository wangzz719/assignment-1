"""Normalize srt proxy addresses inside the OS sandbox, then exec the tool."""

from __future__ import annotations

import os
import sys
from urllib.parse import urlsplit


def main() -> None:
    # Seatbelt deliberately blocks the host resolver. Numeric loopback avoids
    # resolving srt's default "localhost" proxy address, retaining proxy auth.
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
        value = os.environ.get(name)
        if value and urlsplit(value).hostname == "localhost":
            os.environ[name] = value.replace("@localhost:", "@127.0.0.1:").replace(
                "://localhost:", "://127.0.0.1:"
            )
    os.environ["NO_PROXY"] = os.environ["no_proxy"] = ""
    os.execvpe(sys.argv[1], sys.argv[1:], os.environ)


if __name__ == "__main__":
    main()
