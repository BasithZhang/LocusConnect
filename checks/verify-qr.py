"""Check dist/vendor/qrcode.js against committed golden QR matrices (tests/qr_vectors.json).

Loads the encoder in headless Chromium (Playwright), encodes every vector's text with its options and compares
version, mask and the module matrix with the golden one. Exit code 0 means all match.

    .venv\\Scripts\\python.exe checks\\verify-qr.py            # compare
    .venv\\Scripts\\python.exe checks\\verify-qr.py --write    # regenerate the golden file (re-verify it with
                                                              # scripts/qr_decode_check.py before committing)

The golden matrices were verified to decode to their text with OpenCV (scripts/qr_decode_check.py).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENCODER = ROOT / "dist" / "vendor" / "qrcode.js"
VECTORS = ROOT / "tests" / "qr_vectors.json"

INPUTS = [  # text, options passed to QRCode.encode
    ("HELLO WORLD", {"ecl": "M"}),
    ("HELLO WORLD", {"ecl": "L", "mask": 2}),
    ("http://192.168.1.20:8000/phone.html?tag=S001", {"ecl": "M"}),
    ("http://10.0.0.5:8013/phone.html?tag=T01", {"ecl": "L"}),
    ("h\u00e9llo \u2713 \u00fcn\u00efcode", {"ecl": "M", "mask": 5}),
    ("http://192.168.100.200:8000/phone.html?tag=" + "A1b2C3d4E5" * 6, {"ecl": "M"}),
    ("LocusConnect attendee demo / " * 7, {"ecl": "L"}),
    ("LOCUS v7", {"ecl": "L", "mask": 7, "minVersion": 7}),
    ("LOCUS v10", {"ecl": "M", "mask": 3, "minVersion": 10}),
]


def encode_all(inputs):
    """Return [{text, opts, version, mask, size, rows}] from the JS encoder (rows: strings of 0/1)."""
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = p.chromium.launch()
        try:
            page = browser.new_page()
            page.goto("about:blank")
            page.add_script_tag(path=str(ENCODER))
            out = []
            for text, opts in inputs:
                r = page.evaluate("([t, o]) => QRCode.encode(t, o)", [text, opts])
                rows = ["".join("1" if m else "0" for m in row) for row in r["modules"]]
                out.append({"text": text, "opts": opts, "version": r["version"], "mask": r["mask"],
                            "size": r["size"], "rows": rows})
            return out
        finally:
            browser.close()


def compare(vectors_path: Path = VECTORS) -> list[str]:
    """Encode the golden file's inputs and return a list of mismatch messages (empty means all match)."""
    golden = json.loads(vectors_path.read_text(encoding="utf-8"))
    got = encode_all([(g["text"], g["opts"]) for g in golden])
    problems = []
    for g, r in zip(golden, got):
        label = f"{ascii(g['text'][:40])} {g['opts']}"
        for key in ("version", "mask", "size"):
            if g[key] != r[key]:
                problems.append(f"{label}: {key} {r[key]} != golden {g[key]}")
        if g["rows"] != r["rows"]:
            bad = sum(a != b for ga, ra in zip(g["rows"], r["rows"]) for a, b in zip(ga, ra))
            problems.append(f"{label}: matrix differs ({bad} modules)")
    return problems


def main() -> int:
    if "--write" in sys.argv:
        VECTORS.parent.mkdir(parents=True, exist_ok=True)
        VECTORS.write_text(json.dumps(encode_all(INPUTS), indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"wrote {len(INPUTS)} vectors to {VECTORS}")
        return 0
    problems = compare()
    for p in problems:
        print("MISMATCH", p)
    n = len(json.loads(VECTORS.read_text(encoding="utf-8")))
    print(f"{n - len({p.split(':')[0] for p in problems})}/{n} QR vectors match" if problems else f"all {n} QR vectors match")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
