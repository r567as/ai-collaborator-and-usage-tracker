"""Stands between an assistant and Playwright MCP for the shared browser. core/browsing.py puts it into the assistant's command.

It passes on only the requests in METHODS and the tools in ALLOWED, whatever the assistant's own settings say. Left out are the tools that run code, read
request headers with sign-ins in them, or upload files. The server works in a folder of its own, so it can't write into the project.

    python browser_server.py node cli.js browser.exe profile output"""
import json
import os
import subprocess
import sys
import threading
from urllib.parse import urlsplit

ALLOWED = {"browser_" + name for name in (
    "navigate", "navigate_back", "tabs", "snapshot", "find", "take_screenshot", "click", "type", "press_key", "fill_form", "select_option",
    "hover", "drag", "handle_dialog", "wait_for", "resize", "emulate_media", "console_messages", "close")}


METHODS = {"initialize", "ping", "tools/list", "tools/call", "notifications/initialized", "notifications/cancelled", "notifications/progress", "notifications/roots/list_changed"}


def refusal(message):
    """Why a request must not reach the browser, or None."""
    if message.get("method") != "tools/call":
        return None
    params = message.get("params")
    if not isinstance(params, dict) or not isinstance(params.get("name"), str) or not isinstance(params.get("arguments", {}), dict):
        return "This request isn't valid"
    if params["name"] not in ALLOWED:
        return "The hub doesn't offer this browser tool"
    given = params.get("arguments", {})
    given.pop("filename", None)  # The server names its files itself.
    if (url := given.get("url")) is not None and url != "about:blank":
        try:
            parts = urlsplit(url)
            good = parts.scheme in ("http", "https") and bool(parts.hostname) and "\\" not in url
        except (ValueError, TypeError, AttributeError):
            good = False
        if not good:
            return "Only web pages can be opened. Start the address with http:// or https://"
    return None


def narrowed(message):
    """The list of tools without those that are left out."""
    result = message.get("result")
    if isinstance(result, dict) and isinstance(result.get("tools"), list):
        result["tools"] = [t for t in result["tools"] if isinstance(t, dict) and t.get("name") in ALLOWED]
        for tool in result["tools"]:
            fields = (tool.get("inputSchema") or {}).get("properties")
            if isinstance(fields, dict):
                fields.pop("filename", None)
    return message


def main(node, cli, browser, profile, output):
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("PLAYWRIGHT_MCP_")}  # They could undo the options below.
    args = [node, cli, "--browser", "chrome", "--executable-path", browser, "--user-data-dir", profile, "--headless",
            "--output-dir", output, "--ignore-roots", "--no-webmcp"]
    server = subprocess.Popen(args, cwd=output, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    writing = threading.Lock()

    def answer(message):
        with writing:
            sys.stdout.buffer.write(json.dumps(message).encode() + b"\n")
            sys.stdout.buffer.flush()

    def back():
        for line in server.stdout:
            try:
                message = json.loads(line)
            except ValueError:
                continue
            answer(narrowed(message) if isinstance(message, dict) else message)
        os._exit(server.wait())  # The assistant learns at once that the browser is gone.

    threading.Thread(target=back, daemon=True).start()
    try:
        for line in sys.stdin.buffer:
            try:
                message = json.loads(line)
            except ValueError:
                continue
            if not isinstance(message, dict):  # A batch could hide a call.
                continue
            if "method" in message and not (isinstance(message["method"], str) and message["method"] in METHODS):
                if "id" in message:
                    answer(dict(jsonrpc="2.0", id=message["id"], error=dict(code=-32601, message="Not available here")))
                continue
            if why := refusal(message):
                if "id" in message:
                    answer(dict(jsonrpc="2.0", id=message["id"], result=dict(isError=True, content=[dict(type="text", text=why)])))
                continue
            server.stdin.write(json.dumps(message).encode() + b"\n")
            server.stdin.flush()
        server.stdin.close()  # The server closes the browser, which saves the sign-ins.
        server.wait(15)
    except (OSError, subprocess.SubprocessError):
        pass
    finally:
        server.kill()


if __name__ == "__main__":
    main(*sys.argv[1:])
