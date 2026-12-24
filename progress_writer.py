#!/usr/bin/env python3
"""Agent HUD progress writer.

Atomic, schema-checked writes for progress.json.  The HUD only reads the
file; this module (or demo_progress.py) is the write side.

    from progress_writer import ProgressWriter
    w = ProgressWriter()
    w.update(status="running", summary="正在读取素材", step=1,
             total_steps=8, project="台风素材库", model="DeepSeek-V4.1-Flash")
    w.log("扫描工作区：找到 12 个文件")
"""

from __future__ import annotations

import argparse
import contextlib
import json
import math
import os
import sys
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Iterable, Mapping

APP_DIR_NAME = "AgentHUD"
PROGRESS_FILE_NAME = "progress.json"
CONFIG_FILE_NAME = "config.json"

ALLOWED_STATUSES = (
    "running",
    "thinking",
    "waiting_background",
    "done",
    "error",
    "idle",
)

DEFAULT_LOG_LIMIT = 200
MAX_SINGLE_LOG_CHARS = 4000

BASE_FIELDS: dict[str, Any] = {
    "status": "idle",
    "summary": "",
    "step": 0,
    "total_steps": 0,
    "project": "",
    "model": "",
    "elapsed_sec": 0,
    "tokens": 0,
    "cache_hit_pct": 0.0,
    "cost": 0.0,
    "background_tasks": 0,
    "updated_at": 0.0,
    "error": "",
    "logs": [],
}
ALLOWED_FIELDS = frozenset(BASE_FIELDS)
MISSING = object()


def appdata_dir() -> Path:
    """Per-user application directory (Roaming on Windows)."""
    appdata = os.environ.get("APPDATA")
    root = Path(appdata) if appdata else Path.home() / ".config"
    return root / APP_DIR_NAME


def resolve_config_path(config_path: str | os.PathLike[str] | None = None) -> Path:
    if config_path:
        return Path(config_path).expanduser()
    env = os.environ.get("AGENT_HUD_CONFIG")
    if env:
        return Path(env).expanduser()
    return appdata_dir() / CONFIG_FILE_NAME


def _read_config_safe(path: Path) -> dict[str, Any]:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return raw if isinstance(raw, dict) else {}
    except (OSError, ValueError, UnicodeError):
        return {}


def resolve_progress_path(
    explicit: str | os.PathLike[str] | None = None,
    config_path: str | os.PathLike[str] | None = None,
) -> Path:
    """Priority: explicit / AGENT_HUD_PROGRESS > config.progress_path > %APPDATA%."""
    if explicit:
        return Path(explicit).expanduser()
    env = os.environ.get("AGENT_HUD_PROGRESS")
    if env:
        return Path(os.path.expandvars(env)).expanduser()
    cfg_path = resolve_config_path(config_path)
    cfg = _read_config_safe(cfg_path)
    configured = cfg.get("progress_path")
    if isinstance(configured, str) and configured.strip():
        candidate = Path(os.path.expandvars(configured.strip())).expanduser()
        if not candidate.is_absolute():
            candidate = cfg_path.parent / candidate
        return candidate
    return cfg_path.parent / PROGRESS_FILE_NAME


def resolve_log_limit(config_path: str | os.PathLike[str] | None = None) -> int:
    cfg = _read_config_safe(resolve_config_path(config_path))
    value = cfg.get("log_lines", DEFAULT_LOG_LIMIT)
    if isinstance(value, bool) or not isinstance(value, int):
        return DEFAULT_LOG_LIMIT
    return max(1, min(5000, value))


@contextlib.contextmanager
def _file_lock(target: Path, timeout: float = 3.0):
    """Best-effort inter-process advisory lock (stdlib only)."""
    lock_path = target.parent / f".{target.name}.lock"
    fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
    deadline = time.monotonic() + timeout
    locked = False
    try:
        if os.name == "nt":
            import msvcrt

            if os.fstat(fd).st_size == 0:
                os.write(fd, b"\0")
            while True:
                try:
                    os.lseek(fd, 0, os.SEEK_SET)
                    msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                    locked = True
                    break
                except OSError:
                    if time.monotonic() >= deadline:
                        raise TimeoutError(f"progress lock busy: {lock_path}")
                    time.sleep(0.01)
        else:
            import fcntl

            while True:
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    locked = True
                    break
                except OSError:
                    if time.monotonic() >= deadline:
                        raise TimeoutError(f"progress lock busy: {lock_path}")
                    time.sleep(0.01)
        yield
    finally:
        if locked:
            try:
                if os.name == "nt":
                    import msvcrt

                    os.lseek(fd, 0, os.SEEK_SET)
                    msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(fd, fcntl.LOCK_UN)
            except OSError:
                pass
        os.close(fd)


def atomic_write_json(path: str | os.PathLike[str], value: Any, *, retries: int = 12) -> None:
    """Durably write JSON: unique tmp in the same directory, then os.replace."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    tmp = target.parent / f".{target.name}.{os.getpid()}.{uuid.uuid4().hex[:10]}.tmp"
    try:
        with open(tmp, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        last_error: OSError | None = None
        for attempt in range(retries):
            try:
                os.replace(tmp, target)
                return
            except PermissionError as exc:  # transient AV/indexer/file sharing
                last_error = exc
                time.sleep(min(0.05, 0.012 * (attempt + 1)))
        if last_error is not None:
            raise last_error
    finally:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass


def _require_int(value: Any, name: str, *, minimum: int = 0) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} 必须是整数")
    if value < minimum:
        raise ValueError(f"{name} 不能小于 {minimum}")
    return value


def _require_number(value: Any, name: str, *, minimum: float = 0.0) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} 必须是数字")
    number = float(value)
    if not math.isfinite(number) or number < minimum:
        raise ValueError(f"{name} 必须是有限的非负数")
    return number


def _require_text(value: Any, name: str) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{name} 必须是字符串")
    return value


def _split_log_lines(items: Iterable[Any]) -> list[str]:
    lines: list[str] = []
    for item in items:
        text = item if isinstance(item, str) else str(item)
        for line in text.splitlines() or [""]:
            line = line.rstrip()
            if not line.strip():
                continue
            lines.append(line[:MAX_SINGLE_LOG_CHARS])
    return lines


def normalize_patch(fields: Mapping[str, Any]) -> dict[str, Any]:
    """Strict validation for the write side. Unknown keys are rejected."""
    if not isinstance(fields, Mapping):
        raise ValueError("进度更新必须是 JSON 对象")
    unknown = set(fields) - ALLOWED_FIELDS
    if unknown:
        raise ValueError("未知字段: " + ", ".join(sorted(unknown)))
    out: dict[str, Any] = {}
    for key, value in fields.items():
        if key == "status":
            if value not in ALLOWED_STATUSES:
                raise ValueError("status 必须是 " + " / ".join(ALLOWED_STATUSES))
            out[key] = value
        elif key in ("summary", "project", "model", "error"):
            out[key] = _require_text(value, key)
        elif key in ("step", "total_steps", "tokens", "background_tasks"):
            out[key] = _require_int(value, key)
        elif key == "elapsed_sec":
            out[key] = _require_number(value, key)
        elif key == "cost":
            out[key] = _require_number(value, key)
        elif key == "cache_hit_pct":
            out[key] = max(0.0, min(100.0, _require_number(value, key)))
        elif key == "updated_at":
            out[key] = _require_number(value, key, minimum=0.000001)
        elif key == "logs":
            if not isinstance(value, (list, tuple)):
                raise ValueError("logs 必须是字符串数组")
            out[key] = _split_log_lines(value)
    return out


def _existing_for_update(path: Path) -> dict[str, Any]:
    """Tolerant read of the previous file for merging; never raises."""
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeError):
        return {}
    if not isinstance(raw, dict):
        return {}
    clean = dict(BASE_FIELDS)
    for key in ALLOWED_FIELDS:
        if key in raw:
            try:
                clean[key] = normalize_patch({key: raw[key]})[key]
            except ValueError:
                pass
    return clean


class ProgressWriter:
    """Atomic writer with append-only logs and schema validation.

    max_logs: explicit cap. When omitted, the writer follows config.json's
    "log_lines" (the HUD's 日志行数 menu) and falls back to 200.
    """

    def __init__(
        self,
        path: str | os.PathLike[str] | None = None,
        *,
        max_logs: int | None = None,
        config_path: str | os.PathLike[str] | None = None,
    ) -> None:
        self.config_path = resolve_config_path(config_path)
        self.path = resolve_progress_path(path, self.config_path)
        self.explicit_max_logs = max_logs
        if max_logs is not None:
            if isinstance(max_logs, bool) or not isinstance(max_logs, int) or max_logs < 1:
                raise ValueError("max_logs 必须是正整数")
        self._lock = threading.RLock()
        self._state = dict(BASE_FIELDS)

    def _max_logs(self) -> int:
        if self.explicit_max_logs is not None:
            return self.explicit_max_logs
        value = self.explicit_max_logs
        if value is None:
            try:
                cfg = json.loads(self.config_path.read_text(encoding="utf-8"))
                candidate = cfg.get("log_lines") if isinstance(cfg, dict) else None
                if isinstance(candidate, int) and not isinstance(candidate, bool) and candidate > 0:
                    return max(1, min(5000, candidate))
            except (OSError, ValueError, UnicodeError):
                pass
            return DEFAULT_LOG_LIMIT
        return value

    def apply(
        self,
        fields: Mapping[str, Any] | None = None,
        *,
        append_logs: Iterable[Any] | str | None = None,
        now: float | None = None,
    ) -> dict[str, Any]:
        """Merge fields, replace/append logs, truncate and atomically write."""
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with _file_lock(self.path):
                patch = normalize_patch(fields or {})
                state = dict(BASE_FIELDS)
                state["logs"] = []
                state.update(_existing_for_update(self.path))
                state.update(patch)
                if "logs" not in patch:
                    state["logs"] = list(state.get("logs") or [])
                if append_logs is not None:
                    items = [append_logs] if isinstance(append_logs, str) else list(append_logs)
                    state["logs"].extend(_split_log_lines(items))
                if "updated_at" not in patch:
                    state["updated_at"] = time.time() if now is None else now
                keep = self._max_logs()
                state["logs"] = state["logs"][-keep:]
                atomic_write_json(self.path, state)
                self._state = state
                result = dict(state)
                result["logs"] = list(state["logs"])
                return result

    def update(self, **fields: Any) -> dict[str, Any]:
        """Merge fields; logs=[...] replaces the list, omitted fields persist."""
        return self.apply(fields)

    def log(self, text: str, **fields: Any) -> dict[str, Any]:
        """Append one or more lines to logs and merge optional fields."""
        return self.apply(fields, append_logs=text)

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            result = dict(self._state)
            result["logs"] = list(self._state.get("logs") or [])
            return result


def build_cli_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Agent HUD 进度写入端：原子更新 progress.json（缺省字段保持上次值）"
    )
    parser.add_argument("--progress", help="progress.json 路径（默认 %%APPDATA%%\\AgentHUD\\progress.json）")
    parser.add_argument("--config", help="config.json 路径（用于跟随日志行数/进度路径配置）")
    parser.add_argument("--max-logs", type=int, help="日志保留上限（省略时跟随 HUD 的日志行数）")
    parser.add_argument("--status", choices=ALLOWED_STATUSES, help="任务状态")
    parser.add_argument("--summary", help="一句话当前步骤")
    parser.add_argument("--step", type=int, help="当前步骤（从 0 开始）")
    parser.add_argument("--total-steps", type=int, help="总步数")
    parser.add_argument("--project", help="项目/工作区名")
    parser.add_argument("--model", help="模型名")
    parser.add_argument("--elapsed-sec", type=float, help="已跑秒数")
    parser.add_argument("--tokens", type=int, help="累计 Token")
    parser.add_argument("--cache-hit", type=float, help="缓存命中率 0-100")
    parser.add_argument("--cost", type=float, help="本会话费用（仅显示）")
    parser.add_argument("--background-tasks", type=int, help="后台任务数")
    parser.add_argument("--error", help="错误信息（空字符串清除）")
    parser.add_argument("--log", action="append", default=[], help="追加一行日志，可重复")
    parser.add_argument("--clear-logs", action="store_true", help="清空旧日志（可与 --log 同用）")
    parser.add_argument("--json", dest="json_patch", help="以 JSON 对象提供字段，可与命令行字段混用")
    parser.add_argument("--stdin", action="store_true", help="从标准输入读取 JSON 对象")
    parser.add_argument("--reset-run", action="store_true", help="重置为空白空闲任务")
    parser.add_argument("--quiet", action="store_true", help="成功时不输出")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_cli_parser()
    args = parser.parse_args(argv)
    fields: dict[str, Any] = {}
    try:
        if args.json_patch:
            parsed = json.loads(args.json_patch)
            if not isinstance(parsed, dict):
                raise ValueError("--json 必须是对象")
            fields.update(parsed)
        if args.stdin:
            parsed = json.loads(sys.stdin.read())
            if not isinstance(parsed, dict):
                raise ValueError("--stdin 必须是 JSON 对象")
            fields.update(parsed)
        if args.reset_run:
            fields = {
                "status": "idle",
                "summary": "",
                "step": 0,
                "total_steps": 0,
                "project": "",
                "model": "",
                "elapsed_sec": 0,
                "tokens": 0,
                "cache_hit_pct": 0.0,
                "cost": 0.0,
                "background_tasks": 0,
                "error": "",
                "logs": [],
            }
        cli_fields = {
            "status": args.status,
            "summary": args.summary,
            "step": args.step,
            "total_steps": args.total_steps,
            "project": args.project,
            "model": args.model,
            "elapsed_sec": args.elapsed_sec,
            "tokens": args.tokens,
            "cache_hit_pct": args.cache_hit,
            "cost": args.cost,
            "background_tasks": args.background_tasks,
            "error": args.error,
        }
        fields.update({key: value for key, value in cli_fields.items() if value is not None})
        appended = list(args.log)
        if args.clear_logs:
            fields["logs"] = []
        # A plain CLI call without any field or log is a usage error.
        if not fields and not appended and not args.clear_logs:
            parser.error("至少要提供 --log、--clear-logs、--json、--stdin 或一个进度字段")
            return 2
        writer = ProgressWriter(
            args.progress,
            max_logs=args.max_logs,
            config_path=args.config,
        )
        result = writer.apply(fields, append_logs=appended or None)
        if not args.quiet:
            print(
                f"{result['status']} | {result['step']}/{result['total_steps']} | "
                f"{result['summary'] or '（无摘要）'} -> {writer.path}"
            )
        return 0
    except (ValueError, TimeoutError, OSError) as exc:
        print(f"progress_writer: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
