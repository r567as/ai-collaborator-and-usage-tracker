"""Example notifier for services that take {"text": "..."}, such as Slack incoming webhooks.

Copy it to local/notifiers/ and change body() for another service (docs/NOTIFICATIONS.md).
The address comes from local/.env and is never printed."""
import json
import os
import sys
import urllib.error
import urllib.request

ADDRESS = "SLACK_WEBHOOK_URL"


def body(notice):
    return {"text": f"{notice['text']}\n{notice['url']}".strip()}


class Stay(urllib.request.HTTPRedirectHandler):
    """An address that sends elsewhere is wrong. Following it could look like success."""
    def redirect_request(self, *args):
        return None


def main():
    url = os.environ.get(ADDRESS, "")
    if not url.startswith("https://"):
        sys.exit(f"{ADDRESS} is missing. It belongs in local/.env, and its name in this channel's env list")
    notice = json.loads(sys.stdin.buffer.read().decode("utf8"))
    request = urllib.request.Request(url, json.dumps(body(notice)).encode("utf8"), {"Content-Type": "application/json"})
    try:
        with urllib.request.build_opener(Stay).open(request, timeout=15) as reply:
            reply.read(2000)  # Some services answer 200 with an error inside. Check that here if yours does.
    except urllib.error.HTTPError as exc:
        sys.exit(f"The service answered HTTP {exc.code}")
    except OSError as exc:
        sys.exit(f"The service could not be reached: {type(exc).__name__}")


if __name__ == "__main__":
    main()
