"""Stands in for an AI program in the tests. It follows the test question and nothing else."""
import json
import os
from pathlib import Path
import re
import sys
import time

mode = sys.argv[1]
text = sys.argv[2] if len(sys.argv) > 2 and sys.argv[2] != "-" else sys.stdin.buffer.read().decode("utf8")
parts = re.findall(r"Part [AB]: (\w+)", text)
name = re.search(r"file named (\S+)", text)
if mode == "echo":  # A script that only repeats the question must not pass.
    print(text)
elif mode == "fail":
    print("bad key sk-" + "a" * 30, file=sys.stderr)
    sys.exit(3)
elif mode == "slow":
    time.sleep(60)
elif mode == "empty":
    pass
elif parts:
    code = "-".join(parts)
    if name and mode in ("edit", "leaky"):
        Path(name[1]).write_text(code, "utf8")
    print(json.dumps({"result": {"text": code}}) if mode == "json" else code)
elif "single word READY" in text:
    print("STOP both change a.txt" if "OVERLAP" in text else "READY")
elif "single word COMPLETE" in text:
    print("COMPLETE all done" if text.count("STEP-DONE") > 1 else "CONTINUE next step")
elif "This task is done step by step" in text:
    print("STEP-DONE")
elif mode == "args":
    print(json.dumps(sys.argv[3:]))
elif mode == "worker":
    Path("shared.txt").write_text("by " + os.environ["WORKER"], "utf8")
    Path(os.environ["WORKER"] + ".txt").write_text("new", "utf8")
    Path("gone.txt").unlink(missing_ok=True)
    Path(".env").write_text("made here", "utf8")
    print("Changed files")
elif mode == "notes":
    print("The answer" + (" card-seen" if "CARD-ONE" in text else "") + (" old-talk" if "LONG-OLD" in text else "") + (" memory-seen" if "MEMORY-ONE" in text else ""))
    print("LONG-OLD" if "CARD-ONE" not in text else "")
    code = re.search(r"<handoff-(\w+)>", text)[1]
    print(f"<facts-{code}>\n## Goal\nShip it\n## Decisions\n## Files\n## Rejected\n## Open\n</facts-{code}>\n<handoff-{code}>CARD-ONE | next: test</handoff-{code}>")
elif "Start your reply with the single word APPROVED" in text:
    print("APPROVED" if "FIXED" in text or mode == "yes" else "CHANGES\n- say FIXED")
elif "Fix what the review found" in text:
    print("FIXED answer")
elif mode == "edit":
    Path("made.txt").write_text("hello", "utf8")
    print("Changed made.txt")
else:
    print(f"\x1b[32manswer\x1b[0m from {mode} 你好 " + ("saw-history" if "Conversation so far" in text else "fresh"))
