"""Gives Antigravity a task through standard input, so it isn't on the command line where other programs may see it.

    python adapters/ask_agy.py [arguments for agy]

Prints only the answer. Uses the documented --input-format stream-json."""
import json
from pathlib import Path
import subprocess
import sys


def answer(lines):
    """The last result in the program's stream of events."""
    result = {}
    for line in lines:
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict) and event.get("event") == "result":
            result = event.get("result") or {}
    return result


def main():
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from core import config
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    found = config.program("agy")
    if not found:
        sys.exit("The program agy was not found")
    task = sys.stdin.buffer.read().decode("utf-8", "replace")
    message = json.dumps(dict(event="user", message=dict(content=task))) + "\n"
    done = subprocess.run([found, *sys.argv[1:], "--input-format", "stream-json", "--output-format", "stream-json"],
                          input=message.encode(), stdout=subprocess.PIPE, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    result = answer(done.stdout.decode("utf-8", "replace").splitlines())
    if done.returncode or result.get("status") != "SUCCESS":
        sys.exit(str(result.get("error") or "Antigravity gave no answer")[:500])
    print(result.get("response") or "")


if __name__ == "__main__":
    main()
