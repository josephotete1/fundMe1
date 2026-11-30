"""Read-only readiness probe used by native CI."""
import sys
import time
import urllib.error
import urllib.request

# The emulator tests can start as soon as the first successful readiness response arrives.
for attempt in range(60):
    try:
        with urllib.request.urlopen(sys.argv[1], timeout=2) as response:
            if response.status == 200:
                break
    except (urllib.error.URLError, TimeoutError):
        pass
    time.sleep(1)
else:
    raise SystemExit('The isolated test API did not become ready.')
