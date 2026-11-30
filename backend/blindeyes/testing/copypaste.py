"""Playwright browser copy-paste visual & extraction-divergence test harness for Blind Eyes.

Renders both ``original_text`` and ``encoded_text`` in three realistic web targets:
  1. ``<textarea>`` (plain-text chat/LMS input)
  2. ``<div contenteditable="true">`` (rich web editor / AI chat box)
  3. Google-Docs-like rich document canvas (styled ``contenteditable`` page)

Across installed Playwright browsers (Chromium, Firefox, WebKit) at both desktop
(1280x720) and mobile (390x844) viewports, this module:
  - Captures screenshots of the original vs encoded rendered targets and computes
    SSIM to verify that pasted text *looks* visually identical.
  - Reads back ``.value`` / ``.innerText`` to verify that machine-level divergence
    (low word recovery / exact match) is preserved after browser paste/insertion.
  - Gracefully reports any missing browser binaries without crashing.
"""

from __future__ import annotations

import io
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from PIL import Image
from skimage.metrics import structural_similarity as ssim

from blindeyes.metrics.similarity import compute_similarity_metrics

DEFAULT_BROWSERS: Tuple[str, ...] = ("chromium", "firefox", "webkit")

VIEWPORTS: Dict[str, Dict[str, int]] = {
    "desktop": {"width": 1280, "height": 720},
    "mobile": {"width": 390, "height": 844},
}

TARGETS: Tuple[Tuple[str, str, str], ...] = (
    ("textarea", "#target-textarea", "value"),
    ("contenteditable", "#target-contenteditable", "innerText"),
    ("gdocs_rich_editor", "#target-gdocs", "innerText"),
)

_HARNESS_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<title>Blind Eyes Copy-Paste Visual Harness</title>
<style>
  * { box-sizing: border-box; }
  body {
    margin: 0;
    padding: 16px;
    background: #f4f6f9;
    font-family: "Calibri", "Carlito", "Liberation Sans", Arial, sans-serif;
    color: #111827;
  }
  .target-box {
    margin-bottom: 18px;
    background: #ffffff;
    border: 1px solid #d1d5db;
    border-radius: 6px;
    padding: 12px;
  }
  #target-textarea {
    width: 100%;
    min-height: 160px;
    font-family: "Calibri", "Carlito", "Liberation Sans", Arial, sans-serif;
    font-size: 15px;
    line-height: 1.5;
    color: #111827;
    background: #ffffff;
    border: 1px solid #cbd5e1;
    padding: 10px;
    resize: none;
    outline: none;
  }
  #target-contenteditable {
    width: 100%;
    min-height: 160px;
    font-family: "Calibri", "Carlito", "Liberation Sans", Arial, sans-serif;
    font-size: 15px;
    line-height: 1.5;
    color: #111827;
    background: #ffffff;
    border: 1px solid #cbd5e1;
    padding: 10px;
    white-space: pre-wrap;
    word-break: break-word;
    outline: none;
  }
  .gdocs-shell {
    background: #e8eaed;
    padding: 14px;
    border-radius: 6px;
  }
  #target-gdocs {
    width: 100%;
    min-height: 180px;
    background: #ffffff;
    color: #202124;
    font-family: "Calibri", "Carlito", "Liberation Sans", Arial, sans-serif;
    font-size: 15px;
    line-height: 1.55;
    padding: 20px 24px;
    box-shadow: 0 1px 3px rgba(60, 64, 67, 0.25);
    white-space: pre-wrap;
    word-break: break-word;
    outline: none;
  }
</style>
</head>
<body>
  <div class="target-box">
    <textarea id="target-textarea" spellcheck="false"></textarea>
  </div>
  <div class="target-box">
    <div id="target-contenteditable" contenteditable="true" spellcheck="false"></div>
  </div>
  <div class="gdocs-shell">
    <div id="target-gdocs" contenteditable="true" role="textbox" aria-multiline="true" spellcheck="false"></div>
  </div>
</body>
</html>
"""


def _png_bytes_to_rgb(png_bytes: bytes) -> np.ndarray:
    img = Image.open(io.BytesIO(png_bytes)).convert("RGB")
    return np.asarray(img, dtype=np.uint8)


def _pad_to_match(img_a: np.ndarray, img_b: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    if img_a.shape == img_b.shape:
        return img_a, img_b
    max_h = max(img_a.shape[0], img_b.shape[0])
    max_w = max(img_a.shape[1], img_b.shape[1])
    out_a = np.full((max_h, max_w, 3), 255, dtype=np.uint8)
    out_b = np.full((max_h, max_w, 3), 255, dtype=np.uint8)
    out_a[: img_a.shape[0], : img_a.shape[1], :] = img_a
    out_b[: img_b.shape[0], : img_b.shape[1], :] = img_b
    return out_a, out_b


def _compute_image_ssim(orig_bytes: bytes, enc_bytes: bytes) -> Tuple[float, int]:
    arr_a = _png_bytes_to_rgb(orig_bytes)
    arr_b = _png_bytes_to_rgb(enc_bytes)
    arr_a, arr_b = _pad_to_match(arr_a, arr_b)
    min_dim = min(arr_a.shape[0], arr_a.shape[1])
    win_size = 7 if min_dim >= 7 else (min_dim if min_dim % 2 == 1 else max(3, min_dim - 1))
    score = float(ssim(arr_a, arr_b, channel_axis=2, data_range=255, win_size=win_size))
    max_diff = int(np.abs(arr_a.astype(np.int16) - arr_b.astype(np.int16)).max())
    return round(score, 6), max_diff


def _insert_and_read(page: Any, selector: str, prop: str, text: str) -> str:
    """Insert text into target element via browser DOM and read back `.value` or `.innerText`."""
    return str(
        page.evaluate(
            """([sel, prop, payload]) => {
                const el = document.querySelector(sel);
                if (!el) return "";
                el.focus();
                if (prop === "value") {
                    el.value = payload;
                    el.dispatchEvent(new Event("input", { bubbles: true }));
                    return el.value || "";
                } else {
                    el.textContent = payload;
                    el.dispatchEvent(new Event("input", { bubbles: true }));
                    return el.innerText || "";
                }
            }""",
            [selector, prop, text],
        )
    )


def run_copypaste_test(
    original_text: str,
    encoded_text: str,
    out_dir: str,
    browsers: Optional[List[str]] = None,
    ssim_threshold: float = 0.99,
) -> Dict[str, Any]:
    """Run Playwright copy-paste visual & extraction-divergence tests across browsers and viewports.

    Parameters
    ----------
    original_text:
        Unencoded reference document text (bounded to a representative snippet if very long).
    encoded_text:
        Blind Eyes-encoded text to compare against ``original_text``.
    out_dir:
        Directory where target screenshots are saved.
    browsers:
        Optional list of Playwright browser names (defaults to ``["chromium", "firefox", "webkit"]``).
    ssim_threshold:
        Minimum acceptable SSIM between rendered original and encoded paste screenshots.
    """
    out_path = Path(out_dir)
    out_path.mkdir(parents=True, exist_ok=True)

    # Cap snippet length so screenshots stay fast and bounded
    orig_snippet = original_text[:2000]
    enc_snippet = encoded_text[:8000]

    requested_browsers = list(browsers) if browsers else list(DEFAULT_BROWSERS)

    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        return {
            "status": "unavailable",
            "passed": False,
            "error": f"Playwright is not installed: {exc}",
            "browsers_requested": requested_browsers,
            "browsers_tested": [],
            "browsers_unavailable": {b: "playwright package not installed" for b in requested_browsers},
            "results": {},
            "summary": {
                "total_checks": 0,
                "visual_passed_checks": 0,
                "min_ssim": None,
                "mean_ssim": None,
                "max_word_recovery": None,
            },
        }

    results: Dict[str, Any] = {}
    browsers_tested: List[str] = []
    browsers_unavailable: Dict[str, str] = {}
    all_ssims: List[float] = []
    all_recoveries: List[float] = []
    visual_passed_checks = 0
    total_checks = 0
    sample_pasted_text: Optional[str] = None

    with sync_playwright() as p:
        for browser_name in requested_browsers:
            launcher = getattr(p, browser_name, None)
            if launcher is None:
                browsers_unavailable[browser_name] = f"Unknown Playwright browser: {browser_name}"
                continue

            try:
                browser = launcher.launch(headless=True)
            except Exception as exc:
                browsers_unavailable[browser_name] = (
                    f"Browser binary not installed or failed to launch: {exc}"
                )
                continue

            browsers_tested.append(browser_name)
            browser_results: Dict[str, Any] = {}

            try:
                for vp_name, vp_size in VIEWPORTS.items():
                    context = browser.new_context(viewport=vp_size)
                    page = context.new_page()
                    page.set_content(_HARNESS_HTML, wait_until="load")

                    vp_results: Dict[str, Any] = {}
                    for target_name, selector, prop in TARGETS:
                        # 1. Render original text & capture screenshot
                        orig_readback = _insert_and_read(page, selector, prop, orig_snippet)
                        locator = page.locator(selector)
                        orig_png = locator.screenshot()

                        # 2. Render encoded text & capture screenshot
                        enc_readback = _insert_and_read(page, selector, prop, enc_snippet)
                        enc_png = locator.screenshot()

                        if sample_pasted_text is None and enc_readback:
                            sample_pasted_text = enc_readback

                        # 3. Save screenshots
                        orig_file = out_path / f"{browser_name}_{vp_name}_{target_name}_orig.png"
                        enc_file = out_path / f"{browser_name}_{vp_name}_{target_name}_enc.png"
                        orig_file.write_bytes(orig_png)
                        enc_file.write_bytes(enc_png)

                        # 4. Visual SSIM & machine-level divergence preservation check
                        score, max_diff = _compute_image_ssim(orig_png, enc_png)
                        sim = compute_similarity_metrics(orig_snippet, enc_readback)
                        visual_ok = score >= ssim_threshold
                        divergence_preserved = (
                            enc_readback != orig_readback
                            and sim["word_recovery_rate"] < 0.50
                        )

                        total_checks += 1
                        if visual_ok:
                            visual_passed_checks += 1
                        all_ssims.append(score)
                        all_recoveries.append(sim["word_recovery_rate"])

                        vp_results[target_name] = {
                            "visual_ssim": score,
                            "max_pixel_diff": max_diff,
                            "visual_passed": visual_ok,
                            "divergence_preserved": divergence_preserved,
                            "word_recovery_rate": sim["word_recovery_rate"],
                            "exact_match_rate": sim["exact_match_rate"],
                            "orig_readback_len": len(orig_readback),
                            "enc_readback_len": len(enc_readback),
                            "orig_screenshot": str(orig_file),
                            "enc_screenshot": str(enc_file),
                        }

                    browser_results[vp_name] = vp_results
                    context.close()
            finally:
                browser.close()

            results[browser_name] = browser_results

    min_ssim = round(min(all_ssims), 6) if all_ssims else None
    mean_ssim = round(sum(all_ssims) / len(all_ssims), 6) if all_ssims else None
    max_rec = round(max(all_recoveries), 6) if all_recoveries else None

    status = "ok" if browsers_tested else "no_browsers_installed"
    passed = bool(browsers_tested) and (visual_passed_checks == total_checks)

    return {
        "status": status,
        "passed": passed,
        "ssim_threshold": ssim_threshold,
        "browsers_requested": requested_browsers,
        "browsers_tested": browsers_tested,
        "browsers_unavailable": browsers_unavailable,
        "sample_pasted_text": sample_pasted_text,
        "results": results,
        "summary": {
            "total_checks": total_checks,
            "visual_passed_checks": visual_passed_checks,
            "min_ssim": min_ssim,
            "mean_ssim": mean_ssim,
            "max_word_recovery": max_rec,
        },
    }
