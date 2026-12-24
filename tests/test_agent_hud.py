"""Core behaviour tests for Agent HUD (no Tk window required).

Run with:  python -m unittest discover -s tests -v
"""
from __future__ import annotations

import io
import json
import os
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import agent_hud  # noqa: E402
from progress_writer import ProgressWriter, atomic_write_json, normalize_patch  # noqa: E402


class ProgressWriterTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        self.path = self.dir / "progress.json"
        self.cfg = self.dir / "config.json"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_update_creates_schema_and_auto_timestamp(self) -> None:
        writer = ProgressWriter(self.path, max_logs=5, config_path=self.cfg)
        before = time.time()
        snap = writer.update(status="running", summary="扫描素材", step=3, total_steps=8, tokens=123456)
        self.assertGreaterEqual(snap["updated_at"], before)
        self.assertEqual(snap["status"], "running")
        self.assertEqual(snap["step"], 3)
        self.assertEqual(snap["logs"], [])
        raw = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(raw["summary"], "扫描素材")
        self.assertIn("project", raw)  # base fields always present
        self.assertNotIn("_signature", raw)

    def test_logs_are_appended_capped_and_multiline_split(self) -> None:
        writer = ProgressWriter(self.path, max_logs=5, config_path=self.cfg)
        writer.update(status="running")
        writer.log("第一行\n第二行", step=1)
        for i in range(20):
            writer.log(f"日志 {i}")
        snap = writer.snapshot()
        self.assertEqual(len(snap["logs"]), 5)
        self.assertEqual(snap["logs"][-1], "日志 19")
        on_disk = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(on_disk["logs"], snap["logs"])
        self.assertEqual(on_disk["step"], 1)
        leftovers = [p.name for p in self.dir.iterdir() if p.name.endswith(".tmp")]
        self.assertEqual(leftovers, [])

    def test_log_limit_follows_config_unless_explicit(self) -> None:
        self.cfg.write_text(json.dumps({"log_lines": 3}), encoding="utf-8")
        writer = ProgressWriter(self.path, config_path=self.cfg)
        writer.update(status="running", logs=["1", "2", "3", "4", "5"])
        self.assertEqual(writer.snapshot()["logs"], ["3", "4", "5"])

        explicit = ProgressWriter(self.path, max_logs=2, config_path=self.cfg)
        explicit.update(status="running", logs=["a", "b", "c"])
        self.assertEqual(explicit.snapshot()["logs"], ["b", "c"])

    def test_bad_fields_rejected_and_previous_file_kept(self) -> None:
        writer = ProgressWriter(self.path, max_logs=10, config_path=self.cfg)
        writer.update(status="running", step=4)
        for bad in (
            {"status": "flying"},
            {"step": -1},
            {"step": True},
            {"cost": float("nan")},
            {"logs": "not-a-list"},
            {"unknown_key": 1},
        ):
            with self.assertRaises(ValueError):
                writer.update(**bad)
        on_disk = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(on_disk["status"], "running")
        self.assertEqual(on_disk["step"], 4)

    def test_cache_percentage_is_clamped_and_logs_strings_normalized(self) -> None:
        patch = normalize_patch({"cache_hit_pct": 150, "logs": ["  多行\n第二行  ", "", "  \n ", "保留 "]})
        self.assertEqual(patch["cache_hit_pct"], 100.0)
        self.assertEqual(patch["cache_hit_pct"], 100.0)
        with self.assertRaises(ValueError):
            normalize_patch({"cache_hit_pct": -3})
        self.assertEqual(patch["logs"], ["  多行", "第二行", "保留"])

    def test_atomic_writer_leaves_valid_json_under_concurrent_reads(self) -> None:
        writer = ProgressWriter(self.path, max_logs=10, config_path=self.cfg)
        writer.update(status="running", step=0, logs=[f"line {i}" for i in range(10)])
        stop = threading.Event()
        errors: list[str] = []

        def reader() -> None:
            while not stop.is_set():
                try:
                    raw = json.loads(self.path.read_text(encoding="utf-8"))
                    if not isinstance(raw, dict) or "status" not in raw:
                        errors.append("bad shape")
                except PermissionError:
                    # Windows can briefly deny opening a file while another
                    # handle atomically replaces it; the HUD retries next tick.
                    # What must never happen is a torn/partial JSON document.
                    pass
                except Exception as exc:  # noqa: BLE001
                    errors.append(repr(exc))
                time.sleep(0.0005)

        t = threading.Thread(target=reader, daemon=True)
        t.start()
        try:
            for i in range(1, 120):
                writer.update(step=i, summary=f"步骤 {i}", tokens=i * 100)
                writer.log(f"event {i}")
        finally:
            stop.set()
            t.join(2.0)
        self.assertEqual(errors, [])
        final = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(final["step"], 119)
        self.assertEqual(len(final["logs"]), 10)
        self.assertEqual(final["logs"][-1], "event 119")

    def test_atomic_write_creates_parent_and_no_temp_left(self) -> None:
        target = self.dir / "nested" / "x.json"
        atomic_write_json(target, {"ok": True, "text": "中文"})
        self.assertEqual(json.loads(target.read_text(encoding="utf-8"))["text"], "中文")
        self.assertEqual([p.name for p in target.parent.iterdir()], ["x.json"])


class ReaderTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        self.path = self.dir / "progress.json"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_missing_half_and_wrong_shape_return_none(self) -> None:
        self.assertIsNone(agent_hud.read_progress_snapshot(self.path))
        for payload in ("", "{", '{"status": "running", "summary": "半截', "[]", '"text"', "null", "\xff\xfe"):
            self.path.write_text(payload, encoding="utf-8")
            self.assertIsNone(agent_hud.read_progress_snapshot(self.path), payload)
        self.path.write_bytes(b"\xff\xfe\x00not utf8")
        self.assertIsNone(agent_hud.read_progress_snapshot(self.path))

    def test_normalizes_bad_individual_fields_without_crashing(self) -> None:
        raw = {
            "status": "exploded",
            "summary": 123,
            "step": "seven",
            "total_steps": -4,
            "project": None,
            "model": ["x"],
            "elapsed_sec": "slow",
            "tokens": None,
            "cache_hit_pct": 250,
            "cost": -2,
            "background_tasks": "many",
            "updated_at": 0,
            "error": None,
            "logs": "第一条\n\n第二条\n" + "x" * 5000,
        }
        self.path.write_text(json.dumps(raw), encoding="utf-8")
        os.utime(self.path, (1_700_000_000, 1_700_000_000))
        snap = agent_hud.read_progress_snapshot(self.path, log_limit=3)
        assert snap is not None
        self.assertEqual(snap["status"], "idle")
        self.assertEqual(snap["summary"], "")  # non-string fields fall back, never raise
        self.assertEqual(snap["step"], 0)
        self.assertEqual(snap["total_steps"], 0)
        self.assertEqual(snap["project"], "")
        self.assertEqual(snap["model"], "")
        self.assertEqual(snap["elapsed_sec"], 0.0)
        self.assertEqual(snap["tokens"], 0)
        self.assertEqual(snap["cache_hit_pct"], 100.0)
        self.assertEqual(snap["cost"], 0.0)
        self.assertEqual(snap["background_tasks"], 0)
        self.assertEqual(snap["updated_at"], 1_700_000_000)
        self.assertEqual(snap["error"], "")
        self.assertEqual(len(snap["logs"]), 3)
        self.assertEqual(snap["logs"][0], "第一条")
        self.assertEqual(snap["logs"][1], "第二条")
        self.assertEqual(len(snap["logs"][2]), 4000)
        self.assertIn("_signature", snap)

    def test_valid_sample_round_trips(self) -> None:
        writer = ProgressWriter(self.path, max_logs=200, config_path=self.dir / "cfg.json")
        writer.update(
            status="running", summary="一句话当前步骤", step=3, total_steps=8,
            project="台风素材库", model="DeepSeek-V4.1-Flash", elapsed_sec=125,
            tokens=123456, cache_hit_pct=94.0, cost=0.42, background_tasks=1,
            updated_at=1_766_500_000, error="", logs=["最近日志1", "最近日志2"],
        )
        snap = agent_hud.read_progress_snapshot(self.path)
        assert snap is not None
        self.assertEqual(snap["status"], "running")
        self.assertEqual(snap["project"], "台风素材库")
        self.assertEqual(snap["model"], "DeepSeek-V4.1-Flash")
        self.assertEqual(snap["cache_hit_pct"], 94.0)
        self.assertEqual(snap["logs"], ["最近日志1", "最近日志2"])
        self.assertEqual(snap["step"], 3)


class PresentationLogicTests(unittest.TestCase):
    def test_visual_state_heartbeat_and_error_priority(self) -> None:
        self.assertEqual(agent_hud.visual_state(None, 1000.0), ("offline", 0.0, False))
        now = 2000.0
        running = {"status": "running", "updated_at": now - 5}
        self.assertEqual(agent_hud.visual_state(running, now), ("running", 5.0, False))
        self.assertEqual(agent_hud.visual_state({"status": "thinking", "updated_at": now - 10}, now), ("thinking", 10.0, False))
        stale_running = {"status": "running", "updated_at": now - 10.5}
        status, age, stale = agent_hud.visual_state(stale_running, now)
        self.assertEqual((status, stale), ("stale", True))
        self.assertAlmostEqual(age, 10.5)
        stale_error = {"status": "error", "updated_at": now - 30}
        self.assertEqual(agent_hud.visual_state(stale_error, now), ("error", 30.0, True))
        self.assertEqual(agent_hud.visual_state({"status": "done", "updated_at": now - 1}, now), ("done", 1.0, False))

    def test_local_summary_prefers_key_sentence_and_truncates_cleanly(self) -> None:
        raw = "好，先看一下目录。现在正在为全部素材生成缩略图并提取音频波形，之后写入索引。"
        summary = agent_hud.local_summarize(raw, "running", [], 20)
        self.assertTrue(summary.startswith("现在正在为全部素材生成"))
        self.assertLessEqual(len(summary), 20)
        self.assertTrue(summary.endswith("…"))

    def test_local_summary_falls_back_to_latest_log_then_status_text(self) -> None:
        self.assertEqual(agent_hud.local_summarize("", "running", ["旧日志", "等待后台任务返回"]), "等待后台任务返回")
        self.assertEqual(agent_hud.local_summarize("", "waiting_background", []), agent_hud.SUMMARY_FALLBACKS["waiting_background"])
        self.assertEqual(agent_hud.local_summarize("", "error", []), "任务执行出错")

    def test_local_summary_bounded_for_long_input(self) -> None:
        for chars in (200, 64, 12, 3, 1):
            out = agent_hud.local_summarize("正在执行" + "非常长的内容" * 80, "running", [], chars)
            self.assertLessEqual(len(out), chars)
            self.assertTrue(out)


class _FakeResponse:
    def __init__(self, payload: dict) -> None:
        self._raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")

    def read(self, _n: int = -1) -> bytes:
        return self._raw

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class HudSettingsTests(unittest.TestCase):
    def _bare_hud(self, log_lines, popup_lines=24):
        hud = object.__new__(agent_hud.AgentHUD)
        hud.cfg = {"log_lines": log_lines, "popup": {"lines": popup_lines}, "opacity": 1.0}
        hud._log_lines = log_lines
        return hud

    def test_menu_log_lines_controls_popup_display_and_ignores_legacy_key(self):
        hud = self._bare_hud(200, popup_lines=24)
        self.assertEqual(hud._popup_display_lines(), 200)
        hud = self._bare_hud(50, popup_lines=24)
        self.assertEqual(hud._popup_display_lines(), 50)
        hud = self._bare_hud(5000, popup_lines=80)
        self.assertEqual(hud._popup_display_lines(), 1000)
        hud = self._bare_hud("bad", popup_lines=24)
        self.assertEqual(hud._popup_display_lines(), 200)

    def test_opacity_selection_updates_config_and_is_clamped(self):
        hud = self._bare_hud(200)
        saved = []
        applied = []
        hud._save_config = lambda *args: saved.append(args) or True
        hud._apply_opacity = lambda: applied.append(hud._opacity)

        class _Var:
            def __init__(self, value):
                self.value = value

            def get(self):
                return self.value

        hud._opacity_var = _Var(85)
        hud._on_opacity_select()
        self.assertEqual(hud._opacity, 0.85)
        self.assertEqual(hud.cfg["opacity"], 0.85)
        self.assertEqual(len(saved), 1)
        self.assertEqual(applied, [0.85])
        hud._opacity_var = _Var(10)
        hud._on_opacity_select()
        self.assertEqual(hud._opacity, 0.5)
        self.assertEqual(applied[-1], 0.5)

    def test_theme_normalizer_clamps_ranges_and_rejects_bad_colors(self):
        theme = agent_hud.normalize_theme({
            "preset": "custom",
            "running": {
                "head": "#d8f4ff", "tail": "not-a-color",
                "fps": 999, "period": 0.01, "trail": 9, "width": "bad", "alpha": -4,
            },
            "waiting": "not-an-object",
        })
        self.assertEqual(theme["preset"], "custom")
        self.assertEqual(theme["running"]["head"], "#D8F4FF")
        self.assertEqual(theme["running"]["tail"], agent_hud.DEFAULT_CONFIG["theme"]["running"]["tail"])
        self.assertEqual(theme["running"]["fps"], 24)
        self.assertEqual(theme["running"]["period"], 0.8)
        self.assertEqual(theme["running"]["trail"], 0.85)
        self.assertEqual(theme["running"]["width"], 3.0)
        self.assertEqual(theme["running"]["alpha"], 0.30)
        # A bad section falls back to the default waiting preset, not an exception.
        self.assertEqual(theme["waiting"], agent_hud.DEFAULT_CONFIG["theme"]["waiting"])

    def test_flow_style_from_theme_maps_statuses_and_colors(self):
        theme = agent_hud.normalize_theme({
            "running": {"head": "#F4C9FF", "tail": "#9D74FF", "fps": 16, "period": 2.2, "trail": 0.32, "width": 3.0, "alpha": 0.9},
        })
        thinking = agent_hud.flow_style_from_theme(theme, "thinking")
        self.assertIsNotNone(thinking)
        self.assertEqual(thinking["head"], (244, 201, 255))
        self.assertEqual(thinking["tail"], (157, 116, 255))
        self.assertEqual(thinking["fps"], 16)
        self.assertEqual(thinking["width"], (1.44, 3.0))
        self.assertIsNone(agent_hud.flow_style_from_theme(theme, "done"))
        self.assertIsNone(agent_hud.flow_style_from_theme(theme, "offline"))
        self.assertIsNotNone(agent_hud.flow_style_from_theme(theme, "waiting_background"))
        self.assertIsNotNone(agent_hud.flow_style_from_theme(theme, "error"))


class FlashSummarizerTests(unittest.TestCase):
    def _cfg(self, **overrides):
        flash = {
            "enabled": True,
            "api_key": "sk-test-secret",
            "base_url": "https://api.deepseek.com",
            "model": "deepseek-chat",
            "timeout_sec": 5.0,
            "min_interval_sec": 3.0,
            "max_chars": 300,
        }
        flash.update(overrides)
        return {"flash": flash}

    def _snapshot(self, logs, status="running", summary="本地原文"):
        return {
            "status": status, "summary": summary, "step": 2, "total_steps": 5,
            "elapsed_sec": 12, "tokens": 500, "cache_hit_pct": 90.0, "cost": 0.01,
            "background_tasks": 0, "updated_at": 1000.0, "error": "", "logs": logs,
        }

    @staticmethod
    def _wait_drain(summarizer: agent_hud.FlashSummarizer, timeout: float = 2.0) -> bool:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if not summarizer._busy and not summarizer._queue.empty():
                return summarizer.drain()
            if summarizer.drain():
                return True
            time.sleep(0.01)
        return False

    def test_disabled_or_missing_key_never_calls_network(self) -> None:
        for cfg in ({"flash": {"enabled": False, "api_key": "sk-test"}}, {"flash": {"enabled": True, "api_key": "  "}}):
            fs = agent_hud.FlashSummarizer(cfg)
            snap = self._snapshot(["正在生成缩略图"])
            key = fs.fingerprint(snap["logs"])
            with mock.patch.object(agent_hud.urllib.request, "urlopen", side_effect=AssertionError("must not call")) as m:
                self.assertEqual(fs.maybe_request(snap, key, 1000.0), 0.0)
                self.assertEqual(m.call_count, 0)
            self.assertFalse(fs.config_ready())
            self.assertIsNone(fs.visible_text(key))

    def test_success_payload_and_local_fallback_shape(self) -> None:
        cfg = self._cfg()
        fs = agent_hud.FlashSummarizer(cfg)
        calls: list[dict] = []

        def fake_urlopen(request, timeout=0):
            calls.append({
                "url": request.full_url,
                "timeout": timeout,
                "auth": request.get_header("Authorization"),
                "ctype": request.get_header("Content-type"),
                "body": json.loads(request.data.decode("utf-8")),
            })
            return _FakeResponse({"choices": [{"message": {"content": "  “整理素材索引，准备导出报告。”  "}}]})

        snap = self._snapshot(["扫描完成", "正在整理素材索引"])
        key = fs.fingerprint(snap["logs"])
        with mock.patch.object(agent_hud.urllib.request, "urlopen", side_effect=fake_urlopen):
            self.assertEqual(fs.maybe_request(snap, key, 1000.0), 0.0)
            self.assertTrue(self._wait_drain(fs))
            self.assertEqual(fs.visible_text(key), "整理素材索引，准备导出报告。")
            self.assertEqual(fs.error_text, "")
            # Same log batch: never requested twice.
            self.assertEqual(fs.maybe_request(snap, key, 1001.0), 0.0)
            time.sleep(0.05)
            self.assertEqual(len(calls), 1)

        self.assertEqual(calls[0]["url"], "https://api.deepseek.com/chat/completions")
        self.assertEqual(calls[0]["auth"], "Bearer sk-test-secret")
        self.assertEqual(calls[0]["body"]["model"], "deepseek-chat")
        self.assertEqual(calls[0]["body"]["max_tokens"], 96)
        self.assertNotIn("sk-test-secret", json.dumps(calls[0]["body"], ensure_ascii=False))
        prompt = calls[0]["body"]["messages"][1]["content"]
        self.assertIn("最近日志（按时间从旧到新）", prompt)
        self.assertIn("正在整理素材索引", prompt)
        self.assertLessEqual(len(prompt.split("最近日志（按时间从旧到新）：")[-1]), 340)
        self.assertEqual(calls[0]["timeout"], 5.0)

    def test_rate_limit_blocks_new_batch_until_interval_and_new_batch_requests_once(self) -> None:
        cfg = self._cfg(min_interval_sec=3.0)
        fs = agent_hud.FlashSummarizer(cfg)
        payloads = iter(["第一批摘要", "第二批摘要"])
        calls = []

        def fake_urlopen(request, timeout=0):
            calls.append(json.loads(request.data.decode("utf-8")))
            return _FakeResponse({"choices": [{"message": {"content": next(payloads)}}]})

        snap1 = self._snapshot(["log batch A"])
        key1 = fs.fingerprint(snap1["logs"])
        snapshot2 = self._snapshot(["log batch B"])
        key2 = fs.fingerprint(snapshot2["logs"])
        with mock.patch.object(agent_hud.urllib.request, "urlopen", side_effect=fake_urlopen):
            fs.maybe_request(snap1, key1, 1000.0)
            self.assertTrue(self._wait_drain(fs))
            self.assertEqual(fs.visible_text(key1), "第一批摘要")

            remaining = fs.maybe_request(snapshot2, key2, 1001.5)
            self.assertGreater(remaining, 1.4)
            self.assertLessEqual(remaining, 1.6)
            time.sleep(0.05)
            self.assertEqual(len(calls), 1)
            self.assertIsNone(fs.visible_text(key2))

            self.assertEqual(fs.maybe_request(snapshot2, key2, 1003.0), 0.0)
            self.assertTrue(self._wait_drain(fs))
            self.assertEqual(len(calls), 2)
            self.assertEqual(fs.visible_text(key2), "第二批摘要")
            # An older successful result is not shown for the new batch key.
            self.assertIsNone(fs.visible_text("some-other-key"))
            self.assertEqual(fs.maybe_request(snapshot2, key2, 1020.0), 0.0)
            time.sleep(0.05)
            self.assertEqual(len(calls), 2)

    def test_http_error_sets_error_and_no_flash_text(self) -> None:
        cfg = self._cfg()
        fs = agent_hud.FlashSummarizer(cfg)
        req = agent_hud.urllib.request.Request("https://api.deepseek.com/chat/completions", data=b"{}")
        err = urllib.error.HTTPError(
            "https://api.deepseek.com/chat/completions", 500, "Server Error", {}, io.BytesIO(b'{"error":{"message":"upstream boom"}}'),
        )
        snap = self._snapshot(["log"])
        key = fs.fingerprint(snap["logs"])
        with mock.patch.object(agent_hud.urllib.request, "urlopen", side_effect=err):
            fs.maybe_request(snap, key, 1000.0)
            self.assertTrue(self._wait_drain(fs))
        self.assertIsNone(fs.visible_text(key))
        self.assertEqual(fs.error_text, "HTTP 500：upstream boom")
        self.assertFalse(fs._busy)

    def test_network_failure_and_timeout_fallback(self) -> None:
        for exc, needle in (
            (urllib.error.URLError("offline"), "网络不可用"),
            (TimeoutError("timed out"), "TimeoutError"),
            (_FakeResponse({"unexpected": True}), "KeyError"),
        ):
            fs = agent_hud.FlashSummarizer(self._cfg())
            snap = self._snapshot(["log"])
            key = fs.fingerprint(snap["logs"])
            if isinstance(exc, Exception):
                cm = mock.patch.object(agent_hud.urllib.request, "urlopen", side_effect=exc)
            else:
                cm = mock.patch.object(agent_hud.urllib.request, "urlopen", return_value=exc)
            with cm:
                fs.maybe_request(snap, key, 1000.0)
                self.assertTrue(self._wait_drain(fs))
            self.assertIsNone(fs.visible_text(key))
            self.assertIn(needle, fs.error_text)
            self.assertNotIn("sk-test-secret", fs.error_text)

    def test_reset_attempt_allows_retry_and_clear_removes_result(self) -> None:
        fs = agent_hud.FlashSummarizer(self._cfg(min_interval_sec=3.0))
        snap = self._snapshot(["log"])
        key = fs.fingerprint(snap["logs"])

        def fake_urlopen(request, timeout=0):
            return _FakeResponse({"choices": [{"message": {"content": "摘要"}}]})

        with mock.patch.object(agent_hud.urllib.request, "urlopen", side_effect=fake_urlopen) as m:
            fs.maybe_request(snap, key, 1000.0)
            self.assertTrue(self._wait_drain(fs))
            self.assertEqual(fs.visible_text(key), "摘要")
            fs.reset_attempt()
            fs.maybe_request(snap, key, 1004.0)
            self.assertTrue(self._wait_drain(fs))
            self.assertEqual(m.call_count, 2)
            fs.clear_result()
            self.assertIsNone(fs.visible_text(key))

    def test_chat_completions_endpoint_not_duplicated(self) -> None:
        cfg = self._cfg(base_url="https://example.test/custom/chat/completions")
        fs = agent_hud.FlashSummarizer(cfg)
        seen = []

        def fake_urlopen(request, timeout=0):
            seen.append(request.full_url)
            return _FakeResponse({"choices": [{"message": {"content": "ok"}}]})

        snap = self._snapshot(["log"])
        key = fs.fingerprint(snap["logs"])
        with mock.patch.object(agent_hud.urllib.request, "urlopen", side_effect=fake_urlopen):
            fs.maybe_request(snap, key, 1000.0)
            self.assertTrue(self._wait_drain(fs))
        self.assertEqual(seen, ["https://example.test/custom/chat/completions"])


class QuietLingerTests(unittest.TestCase):
    """After a task finishes the capsule stays fully visible for the whole linger window."""

    def _app(self, mode: str, delay: float = 8.0):
        app = agent_hud.AgentHUD.__new__(agent_hud.AgentHUD)
        app.cfg = {"quiet": {"mode": mode, "fade_opacity": 0.21, "delay_sec": delay}}
        app._vstatus = "running"
        app._quiet_since = None
        app._quiet_dim = False
        app._quiet_docked = False
        events: list[str] = []

        def dock() -> None:
            events.append("dock")
            app._quiet_docked = True

        def dim() -> None:
            events.append("fade")
            app._quiet_dim = True

        app._enter_quiet_dock = dock
        app._restore_from_quiet_dock = lambda: events.append("restore")
        app._apply_opacity = dim
        return app, events

    def test_hide_mode_waits_full_eight_seconds_after_done(self) -> None:
        app, events = self._app("hide")
        app._update_quiet(100.0)
        self.assertEqual(events, [])
        self.assertIsNone(app._quiet_since)
        app._vstatus = "done"
        app._update_quiet(101.0)
        self.assertEqual(app._quiet_since, 101.0)
        app._update_quiet(108.99)
        self.assertEqual(events, [])
        self.assertFalse(app._quiet_docked)
        app._update_quiet(109.0)
        self.assertEqual(events, ["dock"])
        app._update_quiet(110.0)
        self.assertEqual(events, ["dock"])

    def test_fade_mode_also_waits_and_is_a_single_switch(self) -> None:
        app, events = self._app("fade")
        app._vstatus = "idle"
        app._update_quiet(200.0)
        app._update_quiet(207.9)
        self.assertEqual(events, [])
        app._update_quiet(208.0)
        self.assertEqual(events, ["fade"])
        app._update_quiet(209.0)
        self.assertEqual(events, ["fade"])

    def test_active_task_resets_linger_countdown(self) -> None:
        app, events = self._app("hide")
        app._vstatus = "done"
        app._update_quiet(300.0)
        app._vstatus = "running"
        app._update_quiet(305.0)
        self.assertIsNone(app._quiet_since)
        app._vstatus = "done"
        app._update_quiet(306.0)
        app._update_quiet(313.9)
        self.assertEqual(events, [])
        app._update_quiet(314.0)
        self.assertEqual(events, ["dock"])

    def test_default_config_lingers_eight_seconds(self) -> None:
        self.assertEqual(agent_hud.DEFAULT_CONFIG["quiet"]["delay_sec"], 8.0)


class AlertLinkageTests(unittest.TestCase):
    """The HUD echoes real reminders from the DSH sound-alert bundle."""

    def _write(self, folder: Path, payload) -> Path:
        path = folder / "alert.json"
        text = payload if isinstance(payload, str) else json.dumps(payload)
        path.write_text(text, encoding="utf-8")
        return path

    def _app(self):
        app = agent_hud.AgentHUD.__new__(agent_hud.AgentHUD)
        app._alert = None
        app._alert_dismissed_id = None
        app._base_image = None
        app._flash_hint = ""
        app._summary_mode = "local"
        app._snapshot = None
        app._flash = mock.Mock()
        app._flash_logs_key = ""
        return app

    def test_read_done_ask_clear_and_bad_files(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            folder = Path(td)
            now = 2000.0
            path = self._write(folder, {"version": 1, "kind": "done", "id": "d1", "title": "任务", "message": "跑完了", "at": now - 2})
            alert = agent_hud.read_alert_state(path, now)
            self.assertIsNotNone(alert)
            self.assertEqual((alert["kind"], alert["id"], alert["message"]), ("done", "d1", "跑完了"))
            self._write(folder, {"version": 1, "kind": "ask", "id": "a1", "at": now - 1})
            self.assertEqual(agent_hud.read_alert_state(path, now)["kind"], "ask")
            self._write(folder, {"version": 1, "kind": "clear", "at": now})
            self.assertIsNone(agent_hud.read_alert_state(path, now))
            self._write(folder, '{"kind": "done", "id": ')
            self.assertIsNone(agent_hud.read_alert_state(path, now))
            self._write(folder, {"version": 1, "kind": "done", "id": "old", "at": now - 10000})
            self.assertIsNone(agent_hud.read_alert_state(path, now))
            path.unlink()
            self.assertIsNone(agent_hud.read_alert_state(path, now))

    def test_poll_alert_accepts_new_id_and_respects_dismissal(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            folder = Path(td)
            now = 3000.0
            app = self._app()
            app._alert_path = self._write(folder, {"version": 1, "kind": "done", "id": "d1", "at": now})
            app._poll_alert(now)
            self.assertEqual(app._alert["id"], "d1")
            app._alert_dismissed_id = "d1"
            app._poll_alert(now + 1)
            self.assertIsNone(app._alert)
            self._write(folder, {"version": 1, "kind": "ask", "id": "a2", "at": now + 2})
            app._poll_alert(now + 2)
            self.assertEqual(app._alert["kind"], "ask")
            self._write(folder, {"version": 1, "kind": "clear", "at": now + 3})
            app._poll_alert(now + 3)
            self.assertIsNone(app._alert)

    def test_alert_takes_over_display_and_keeps_hud_awake(self) -> None:
        app = self._app()
        app._alert = {"kind": "done", "id": "d1", "title": "任务", "message": "跑完了", "at": 100.0}
        app._refresh_view_state(100.0)
        self.assertEqual(app._vstatus, "done")
        self.assertEqual(app._title_text(), "任务跑完了")
        self.assertIn("已完成", app._display_summary)
        app._alert = {"kind": "ask", "id": "a1", "title": "问", "message": "等你", "at": 100.0}
        app._refresh_view_state(100.0)
        self.assertEqual(app._vstatus, "waiting_background")
        self.assertEqual(app._title_text(), "有个问题在等你")
        self.assertIn("等你", app._display_summary)


class ColorCustomizationTests(unittest.TestCase):
    def test_normalize_hex_color_accepts_short_formats(self) -> None:
        self.assertEqual(agent_hud.normalize_hex_color("#a1b2c3"), "#A1B2C3")
        self.assertEqual(agent_hud.normalize_hex_color("  ff8800 "), "#FF8800")
        self.assertEqual(agent_hud.normalize_hex_color("#00ffcc"), "#00FFCC")

    def test_normalize_hex_color_rejects_invalid_input(self) -> None:
        for bad in ("", "#FFF", "#GGGGGG", "not-a-color", "#11223344", None, "12345Z"):
            with self.subTest(bad=bad):
                self.assertIsNone(agent_hud.normalize_hex_color(bad))

    def test_custom_colors_survive_theme_normalization(self) -> None:
        theme = agent_hud.normalize_theme({
            "preset": "custom",
            "running": {"head": "#12AB34", "tail": "#FF6600", "fps": 15, "period": 1.5, "trail": 0.5, "width": 3.0, "alpha": 0.95},
        })
        self.assertEqual(theme["running"]["head"], "#12AB34")
        self.assertEqual(theme["running"]["tail"], "#FF6600")
        self.assertEqual(theme["preset"], "custom")
        style = agent_hud.flow_style_from_theme(theme, "running")
        self.assertIsNotNone(style)
        self.assertEqual(style["width"][1], 3.0)
        self.assertEqual(style["head"], (18, 171, 52))
        self.assertEqual(style["tail"], (255, 102, 0))


class SubagentPanelTests(unittest.TestCase):
    """Child-agent rows are optional: old progress files and simple mode are unchanged."""

    def _app(self, rows, mode="detailed", collapsed=False):
        app = agent_hud.AgentHUD.__new__(agent_hud.AgentHUD)
        app._snapshot = {"subagents": rows}
        app._appearance_mode = mode
        app._collapsed = collapsed
        return app

    def test_normalize_subagents_clamps_counts_text_and_bad_values(self) -> None:
        raw = [
            {"id": "a", "name": "worker-a", "label": "做点事", "status": "running",
             "summary": "x" * 400, "steps": 9, "elapsed_sec": 3.5},
            {"id": "a", "name": "duplicate"},
            {"id": "b", "name": "worker-b", "status": "mystery", "steps": -4, "elapsed_sec": -2},
            {"name": "   "},
            {"id": "c", "name": "worker-c", "status": "done"},
            {"id": "d", "name": "worker-d"},
            {"id": "e", "name": "worker-e"},
            {"id": "f", "name": "worker-f"},
            {"id": "g", "name": "worker-g"},
            {"id": "h", "name": "worker-h"},
            {"id": "i", "name": "worker-i"},
        ]
        rows = agent_hud.normalize_subagents(raw)
        self.assertEqual(len(rows), 8)
        self.assertEqual(rows[0]["id"], "a")
        self.assertEqual(len(rows[0]["summary"]), 160)
        self.assertEqual(rows[1]["status"], "idle")
        self.assertEqual(rows[1]["steps"], 0)
        self.assertEqual(rows[1]["elapsed_sec"], 0.0)
        self.assertEqual(agent_hud.normalize_subagents(None), [])

    def test_no_subagents_adds_no_height_and_old_snapshot_stays_valid(self) -> None:
        self.assertEqual(self._app([])._subagent_extra(), 0.0)
        self.assertEqual(self._app(None)._subagent_extra(), 0.0)
        snap = agent_hud.normalize_snapshot({"status": "running", "summary": "旧版数据"})
        self.assertEqual(snap["subagents"], [])

    def test_panel_height_counts_capped_rows(self) -> None:
        rows = [{"id": str(i), "name": f"w{i}", "label": "任务", "status": "done",
                 "summary": "已完成：任务"} for i in range(5)]
        app = self._app(rows)
        expected = (agent_hud.SUBAGENT_GAP + agent_hud.SUBAGENT_PAD_TOP
                    + agent_hud.SUBAGENT_HEADER_H + 3 * agent_hud.SUBAGENT_ROW_H
                    + agent_hud.SUBAGENT_PAD_BOTTOM)
        self.assertEqual(app._subagent_extra(), expected)
        self.assertEqual(self._app(rows[:2])._subagent_extra(), expected - agent_hud.SUBAGENT_ROW_H)
        self.assertEqual(self._app(rows, mode="simple")._subagent_extra(), 0.0)
        self.assertEqual(self._app(rows, collapsed=True)._subagent_extra(), 0.0)

    def test_active_children_sort_ahead_of_finished_when_over_limit(self) -> None:
        rows = [
            {"id": "d1", "name": "done-1", "status": "done", "summary": "已完成：一"},
            {"id": "d2", "name": "done-2", "status": "done", "summary": "已完成：二"},
            {"id": "r1", "name": "run-1", "status": "running", "summary": "正在跑"},
            {"id": "e1", "name": "err-1", "status": "error", "summary": "出错了"},
        ]
        ordered = self._app(rows)._subagent_rows()
        self.assertEqual([r["id"] for r in ordered[:3]], ["r1", "e1", "d1"])


class ShakeDetectorTests(unittest.TestCase):
    """Shake-to-hide gesture: quick reversible sweeps only."""

    def test_fast_horizontal_wiggle_triggers_on_second_reversal(self) -> None:
        det = agent_hud.ShakeDetector()
        fired = [det.update(x, 50, t) for x, t in
                 [(0, 0.00), (18, 0.05), (-18, 0.10), (-18, 0.15), (18, 0.20)]]
        self.assertEqual(fired, [False, False, False, False, True])
        self.assertEqual((det.margin, det.window_sec, det.min_leg, det.reversals), (32.0, 0.5, 16.0, 2))

    def test_straight_pass_through_never_triggers(self) -> None:
        det = agent_hud.ShakeDetector()
        for i in range(40):
            self.assertFalse(det.update(i * 12.0, 40, i * 0.05))

    def test_small_jitter_below_min_leg_never_triggers(self) -> None:
        det = agent_hud.ShakeDetector()
        for i in range(120):
            x = 7.0 if i % 2 else -7.0
            self.assertFalse(det.update(x, 0, i * 0.05))

    def test_slow_oscillation_never_triggers(self) -> None:
        det = agent_hud.ShakeDetector()
        fired = False
        # A triangular wave: 3 px per 50 ms sample, ±18 px amplitude, one leg ~300 ms.
        phase, direction = 0, 1
        for i in range(80):
            x = phase * 3.0
            fired = det.update(x, 0, i * 0.05) or fired
            phase += direction
            if phase >= 6:
                direction = -1
            elif phase <= -6:
                direction = 1
        self.assertFalse(fired)

    def test_fast_vertical_and_diagonal_wiggles_work(self) -> None:
        vertical = agent_hud.ShakeDetector()
        points_v = [(0, 0), (0, 20), (0, -20), (0, 20)]
        self.assertFalse(any(vertical.update(x, y, i * 0.05) for i, (x, y) in enumerate(points_v[:3])))
        self.assertTrue(vertical.update(0, 20, 0.15))
        diagonal = agent_hud.ShakeDetector()
        points_d = [(0, 0), (20, 20), (-20, -20), (20, 20)]
        self.assertFalse(any(diagonal.update(x, y, i * 0.05) for i, (x, y) in enumerate(points_d[:3])))
        self.assertTrue(diagonal.update(20, 20, 0.15))

    def test_pause_between_samples_resets_gesture(self) -> None:
        det = agent_hud.ShakeDetector()
        self.assertFalse(det.update(0, 0, 0.00))
        self.assertFalse(det.update(20, 0, 0.05))
        self.assertFalse(det.update(-20, 0, 0.10))  # first reversal
        # Long gap: previous swing is forgotten, the next samples start afresh.
        self.assertFalse(det.update(20, 0, 0.50))
        self.assertFalse(det.update(-20, 0, 0.55))
        self.assertFalse(det.update(20, 0, 0.60))  # only one reversal after reset
        self.assertTrue(det.update(20, 0, 0.65) is False)  # duplicate point: no new leg

    def test_two_reversals_too_far_apart_do_not_trigger(self) -> None:
        det = agent_hud.ShakeDetector()
        # The first reversal confirms at t=0.10. The pointer then holds still
        # (samples keep arriving, so this is not a sampling gap) until t=0.60;
        # the second reversal at t=0.65 is outside the 0.50 s window.
        self.assertFalse(det.update(0, 0, 0.00))
        self.assertFalse(det.update(20, 0, 0.05))
        fired = det.update(0, 0, 0.10)  # confirm #1
        for i in range(11, 13):
            self.assertFalse(fired)
            fired = det.update(0, 0, i * 0.05)
        self.assertFalse(fired)
        self.assertFalse(det.update(40, 0, 0.65))  # confirm #2 arrives too late

    def test_zone_monitor_hides_inside_and_restores_only_after_leaving_halo(self) -> None:
        app = agent_hud.AgentHUD.__new__(agent_hud.AgentHUD)
        app._closing = False
        app._shake_hidden = False
        app._shake_hide_rect = None
        app._shake_zone_ref = None
        app._shake_detector = agent_hud.ShakeDetector()
        app._scale = 1.0
        app.x, app.y, app.width, app.height = 100, 100, 200, 100
        app._shake_should_ignore = lambda: False  # type: ignore[method-assign]
        events = []
        def fake_hide(rect):
            events.append(("hide", rect))
            app._shake_hidden = True
            m = agent_hud.SHAKE_MARGIN
            app._shake_hide_rect = (rect[0] - m, rect[1] - m, rect[2] + m, rect[3] + m)
        def fake_restore():
            events.append(("restore",))
            app._shake_hidden = False
            app._shake_hide_rect = None
            app._shake_detector.reset()
        app._enter_shake_hide = fake_hide  # type: ignore[method-assign]
        app._restore_from_shake_hide = fake_restore  # type: ignore[method-assign]
        # Far outside halo: nothing.
        with mock.patch.object(agent_hud, "_get_cursor_pos", return_value=(0, 0)):
            app._update_shake_monitor()
        self.assertEqual(events, [])
        # Straight fast pass across the halo never hides.
        with mock.patch.object(agent_hud.time, "monotonic", side_effect=[i * 0.05 for i in range(20)]):
            for x in (140, 170, 200, 230, 260, 290):
                with mock.patch.object(agent_hud, "_get_cursor_pos", return_value=(x, 150)):
                    app._update_shake_monitor()
        self.assertFalse(app._shake_hidden)
        # Wiggle over the HUD: two reversals in 150 ms hides it.
        with mock.patch.object(agent_hud.time, "monotonic", side_effect=[i * 0.05 for i in range(20)]):
            for x in (150, 175, 125, 175):
                with mock.patch.object(agent_hud, "_get_cursor_pos", return_value=(x, 150)):
                    app._update_shake_monitor()
        self.assertTrue(app._shake_hidden)
        self.assertEqual(events[0][0], "hide")
        # Still inside the expanded halo (within 32 px of the rect edge): stays hidden.
        for x, y in ((129, 150), (68, 68), (332, 232)):
            with mock.patch.object(agent_hud, "_get_cursor_pos", return_value=(x, y)):
                app._update_shake_monitor()
        self.assertTrue(app._shake_hidden)
        # Leaving the halo brings it back exactly once.
        with mock.patch.object(agent_hud, "_get_cursor_pos", return_value=(67, 150)):
            app._update_shake_monitor()
        self.assertFalse(app._shake_hidden)
        self.assertEqual([e[0] for e in events], ["hide", "restore"])
        with mock.patch.object(agent_hud, "_get_cursor_pos", return_value=(0, 0)):
            app._update_shake_monitor()
        self.assertEqual([e[0] for e in events], ["hide", "restore"])


class ShakeGuardTests(unittest.TestCase):
    def _idle_app(self):
        app = agent_hud.AgentHUD.__new__(agent_hud.AgentHUD)
        app._closing = False
        app._press = None
        app._dragging = False
        app._menu_active = False
        app._settings_dialog = None
        app._flash_dialog = None
        app._popup_open = lambda: False
        return app

    def test_active_interactions_disable_shake(self) -> None:
        app = self._idle_app()
        with mock.patch.object(agent_hud._user32, "GetAsyncKeyState", create=True, return_value=0):
            self.assertFalse(app._shake_should_ignore())
            app._press = (10, 10, "bar")
            self.assertTrue(app._shake_should_ignore())
            app._press = None
            app._dragging = True
            self.assertTrue(app._shake_should_ignore())
            app._dragging = False
            app._menu_active = True
            self.assertTrue(app._shake_should_ignore())
            app._menu_active = False
            app._popup_open = lambda: True
            self.assertTrue(app._shake_should_ignore())
            app._popup_open = lambda: False
            with mock.patch.object(agent_hud._user32, "GetAsyncKeyState", create=True, side_effect=[0x8000, 0]):
                self.assertTrue(app._shake_should_ignore())
            with mock.patch.object(agent_hud._user32, "GetAsyncKeyState", create=True, side_effect=[0, 0x8000]):
                self.assertTrue(app._shake_should_ignore())

    def test_restore_rerenders_and_rearms_the_glow_animation(self) -> None:
        app = self._idle_app()
        calls: list[str] = []
        app._shake_hidden = True
        app._shake_hide_rect = (0, 0, 10, 10)
        app._shake_zone_ref = (0, 0, 10, 10)
        app._shake_detector = mock.Mock()
        app._qlog = lambda message: None
        app.root = mock.Mock()
        app.width = 10
        app.height = 10
        app.x = 0
        app.y = 0
        app.hwnd = 0
        app._base_image = object()
        app._last_view_key = object()
        app._render_base = lambda: calls.append("render")
        app._sync_animation = lambda: calls.append("sync")
        app._restore_from_shake_hide()
        self.assertFalse(app._shake_hidden)
        self.assertEqual(calls, ["render", "sync"])
        app.root.deiconify.assert_called_once()


class ShakeConfigTests(unittest.TestCase):
    def test_defaults_are_kept_when_shake_section_is_missing(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            cfg = agent_hud.load_config(Path(d) / "missing.json")
        self.assertEqual(cfg["shake"], {"enabled": True, "leg_px": 16.0, "window_sec": 0.5, "margin_px": 32.0})

    def test_shake_values_are_clamped(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "config.json"
            p.write_text(json.dumps({"shake": {"enabled": False, "leg_px": 1, "window_sec": 9, "margin_px": 999}}), encoding="utf-8")
            cfg = agent_hud.load_config(p)
        self.assertEqual(cfg["shake"], {"enabled": False, "leg_px": 8.0, "window_sec": 1.0, "margin_px": 80.0})

    def test_apply_shake_config_rebuilds_detector_and_disabling_restores(self) -> None:
        app = agent_hud.AgentHUD.__new__(agent_hud.AgentHUD)
        app.cfg = {"shake": {"enabled": True, "leg_px": 24.0, "window_sec": 0.8, "margin_px": 50.0}}
        app._shake_hidden = False
        app._shake_zone_ref = (1, 2, 3, 4)
        events: list[str] = []
        app._restore_from_shake_hide = lambda: events.append("restore")
        app._apply_shake_config()
        self.assertEqual(app._shake_detector.min_leg, 24.0)
        self.assertEqual(app._shake_detector.window_sec, 0.8)
        self.assertEqual(app._shake_detector.margin, 50.0)
        self.assertIsNone(app._shake_zone_ref)
        app.cfg["shake"] = {"enabled": False, "leg_px": 24.0, "window_sec": 0.8, "margin_px": 50.0}
        app._shake_hidden = True
        app._apply_shake_config()
        self.assertEqual(events, ["restore"])
        self.assertFalse(app._shake_enabled)


if __name__ == "__main__":
    unittest.main(verbosity=2)
