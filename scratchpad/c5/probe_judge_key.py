"""Probe which judge credential is present and what OpenAI models it can reach.
Prints ONLY booleans, HTTP status, and model ids — never any key value."""
import json, os, urllib.request

names = ["OPENAI_API_KEY", "OPENAI_API_KEY_2", "DEEPSEEK_API_KEY",
         "ANTHROPIC_API_KEY", "CAGE_CODEX_AUTH_SOURCE", "CAGE_CLAUDE_AUTH_SOURCE"]
present = {n: bool(os.environ.get(n)) for n in names}
print("present:", json.dumps(present))

key = os.environ.get("OPENAI_API_KEY")
if key:
    try:
        req = urllib.request.Request(
            "https://api.openai.com/v1/models",
            headers={"Authorization": "Bearer " + key})
        r = urllib.request.urlopen(req, timeout=30)
        ids = sorted(m["id"] for m in json.load(r).get("data", []))
        hit = [i for i in ids if any(t in i for t in ("gpt-5", "gpt-4.1", "o4", "o3"))]
        print("openai /models: status=200 relevant_models=", hit[:50])
    except Exception as e:  # noqa: BLE001
        print("openai /models: ERR", type(e).__name__, getattr(e, "code", ""), str(e)[:200])
