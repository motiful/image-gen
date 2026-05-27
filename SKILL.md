---
name: image-gen
description: 'Unified image generation skill that dispatches to the right Cloubic-hosted model based on family (OpenAI gpt-image-2 / Gemini Nano Banana Pro), with one parameterised script covering text-to-image and image-to-image. Auto-resizes oversized reference images to prevent Cloudflare 524 timeouts. Use when the user says "generate an image", "make a picture", "create a visual", "draw a", "edit this image", "改这张图", "做一张图", "生成图片", "把这张图…" — or when invoked as the image generation backend by another skill (e.g., lovart-skills/instagram-post, brand-campaign, ad-creative, multi-angle-shots, etc.) that needs `generate_image(prompt[, reference_images])` capability. NOT a creative-direction skill: takes a prompt + optional reference images, returns a file path. Creative briefing is the caller''s responsibility.'
license: MIT
metadata:
  author: motiful
  source: motiful/image-gen
  skill_id: image_gen
  version: "1.1"
---

# Image Gen

A single, parameterised entry point for image generation on Cloubic. Routes the request to the correct API endpoint based on model family (OpenAI's `/v1/images/generations` + `/v1/images/edits` vs Gemini's `/v1/chat/completions` multimodal), preprocesses reference images, and returns a saved file path. This is the **image-generation backend** the rest of the skill ecosystem (lovart-skills, etc.) calls when it produces a Brief and needs an actual image.

## Engagement Principles

These rules always apply. Read them before acting.

1. **Auto-detect model family — never ask the user.** The model name (e.g., `gpt-image-2` vs `gemini-3-pro-image-preview`) determines the endpoint and request shape. Caller specifies model; skill resolves family.
2. **Default to `gemini-3-pro-image-preview`** when the caller does not specify a model. It is the strongest single-model performer in May 2026 and supports both text-to-image and image-to-image through one endpoint. See `references/model-selection.md`.
3. **Reference images MUST be ≤1024px max dimension AND ≤1MB before being sent.** Auto-resize otherwise. Reason: Cloubic's Cloudflare edge times out at ~100s; a 2.5MB PNG + base64 expansion + Gemini processing reliably triggers HTTP 524. See `references/reference-image-handling.md`.
4. **Negative constraints are appended to the prompt as "Avoid: …", never sent as a separate parameter.** No model on Cloubic exposes a true `negative_prompt`; this is by API design, not a workaround.
5. **Aspect ratio handling diverges by family.** OpenAI: translated to a pixel `size` param. Gemini: appended to the prompt text ("aspect ratio: X:Y") since chat-completions has no size field. Caller passes `--aspect-ratio`; skill handles both.
6. **Output is always saved to disk and the path returned.** Never return base64 or URL to the caller — the file on disk is the canonical artifact. Default location uses a timestamp; caller can override with `--output`.
7. **Cost and token usage are logged on every call.** Caller can budget. Estimated rates: gpt-image-2 ≈ ¥0.35/image, gemini-3-pro-image-preview ≈ ¥1/image, gemini-3.1-flash-image-preview ≈ ¥0.20/image.
8. **Fail loud, never silently retry.** A 524 timeout, malformed response, or missing image data triggers a non-zero exit with a diagnostic message. Caller decides retry strategy (and should first check reference image size — see `references/error-handling.md`).
9. **API keys never reach logs or stdout.** Loaded from `CLOUBIC_API_KEY` env var or `~/.cloubic_api_key`; passed only via the Authorization header. Never echoed.

## Execution Procedure

Follow this procedure exactly. Each step maps to a section of `scripts/generate.py`.

```
generate_image(prompt, model, [aspect_ratio], [negative_prompt],
               [reference_images], [output_path]) → file_path

# Step 0 — Resolve API key (MUST come first)
api_key = load_api_key()
    # 1. CLOUBIC_API_KEY env var → 2. ~/.cloubic_api_key file
    # fail with clear message if neither present

# Step 0a — Validate caller arguments
args = validate_args(args)                       # see references/parameter-spec.md
    # rejects empty prompt, unknown model, invalid aspect_ratio
    # auto-fills size for OpenAI from aspect_ratio
    # warns when Gemini ignores --n / --size

# Step 1 — Identify model family
family = model_family(model)                     # see references/model-selection.md
    # openai  → {gpt-image-1, gpt-image-2, dall-e-3}
    # gemini  → {gemini-3-pro-image-preview, gemini-3.1-flash-image-preview, ...}
    # unknown → exit with the supported model list

# Step 2 — Preprocess reference images (if any)
for img_path in reference_images:
    img_path = maybe_resize(img_path, max_dim=1024, max_bytes=1MB)
    # Pillow thumbnail → temp file
    # passthrough if already within limits
    # see references/reference-image-handling.md

# Step 3 — Compose effective prompt and size
final_prompt = compose_prompt(prompt, negative_prompt, aspect_ratio, family)
    # Gemini: prompt + "(aspect ratio: X:Y)" + "Avoid: ..."
    # OpenAI: prompt + "Avoid: ..."  (aspect handled via size param instead)
if family == "openai":
    size = OPENAI_SIZE_BY_RATIO[aspect_ratio] OR explicit --size OR "1024x1024"

# Step 4 — Dispatch
if family == "openai":
    if reference_images:
        response = POST /v1/images/edits  (multipart, image[]=@file...)
    else:
        response = POST /v1/images/generations  (JSON, {model, prompt, n, size})
elif family == "gemini":
    response = POST /v1/chat/completions
        body: {model, messages:[{role:"user", content:[
            {type:"text", text: final_prompt},
            {type:"image_url", image_url:{url: data_url_per_ref_image}}, ...
        ]}]}

if response.status != 200:
    handle_http_error(family, response.status, response.body)
                                                 # see references/error-handling.md

# Step 5 — Parse response (family-specific)
if family == "openai":
    first = response.body["data"][0]
    if "b64_json" not in first and "url" not in first:
        classify_response_error(family, response.body)  # references/error-handling.md
    image_bytes = base64_decode(first["b64_json"]) if "b64_json" in first else fetch(first["url"])
    ext = "png"
elif family == "gemini":
    content = response.body["choices"][0]["message"]["content"]
    # content is a markdown string: ![image](data:image/jpeg;base64,...)
    if no "data:image/...;base64" pattern in content:
        classify_response_error(family, response.body)  # references/error-handling.md
    image_bytes = base64_decode(extract_data_url(content))
    ext = "jpeg"

# Step 6 — Save + log
out_path = output_path OR ./output-<unix_ts>.<ext>
write_bytes(out_path, image_bytes)
log(elapsed, file_size, total_tokens, out_path)

# Self-check
assert out_path.exists()
assert out_path.stat().st_size > 10_000        # tiny files = broken response
return out_path
```

## TOC of Module Files

- `references/model-selection.md` — Model catalogue (8 image models on Cloubic), family routing rules, decision tree for choosing the right model per use case (photorealism / text rendering / cheap-and-fast / Chinese platforms).
- `references/parameter-spec.md` — Every CLI flag of `scripts/generate.py`: name, type, default, applicability per family, valid range. Single source of truth for what callers can pass.
- `references/reference-image-handling.md` — The 524 finding, the 1024px / 1MB ceiling, multi-reference behaviour (Gemini ≤9 images per call), passthrough rule, why we use Pillow `thumbnail` (preserves aspect ratio).
- `references/error-handling.md` — Common API failure modes (401 / 429 / 524 / malformed response / connection timeout) with diagnostic messages and recommended caller behaviour. The 524 → resize-and-retry pattern.

## Section Index

```
Goal                                              → SKILL.md intro paragraph
Engagement Principles                             → SKILL.md §Engagement Principles
Execution Procedure                               → SKILL.md §Execution Procedure
Model Selection                                   → references/model-selection.md
   Family Routing
   Model Catalogue
   Decision Tree
Parameter Spec                                    → references/parameter-spec.md
Reference Image Handling                          → references/reference-image-handling.md
   The 524 Finding
   Auto-Resize Rule
   Multi-Reference Constraints
Error Handling                                    → references/error-handling.md
   Common Failure Modes
   Retry Patterns
```

## Tooling

- `scripts/generate.py` — the parameterised entry point. Stdlib + `requests` + `Pillow` only. No host capability requirements.
- **No** sub-skill calls. This skill is a leaf: it does not invoke other skills.
- Callers (e.g., lovart-skills specialists) invoke via shell: `python ~/.claude/skills/image-gen/scripts/generate.py --prompt "..." --model gemini-3-pro-image-preview --output ./out.jpeg`, or via direct Python import of the `generate_openai` / `generate_gemini` functions.

## Caller Contract

When invoked from another skill (e.g., lovart-skills' `brand-campaign` reaching its `image = generate_image(prompt)` step), the caller passes:

| Field | Required | Format | Skill behaviour |
|---|---|---|---|
| `prompt` | yes | string, ≤4000 chars | passed through (+ negative + aspect ratio appended) |
| `model` | yes | from supported set | family-routed to correct endpoint |
| `aspect_ratio` | no | "1:1" / "16:9" / "9:16" / "4:3" / "3:4" / "3:2" / "2:3" | OpenAI: → `size`; Gemini: appended to prompt |
| `reference_images` | no | list of file paths | auto-resized to ≤1024px / ≤1MB before send |
| `negative_prompt` | no | string | appended as "Avoid: …" |
| `output` | no | file path | defaults to `./output-<ts>.<png\|jpeg>` |

Returns: file path on disk (PNG for OpenAI, JPEG for Gemini). Caller MUST treat the file as the canonical artifact.

## Provenance

`bruce-skills/image-gen` is original work for testing `motiful/lovart-skills` (16 design-and-creative skills) end-to-end against real Cloubic-hosted models. Built 2026-05-13. Reference model selection reflects the Cloubic catalogue snapshot of that date — 8 image models including gpt-image-2, Nano Banana Pro, Seedream 5.0, and Qwen Image Edit Plus.
