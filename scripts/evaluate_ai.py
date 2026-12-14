"""AI accuracy evaluation (goal FG2: leak / not-leak accuracy >= 85% on at least 100 photos).

1. Put the team's own photos in two folders:
       eval_photos/leak/       (at least 50 photos of real leaks)
       eval_photos/not_leak/   (at least 50: rain puddles, drains, rivers, tank overflow, dry roads...)
2. Set GEMINI_API_KEY (or install the CLIP fallback), then run:
       python scripts/evaluate_ai.py
3. Results are printed and saved to eval_results.csv - put them in the AI evaluation report.
"""
import csv
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app import ai_service  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
FOLDERS = {"leak": True, "not_leak": False}
TARGET = 0.85


def main():
    rows = []
    for folder, truth in FOLDERS.items():
        for path in sorted((ROOT / "eval_photos" / folder).glob("*")):
            if path.suffix.lower() not in (".jpg", ".jpeg", ".png", ".webp"):
                continue
            result = ai_service.analyse_photo(path.read_bytes())
            predicted = None if result is None else result["is_leak"]
            rows.append({"file": f"{folder}/{path.name}", "truth_is_leak": truth, "ai_is_leak": predicted,
                         "correct": predicted == truth, "type": result and result["type"],
                         "severity": result and result["severity"], "confidence": result and result["confidence"],
                         "source": result and result["source"]})
            print(f"{rows[-1]['file']:40} truth={truth!s:5} ai={predicted!s:5} conf={rows[-1]['confidence']}")
            time.sleep(1)  # stay inside the free-tier rate limit
    if not rows:
        print("No photos found. Create eval_photos/leak and eval_photos/not_leak first.")
        return
    answered = [r for r in rows if r["ai_is_leak"] is not None]
    tp = sum(r["truth_is_leak"] and r["ai_is_leak"] for r in answered)
    tn = sum(not r["truth_is_leak"] and r["ai_is_leak"] is False for r in answered)
    fp = sum(not r["truth_is_leak"] and r["ai_is_leak"] for r in answered)
    fn = sum(r["truth_is_leak"] and r["ai_is_leak"] is False for r in answered)
    accuracy = (tp + tn) / len(rows)
    print(f"\nPhotos: {len(rows)}  (AI gave no answer for {len(rows) - len(answered)})")
    print(f"Confusion matrix: TP={tp} TN={tn} FP={fp} FN={fn}")
    print(f"Precision={tp / max(1, tp + fp):.2f}  Recall={tp / max(1, tp + fn):.2f}")
    print(f"Accuracy={accuracy:.1%}  (target {TARGET:.0%}) -> {'PASS' if accuracy >= TARGET else 'BELOW TARGET'}")
    if len(rows) < 100:
        print("Note: the proposal asks for at least 100 photos (50 leak, 50 not leak).")
    with open(ROOT / "eval_results.csv", "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print("Saved eval_results.csv")


if __name__ == "__main__":
    main()
