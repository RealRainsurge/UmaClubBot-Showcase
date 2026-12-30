"""Exit nonzero unless the hosted bot reports that it is ready."""

import json
import os
import sys
from urllib.request import urlopen


port = int(os.environ.get("PORT") or os.environ.get("UMACLUB_HEALTH_PORT", 8080))
url = f"http://127.0.0.1:{port}/health/ready"

try:
    with urlopen(url, timeout=3) as response:
        payload = json.loads(response.read().decode("utf-8"))
        if response.status == 200 and payload.get("status") == "ready":
            raise SystemExit(0)
except Exception as error:
    print(f"Health check failed: {type(error).__name__}", file=sys.stderr)

raise SystemExit(1)
