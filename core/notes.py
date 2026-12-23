"""Three short notes that stand in for a long conversation.

Key facts    one task: goal, decisions, current files, rejected options, open items
Handoff card one task: where things stand right now. The newest assistant rewrites it
Memory       every task: what the user always wants. Only the user writes it"""
import json
import re

from . import config

SECTIONS = ("Goal", "Decisions", "Files", "Rejected", "Open")
LIMITS = {"card": 3200, "facts": 2000, "memory": 2000}
RULE = """After your answer, write the notes for whoever continues. They replace the older conversation, so leave out nothing that is still needed.

As the very last lines, a handoff card. It replaces the old one completely:
<handoff-CODE>Where things stand and which files matter | What was checked and what wasn't | What is blocked and the next step</handoff-CODE>
Usually under 200 words. Don't present a suggestion as done.

Only if something lasting changed, put the complete key facts before the card, with all five headings:
<facts-CODE>
## Goal
## Decisions
## Files
## Rejected
## Open
</facts-CODE>
One line per point, at most 2,000 characters in all. "Decisions" holds only what the user decided, in their own words with the date. Only the user can change those. Keep rejected options with the reason. Remove open items once they are solved.

Write the notes in the language of the task. Never put keys, private data or permissions in them. Don't mention them in your answer."""


def rule(code):
    """The code is new for each request, so an example or a quote in an answer is never taken for a note."""
    return RULE.replace("CODE", code)


def size(facts):
    return sum(len(facts[k].strip()) for k in SECTIONS)


def read_facts(text):
    """The five sections of a <facts> block, or None if it isn't complete or too long."""
    parts = re.split(r"^##[ \t]*(.+?)[ \t]*$", text, flags=re.M)
    if parts[0].strip() or tuple(parts[1::2]) != SECTIONS:
        return None
    facts = {k: v.strip() for k, v in zip(parts[1::2], parts[2::2])}
    return facts if size(facts) <= LIMITS["facts"] else None


def split(text, code):
    """Take the notes off the end of an answer. Returns (answer, card, facts)."""
    block = re.compile(rf"\s*<(handoff|facts)-{code}>((?:(?!<\1-{code}>).)*?)</\1(?:-{code})?>\s*$", re.S)
    rest, found = text, {}
    for _ in range(2):
        match = block.search(rest)
        if not match or match[1] in found:
            break
        body = match[2].strip()
        value = read_facts(body) if match[1] == "facts" else body if len(body) <= LIMITS["card"] else None
        if value is None:  # Not usable as a note, so it stays in the answer where the user can see it.
            break
        found[match[1]], rest = value, rest[:match.start()].rstrip()
    if not rest:
        return text, "", None
    return rest, found.get("handoff", ""), found.get("facts")


def show_facts(facts):
    return "\n".join(f"## {k}\n{facts[k]}" for k in SECTIONS if facts.get(k))


def load(row, kind):
    """The text or the sections of a saved note."""
    if kind == "card":
        return row["body"] if row else ""
    try:
        data = json.loads(row["body"]) if row else {}
    except ValueError:  # One damaged version must not lock the user out of the others.
        data = {}
    if kind == "facts":
        return {k: str(data.get(k, "")) for k in SECTIONS}
    return dict(on=data.get("on", True) is True, text=str(data.get("text", "")))


def check(kind, value):
    """What the user typed, ready to save. Raises ValueError with a sentence for them."""
    if kind == "facts":
        if not isinstance(value, dict) or set(value) != set(SECTIONS) or not all(isinstance(x, str) for x in value.values()):
            raise ValueError("The key facts need their five sections")
        length, body = size(value), json.dumps({k: value[k].strip() for k in SECTIONS}, ensure_ascii=False)
    elif kind == "memory":
        if not isinstance(value, dict) or not isinstance(value.get("text"), str) or type(value.get("on")) is not bool:
            raise ValueError("The memory needs a text and on or off")
        length, body = len(value["text"].strip()), json.dumps(dict(on=value["on"], text=value["text"].strip()), ensure_ascii=False)
    else:
        if not isinstance(value, str):
            raise ValueError("The handoff card must be text")
        length, body = len(value.strip()), value.strip()
    if length > LIMITS[kind]:
        raise ValueError(f"Keep it under {LIMITS[kind]:,} characters")
    if any(config.redact(x) != x for x in (value.values() if kind == "facts" else [value["text"]] if kind == "memory" else [value])):
        raise ValueError("This looks like a real key. Keys don't belong in notes, because every assistant gets them")
    return body
