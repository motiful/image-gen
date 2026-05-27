#!/usr/bin/env python3
"""Playwright-based URL screenshot capture.

Fallback runtime capability for `lovart-skills/any-url-to-design` when the
host platform does not provide `search_website_content(url)` (Finding F-002).
Navigates to a URL with Chromium headless, waits for network idle (capped),
and writes a viewport PNG screenshot (use `--full-page` for the entire
scrollable page; not recommended as the default because marketing sites
scroll to 14000+ px and image-gen's auto-resize squashes that to a thin
strip).

The PNG can then be fed back into `image-gen` (`generate.py`) as a
`--reference-image` for image-to-image style transfer — which is the rest of
the `any-url-to-design` workflow once Step 1 (URL parse) is unblocked.

Usage:
    python url_screenshot.py --url https://stripe.com --output ./stripe.png

    # Custom viewport (default 1440x900) and timeout (default 15s)
    python url_screenshot.py --url https://example.com \\
        --output ./example.png --viewport 1280x720 --timeout 20

Exit codes:
    0 — screenshot written
    1 — fatal (bad args / Playwright import / browser launch failure)
    2 — page never network-idle within timeout; screenshot still written
        from whatever loaded (caller may want to log this)

Dependencies:
    pip install playwright && python -m playwright install chromium
"""

import argparse
import sys
import time
from pathlib import Path


def parse_viewport(spec: str) -> tuple[int, int]:
    try:
        w, h = spec.lower().split("x")
        return int(w), int(h)
    except Exception:
        raise argparse.ArgumentTypeError(
            f"Invalid --viewport '{spec}'. Expected WIDTHxHEIGHT (e.g., 1440x900)."
        )


def capture(
    url: str,
    output: Path,
    viewport: tuple[int, int],
    timeout_s: int,
    full_page: bool = False,
) -> int:
    """Capture screenshot (viewport by default; --full-page opts into full
    scrollable page). Returns exit code (0 ok, 2 partial)."""
    try:
        from playwright.sync_api import sync_playwright, TimeoutError as PWTimeout
    except ImportError:
        print(
            "[url-screenshot] playwright not installed. Run:\n"
            "  pip install playwright && python -m playwright install chromium",
            file=sys.stderr,
        )
        return 1

    w, h = viewport
    timeout_ms = timeout_s * 1000
    partial = False
    t0 = time.time()

    with sync_playwright() as pw:
        try:
            browser = pw.chromium.launch(headless=True)
        except Exception as exc:
            print(f"[url-screenshot] failed to launch chromium: {exc}", file=sys.stderr)
            return 1

        context = browser.new_context(
            viewport={"width": w, "height": h},
            user_agent=(
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/120.0.0.0 Safari/537.36"
            ),
        )
        page = context.new_page()

        try:
            page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
        except PWTimeout:
            print(
                f"[url-screenshot] domcontentloaded timeout at {timeout_s}s; "
                "capturing whatever loaded",
                file=sys.stderr,
            )
            partial = True
        except Exception as exc:
            print(f"[url-screenshot] navigation failed: {exc}", file=sys.stderr)
            browser.close()
            return 1

        # Best-effort wait for network idle so lazy assets / hero images land.
        # Cap is the remaining budget vs the original timeout.
        elapsed_ms = int((time.time() - t0) * 1000)
        remaining_ms = max(1000, timeout_ms - elapsed_ms)
        try:
            page.wait_for_load_state("networkidle", timeout=remaining_ms)
        except PWTimeout:
            print(
                f"[url-screenshot] networkidle timeout at {timeout_s}s; "
                "capturing whatever loaded",
                file=sys.stderr,
            )
            partial = True
        except Exception as exc:
            print(
                f"[url-screenshot] networkidle wait failed ({exc}); "
                "capturing whatever loaded",
                file=sys.stderr,
            )
            partial = True

        output.parent.mkdir(parents=True, exist_ok=True)
        try:
            page.screenshot(path=str(output), full_page=full_page)
        except Exception as exc:
            print(f"[url-screenshot] screenshot failed: {exc}", file=sys.stderr)
            browser.close()
            return 1

        browser.close()

    elapsed = time.time() - t0
    size = output.stat().st_size
    status = "partial" if partial else "ok"
    print(
        f"[url-screenshot] {status} {elapsed:.1f}s | {size:,} bytes | {output}"
    )
    return 2 if partial else 0


def main() -> int:
    p = argparse.ArgumentParser(
        description=(
            "Capture a full-page Chromium screenshot of a URL. "
            "Fallback for any-url-to-design when host search_website_content is "
            "unavailable."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    p.add_argument("--url", required=True, help="Target URL (must include scheme).")
    p.add_argument("--output", required=True, help="Output PNG path.")
    p.add_argument(
        "--viewport",
        type=parse_viewport,
        default=(1440, 900),
        help="Browser viewport WIDTHxHEIGHT (default 1440x900).",
    )
    p.add_argument(
        "--timeout",
        type=int,
        default=15,
        help="Cap (seconds) on navigation + network-idle wait. Default 15.",
    )
    p.add_argument(
        "--full-page",
        action="store_true",
        help=(
            "Capture the full scrollable page (default: viewport only). "
            "Note: marketing sites can scroll to 14000+ px, producing an "
            "extreme aspect ratio that breaks image-gen's auto-resize "
            "(squashes to a thin strip). Default viewport capture preserves "
            "the hero where palette/typography signal is densest."
        ),
    )
    args = p.parse_args()

    if not args.url.lower().startswith(("http://", "https://")):
        print("[url-screenshot] --url must include http:// or https:// scheme.", file=sys.stderr)
        return 1

    return capture(
        url=args.url,
        output=Path(args.output).expanduser(),
        viewport=args.viewport,
        timeout_s=args.timeout,
        full_page=args.full_page,
    )


if __name__ == "__main__":
    sys.exit(main())
