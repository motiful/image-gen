---
name: error-handling
description: Common failure modes when calling Cloubic's image-generation endpoints (HTTP 401 / 429 / 524 / 5xx, malformed responses, content-policy refusals) and the diagnostic exit messages image-gen emits. Documents the 524 → resize → retry pattern and explains why the skill hard-fails rather than auto-retrying (caller owns budget). Includes the API-key safety rule (errors never echo the key). Loaded by the parent SKILL.md's Execution Procedure Step 5 on non-200 responses and on response-shape anomalies.
---

# Error Handling

How `scripts/generate.py` reports failures and what the caller should do.

## Execution Procedure

```
handle_http_error(family: str, status_code: int, response_body: str) → exit

status == 401 or status == 403:
    msg = f"{family} API error {status}: bad/missing key. Check ~/.cloubic_api_key."
status == 429:
    msg = f"{family} API error 429: rate limit. Wait + retry, or check key quota in Cloubic dashboard."
status == 524:
    msg = "Cloudflare 524 (upstream timeout). Reference image likely too large — auto-resize bypassed?"
status >= 500:
    msg = f"Upstream error {status}: {body[:300]}. Retry once after 30s."
else:
    msg = f"{family} API error {status}: {body[:300]}"

print(msg, file=stderr)
exit 1
```

```
classify_response_error(family: str, response_body: dict) → exit

if family == "openai":
    first = response_body["data"][0]
    if "b64_json" not in first and "url" not in first:
        exit 1 with "OpenAI response missing b64_json/url: Cloubic format may have changed."

if family == "gemini":
    content = response_body["choices"][0]["message"]["content"]
    if no match for pattern "data:image/[^;]+;base64,([A-Za-z0-9+/=]+)" in content:
        exit 1 with f"No image data in Gemini response. First 400 chars:\n{content[:400]}"
        # likely: content-policy refusal or model degraded
```

## Failure Modes

| HTTP / Error | Cause | Skill behaviour | Recommended caller action |
|---|---|---|---|
| **HTTP 401 / 403** | Missing or invalid API key | exit 1 with `OpenAI/Gemini API error 401: ...` | Verify `~/.cloubic_api_key` content. Regenerate key in Cloubic if rotated. |
| **HTTP 429** | Rate limit / quota | exit 1 with error body | Wait + retry. Check `按次付费` budget on the key in Cloubic dashboard. |
| **HTTP 524** | Cloudflare upstream timeout (almost always reference-image size) | exit 1 with raw HTML excerpt | **Resize the reference image to ≤1024px / ≤1MB and retry.** This skill auto-resizes by default, so a 524 here means a) auto-resize was bypassed, or b) genuine upstream slowness on Cloubic's side. |
| **HTTP 5xx (other)** | Upstream model error | exit 1 with response text | Retry once after 30s. If persistent, log as a model-quality finding and try alternate model. |
| **`No image data in Gemini response`** | Gemini returned text-only (e.g., content policy refusal, or model degraded) | exit 1 with first 400 chars of response | Inspect the message — Gemini sometimes refuses prompts (faces, copyrighted entities). Adjust prompt or use `gpt-image-2` as fallback. |
| **`OpenAI response missing b64_json/url`** | Cloubic returned a non-standard shape | exit 1 with full response dict | Open an issue against Cloubic; their response format may have changed. |
| **Connection timeout (240s)** | Network or upstream genuinely hung | requests.Timeout exception → unhandled trace | Retry once. If persistent, switch network (proxy?) or model. |

## The 524 → Resize → Retry Pattern

The skill **already auto-resizes** (see `references/reference-image-handling.md`), so this should be rare. If it happens anyway:

1. Check the input reference image size and dimensions.
2. If it bypassed auto-resize (e.g., 800KB but 2000px wide on one side), file an issue against `maybe_resize()` — the `max(im.size) <= 1024` check should have caught it.
3. Manual workaround: pre-resize with `sips -Z 1024 input.png --out resized.png` and pass `resized.png`.

## Why Hard-Fail Instead of Auto-Retry

This skill is a **leaf** — it does one job and returns. Retry logic belongs in the caller (e.g., lovart-skills' specialist) because:

- The caller knows the budget envelope (how many retries are acceptable).
- The caller knows what to swap (smaller image? cheaper model? different prompt?).
- Hidden retries inflate cost silently and mask real failures.

The skill's contract: succeed cleanly or exit non-zero with a diagnostic. Nothing in between.

## API Key Safety

Errors never include the API key value in their output. If you see anything resembling `sk-...` in an error message, that's a bug — the request was logged before sanitisation. Filed under highest priority.
