#!/usr/bin/env python3
"""Replay saved recordings (or a text list) through the coach and write a CSV to review.

Usage:
    python3 eval.py                      # every file in ./recordings
    python3 eval.py --texts tests.txt    # one utterance per line (Chinese, English or mixed)
    python3 eval.py --tip en             # tips in English instead of Chinese
    python3 eval.py --texts tests.txt --ask   # as the Ask button (English + an answer)

Output: logs/eval-YYYYMMDD-HHMMSS.csv with mode, heard, english, tip and timings.
Add an "expected_mode" column by hand and re-run to compare after each prompt change.
"""
import argparse
import csv
import time
from pathlib import Path

import server  # reuses the exact same pipeline and prompt

MIME = {".webm": "audio/webm", ".mp4": "audio/mp4", ".m4a": "audio/mp4", ".ogg": "audio/ogg",
        ".wav": "audio/wav", ".mp3": "audio/mpeg"}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--texts", help="text file, one utterance per line")
    ap.add_argument("--dir", default=str(server.REC_DIR), help="folder of recordings")
    ap.add_argument("--tip", default="zh", choices=["zh", "en"])
    ap.add_argument("--no-tts", action="store_true", help="skip voice generation (faster, cheaper)")
    ap.add_argument("--ask", action="store_true", help="run as the Ask button (English + an answer)")
    args = ap.parse_args()

    if args.no_tts:
        server.tts = lambda text, voice, slow: b""

    items = []
    if args.texts:
        for line in Path(args.texts).read_text(encoding="utf-8").splitlines():
            if line.strip() and not line.startswith("#"):
                items.append(("text", line.strip()))
    else:
        for f in sorted(Path(args.dir).iterdir()):
            if f.suffix.lower() in MIME:
                items.append(("audio", f))
    if not items:
        print("Nothing to evaluate. Record some turns first, or pass --texts.")
        return

    out = server.LOG_DIR / f"eval-{time.strftime('%Y%m%d-%H%M%S')}.csv"
    cols = ["source", "mode", "raw_transcript", "heard", "english", "tip", "speak", "reply", "card_keep",
            "stt_ms", "coach_ms", "tts_ms", "total_ms", "expected_mode", "notes"]
    with open(out, "w", newline="", encoding="utf-8-sig") as fh:  # utf-8-sig so Excel shows Chinese
        w = csv.DictWriter(fh, fieldnames=cols)
        w.writeheader()
        for i, (kind, item) in enumerate(items, 1):
            try:
                if kind == "audio":
                    r = server.run_turn(audio=item.read_bytes(), mime=MIME[item.suffix.lower()], tip_lang=args.tip,
                                        save_name=f"eval:{item.name}", answer=args.ask)
                    src = item.name
                else:
                    r = server.run_turn(text=item, tip_lang=args.tip, save_name="eval:text", answer=args.ask)
                    src = item
            except server.UpstreamError as e:
                print(f"  [{i}/{len(items)}] ERROR {e}")
                continue
            t = r.get("timings", {})
            w.writerow({"source": src, "mode": r.get("mode"), "raw_transcript": r.get("raw_transcript", ""),
                        "heard": r.get("heard"), "english": r.get("english"), "tip": r.get("tip"),
                        "speak": r.get("speak"), "reply": r.get("reply", ""), "card_keep": r.get("card_keep"),
                        "stt_ms": t.get("stt_ms", ""), "coach_ms": t.get("coach_ms", ""),
                        "tts_ms": t.get("tts_ms", ""), "total_ms": t.get("total_ms", ""),
                        "expected_mode": "", "notes": ""})
            print(f"  [{i}/{len(items)}] {r.get('mode', '?'):9} {r.get('english', '')}" + (f"  ->  {r['reply']}" if r.get('reply') else ""))
    print(f"\n  Wrote {out}")


if __name__ == "__main__":
    main()
