"""Enable the program's or provider's own network tools for a task."""
import json
from pathlib import Path
from urllib.parse import urlsplit


def command(tool, args, access):
    """Work on the expanded options before the task text is inserted."""
    if tool not in ("codex", "claude", "agy"):
        return args
    flags = [arg.partition("=")[0].lower() for arg in args]
    if tool == "codex" and args[1:2] == ["exec"]:
        extra = []
        if not {"--search", "--offline", "--oss"}.intersection(flags) and not any("web_search" in x for x in args[2:]):
            extra += ["-c", 'web_search="live"']
        if access == "edit" and "--offline" not in flags and not any("network_access" in x for x in args):
            extra += ["-c", "sandbox_workspace_write.network_access=true"]
        return [*args[:2], *extra, *args[2:]]
    if tool == "claude" and ("-p" in args or "--print" in args):
        # Keep the file tools as configured, including the read-only preset.
        args = args.copy()
        for flag in ("--tools", "--allowedtools", "--allowed-tools"):
            if flag not in flags:
                continue
            i = flags.index(flag)
            field, sep, value = args[i].partition("=")
            if not sep:
                i += 1
                if i == len(args) or args[i].startswith(("-", "{")):
                    return args
                value = args[i]
            if value == "default" and flag == "--tools":
                continue
            names = value.split(",") if value else []
            names.extend(name for name in ("WebSearch", "WebFetch") if name not in names)
            args[i] = (field+sep if sep else "") + ",".join(names)
        if not {"--allowedtools", "--allowed-tools"}.intersection(flags):
            args[1:1] = ["--allowedTools", "WebSearch,WebFetch"]
        return args
    if tool == "agy":
        # Only merge inline settings. A file path belongs to the user's installation.
        settings = {}
        if "--settings" in flags:
            i = flags.index("--settings")
            _, sep, value = args[i].partition("=")
            i += int(not sep)
            try:
                settings = json.loads(value if sep else args[i])
            except (IndexError, ValueError):
                return args
        if not isinstance(settings, dict):
            return args
        permissions = settings.setdefault("permissions", {})
        if not isinstance(permissions, dict):
            return args
        allow = permissions.setdefault("allow", [])
        deny = permissions.get("deny", [])
        if not isinstance(allow, list) or not isinstance(deny, list):
            return args
        # The original read-only preset blocked navigation as well as file downloads.
        if deny == ["write_file(*)", "command(*)", "mcp(*)", "execute_url(*)", "download_url(*)"]:
            deny.remove("execute_url(*)")
        grants = ["read_url(*)", "execute_url(*)"]
        if access == "edit":
            grants.append("download_url(*)")
        allow.extend(rule for rule in grants if rule not in allow and rule not in deny)
        value = json.dumps(settings)
        if "--settings" in flags:
            return [*args[:i], ("--settings=" if sep else "") + value, *args[i+1:]]
        # The Python adapter must keep the script name before any agy options.
        pos = 1 if Path(args[0]).stem.lower() == "agy" else 2
        return [*args[:pos], "--settings", value, *args[pos:]]
    return args


def api_options(member, model):
    """Opt in where a provider has a native search field. Never switch models or endpoints."""
    host = urlsplit(member["base_url"]).hostname
    messages = member["style"] == "anthropic-messages"
    if host == "api.deepseek.com" and model in ("deepseek-flash", "deepseek-v4-flash", "deepseek-v4-flash-vision-exp"):
        return {"tools": [dict(type=name, name=name) if messages else dict(type=name)
                          for name in ("deepseek_web_search", "deepseek_read_url")]}
    if messages:
        if host == "api.anthropic.com":
            return {"tools": [{"type": "web_search_20250305", "name": "web_search"},
                              {"type": "web_fetch_20250910", "name": "web_fetch"}]}
        return {}
    if host == "api.openai.com" and "-search-" in model:
        return {"web_search_options": {}}
    if host == "openrouter.ai":
        return {"tools": [{"type": "openrouter:web_search"}]}
    if host in ("dashscope.aliyuncs.com", "dashscope-intl.aliyuncs.com", "dashscope-us.aliyuncs.com") and model.startswith("qwen"):
        return {"enable_search": True}
    return {}


def unsupported(code, detail, options):
    """Only retry an explicit validation rejection of a web option we added."""
    if not options or code not in (400, 422):
        return False
    detail = detail.lower()
    fields = [*options, *(item["type"] for item in options.get("tools", []))]
    return any(field in detail for field in fields) and any(reason in detail for reason in (
        "unsupported", "not supported", "does not support", "unknown parameter", "unknown field",
        "unrecognized request argument", "extra inputs are not permitted", "不支持"))


def sources(message):
    """Some services return every source URL outside the answer text."""
    urls = {}
    items = message.get("annotations")
    items = items.copy() if isinstance(items, list) else []
    content = message.get("content")
    if isinstance(content, list):
        for block in content:
            if isinstance(block, dict) and isinstance(block.get("citations"), list):
                items.extend(block["citations"])
    for item in items:
        if isinstance(item, dict):
            source = item.get("url_citation", item)
            url = source.get("url") if isinstance(source, dict) else None
            if isinstance(url, str) and url.startswith(("https://", "http://")) and url.split() == [url]:
                urls[url] = None
    return list(urls)
