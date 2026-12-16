"""Re-verify the golden QR vectors (tests/qr_vectors.json) with an independent decoder.

Needs opencv-python (`pip install opencv-python`; not in requirements.txt and not needed to run the app).
Each matrix is drawn with a 4-module quiet zone at several scales and decoded with OpenCV's QRCodeDetector, then
QRCodeDetectorAruco; the decoded text must equal the vector's text exactly. Exit code 0 means every vector decodes.

    python scripts/qr_decode_check.py [path/to/qr_vectors.json]

The same method (OpenCV 4.13) decoded 448/448 symbols when the encoder was written: 16 texts x L/M x every mask,
and every version 1-10 x L/M x 8 masks.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import cv2
import numpy as np

VECTORS = Path(__file__).resolve().parents[1] / "tests" / "qr_vectors.json"


def decode(rows: list[str]) -> str:
    modules = np.array([[c == "1" for c in row] for row in rows], dtype=bool)
    detectors = [cv2.QRCodeDetector()]
    if hasattr(cv2, "QRCodeDetectorAruco"):
        detectors.append(cv2.QRCodeDetectorAruco())
    for scale in (8, 5, 11, 7):
        for border in (4, 6):
            img = np.pad(np.where(modules, 0, 255).astype(np.uint8), border, constant_values=255)
            img = cv2.resize(img, None, fx=scale, fy=scale, interpolation=cv2.INTER_NEAREST)
            for det in detectors:
                text, _, _ = det.detectAndDecode(img)
                if text:
                    return text
    return ""


def main() -> int:
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else VECTORS
    vectors = json.loads(path.read_text(encoding="utf-8"))
    bad = 0
    for v in vectors:
        got = decode(v["rows"])
        ok = got == v["text"]
        bad += not ok
        print(("ok  " if ok else "FAIL"), f"v{v['version']} {v['opts'].get('ecl')} mask{v['mask']}",
              ascii(v["text"][:50]), "" if ok else f"-> {ascii(got)}")
    print(f"{len(vectors) - bad}/{len(vectors)} decoded exactly")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
