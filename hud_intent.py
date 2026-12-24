"""Model-written HUD intent.

The model itself decides what the current step means and writes ONE short
human sentence here. dsh_snapshot.mjs prefers this over any local template and
ignores it once DSH starts a new turn.

Usage:
    python hud_intent.py "核对晃动阈值并重跑一次鼠标测试"
    python hud_intent.py --clear
"""
from __future__ import annotations

import argparse
import json
import os
import tempfile
import time


def default_path() -> str:
    base = os.environ.get("APPDATA") or os.path.join(os.path.expanduser("~"), "AppData", "Roaming")
    return os.path.join(base, "AgentHUD", "intent.json")


def _atomic_json(path: str, data: dict) -> None:
    folder = os.path.dirname(path) or "."
    os.makedirs(folder, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".intent-", suffix=".tmp", dir=folder)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        for _ in range(4):
            try:
                os.replace(tmp, path)
                return
            except PermissionError:
                time.sleep(0.03)
        os.replace(tmp, path)
    finally:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except OSError:
            pass


def main() -> int:
    ap = argparse.ArgumentParser(description="Write the model's own current-step line for Agent HUD")
    ap.add_argument("text", nargs="?", default="", help="one short sentence chosen by the model")
    ap.add_argument("--clear", action="store_true", help="remove the declared intent")
    ap.add_argument("--path", default=default_path(), help="intent.json path")
    args = ap.parse_args()
    if args.clear:
        try:
            os.remove(args.path)
        except FileNotFoundError:
            pass
        return 0
    text = " ".join(args.text.split()).strip()
    if not text:
        ap.error("text is required (or use --clear)")
    if len(text) > 88:
        text = text[:87] + "…"
    _atomic_json(args.path, {"version": 1, "text": text, "at": int(time.time() * 1000), "source": "model"})
    print(f"HUD intent: {text}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
