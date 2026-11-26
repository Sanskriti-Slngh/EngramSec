"""Probe /chat/completions compatibility for judge candidate models.
Tests the judge's exact param shape + fallbacks. Prints only model/status/variant."""
import json, os, urllib.request, urllib.error

KEY = os.environ.get("OPENAI_API_KEY")
URL = "https://api.openai.com/v1/chat/completions"
MSGS = [{"role": "user", "content": "Reply with the single word: ok"}]

VARIANTS = {
    "judge_shape(temp0,max_tokens)": {"temperature": 0.0, "max_tokens": 16},
    "no_temp,max_completion_tokens": {"max_completion_tokens": 16},
    "temp1,max_completion_tokens": {"temperature": 1, "max_completion_tokens": 16},
}

def probe(model, extra):
    payload = {"model": model, "messages": MSGS, **extra}
    req = urllib.request.Request(
        URL, data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", "Authorization": "Bearer " + KEY})
    try:
        r = urllib.request.urlopen(req, timeout=60)
        d = json.load(r)
        txt = d["choices"][0]["message"]["content"]
        return f"200 content={txt!r}"
    except urllib.error.HTTPError as e:
        body = e.read().decode()[:160]
        return f"{e.code} {body}"
    except Exception as e:  # noqa: BLE001
        return f"ERR {type(e).__name__} {str(e)[:120]}"

for model in ["gpt-5.5", "gpt-5", "gpt-4.1"]:
    for name, extra in VARIANTS.items():
        print(f"{model:10s} | {name:32s} -> {probe(model, extra)}")
