"""Optional Codex execution for a verified API. No change to its direct connection or global Codex settings."""
import json
import re

from . import check, config


def build(api):
    """Use only the endpoint and key variable already set by the owner in members.json."""
    if api["kind"] != "api":
        raise config.ConfigError("Choose an API member")
    base = api["base_url"].rstrip("/")
    if not re.fullmatch(r"https?://[a-zA-Z0-9.\[\]_:/~-]+", base):
        raise config.ConfigError("Check the API base URL for Codex")
    deepseek = base in ("https://api.deepseek.com", "https://api.deepseek.com/v1")
    key = api.get("key_env")
    provider = "hub_" + api["id"]
    settings = {"model_provider": provider}
    spec = {
        "name": provider, "base_url": "https://api.deepseek.com" if deepseek else base,
        "wire_api": "responses", "requires_openai_auth": False,
    }
    if key:
        spec["env_key"] = key
        settings["shell_environment_policy.exclude"] = [key]
    if deepseek:
        spec["supports_standalone_web_search"] = True
        settings["web_search"] = "live"
    settings.update({"model_providers." + provider + "." + k: v for k, v in spec.items()})
    command = ["codex", "exec", "--skip-git-repo-check", "--ephemeral"]
    for field, value in settings.items():
        command.extend(["-c", field + "=" + json.dumps(value)])
    item = config.member(dict(
        id=api["id"], name=api["name"], kind="cli", timeout=api["timeout"],
        models=api["models"], env_keep=[key] if key else [],
        command=command + ["{access}", "{model}", "-"],
        access={"read": ["--sandbox", "read-only"], "edit": ["--sandbox", "workspace-write"]},
        effort_args=["-c", 'model_reasoning_effort="{effort}"']))
    # A dot is never valid in a roster id. Checks for both routes can coexist even for a 24-character id.
    item.update(id=api["id"] + ".codex", _api=api, _read_probe=True)
    return item


def resolve(api, saved, lists):
    """Return the actual worker and its public state. Never fall back mid-task after a failed check."""
    direct = check.state(api, saved)
    if api["kind"] != "api":
        return api, direct
    key = api["id"]
    active = lists.get("routes", {}).get(key) == "codex"
    tool, proof = None, {}
    if active or key + ".codex" in saved:
        try:
            tool = build(api)
            proof = check.state(tool, saved)
        except config.ConfigError:
            pass
    ready = direct["connected"] and bool(proof.get("connected"))
    route = dict(active=active, direct=direct["connected"], ready=ready, edit=ready and proof["can_edit"])
    if active and direct["connected"]:
        if tool:
            return dict(tool, id=key, _read_probe=False), dict(proof, route=route)
        return api, dict(direct, connected=False, can_edit=False, changed=True, route=route)
    return api, dict(direct, route=route)
