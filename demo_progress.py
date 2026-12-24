#!/usr/bin/env python3
"""Agent HUD 模拟写入端：running → waiting_background → done。

用法：
    python demo_progress.py                 # 跑一轮（约 15 秒）
    python demo_progress.py --loops 0       # 循环演示，Ctrl+C 停止
    python demo_progress.py --progress D:\\tmp\\progress.json
"""

from __future__ import annotations

import argparse
import sys
import time

from progress_writer import ProgressWriter

TARGET_TOKENS = 123456
PROJECT = "台风素材库"
MODEL = "DeepSeek-V4.1-Flash"

# (等待秒数, status, step, 摘要, 累计 tokens, cache_hit_pct, background_tasks, [新日志])
FRAMES = [
    (0.0, "running", 1, "读取工作区配置，准备任务上下文", 1280, 86.0, 0,
     ["启动任务：台风素材库 · 8 个步骤", "扫描工作区：找到 48 个素材文件"]),
    (0.8, "thinking", 2, "规划素材整理步骤，生成文件命名规则", 3080, 91.5, 0,
     ["思考中：合并重复素材，统一命名规则"]),
    (0.8, "running", 3, "运行命令：为 48 张云图批量生成缩略图", 5480, 92.4, 1,
     ["运行命令：python build_thumbnails.py --workers 2", "后台任务已提交：thumbnail-worker"]),
    (1.2, "waiting_background", 3, "等待后台生成缩略图（0/48）", 5600, 92.5, 1,
     ["等待后台任务：thumbnail-worker 已启动"]),
    (1.4, "waiting_background", 3, "等待后台生成缩略图（24/48）", 5696, 92.5, 1,
     ["后台进度：24 / 48 张缩略图"]),
    (1.4, "waiting_background", 3, "等待后台生成缩略图（48/48）", 5792, 92.5, 1,
     ["后台进度：48 / 48 张缩略图"]),
    (1.0, "running", 4, "后台任务完成，校验缩略图与素材元数据", 8992, 93.3, 0,
     ["后台任务完成：thumbnail-worker 退出码 0", "校验素材元数据：48 / 48 通过"]),
    (0.9, "thinking", 5, "分析重复素材并核对索引", 14192, 94.0, 0,
     ["思考中：比对素材指纹，生成去重建议"]),
    (0.9, "running", 6, "写入素材索引 materials.json", 20592, 94.1, 0,
     ["写入索引：materials.json（48 条记录）"]),
    (0.9, "running", 7, "导出项目摘要与验收清单", 28640, 94.2, 0,
     ["导出报告：preview_report.md"]),
    (0.9, "thinking", 7, "复查导出结果，整理最终交付清单", 39712, 94.3, 0,
     ["复查中：核对导出文件与命名规则"]),
    (0.9, "running", 8, "打包交付文件并清理临时目录", 52880, 94.4, 0,
     ["打包：台风素材库_交付包.zip"]),
    (0.9, "running", 8, "清理临时文件，检查交付包完整性", 68744, 94.4, 0,
     ["清理临时文件：已删除 12 个中间文件"]),
    (0.9, "thinking", 8, "生成最终说明并核对交付清单", 86520, 94.3, 0,
     ["思考中：生成最终说明与校验摘要"]),
    (0.9, "running", 8, "正在写入最终结果", 104296, 94.1, 0,
     ["写入最终结果：交付清单已生成"]),
    (0.9, "running", 8, "复制交付包到输出目录", 118400, 94.0, 0,
     ["复制交付包：output/台风素材库_交付包.zip"]),
    (1.0, "done", 8, "整理完成：48 个素材已生成索引", TARGET_TOKENS, 94.0, 0,
     ["任务完成：8 / 8 步 · 缓存命中率 94.0%"]),
]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Agent HUD 模拟写入端：running → waiting_background → done")
    parser.add_argument("--progress", help="progress.json 路径（默认跟随配置 / %%APPDATA%%）")
    parser.add_argument("--config", help="config.json 路径")
    parser.add_argument("--max-logs", type=int, help="日志保留上限（省略时跟随 HUD 日志行数）")
    parser.add_argument("--loops", type=int, default=1, help="跑几轮；0 = 一直循环（默认 1）")
    parser.add_argument("--speed", type=float, default=1.0, help="节奏倍率，1.0 为原速；2.0 快一倍")
    parser.add_argument("--quiet", action="store_true", help="不打印每步进度")
    args = parser.parse_args(argv)
    if args.loops < 0:
        parser.error("--loops 不能为负数")
    if not 0.05 <= args.speed <= 20:
        parser.error("--speed 需在 0.05 ~ 20 之间")

    writer = ProgressWriter(args.progress, max_logs=args.max_logs, config_path=args.config)
    print(f"Agent HUD 模拟写入 → {writer.path}", flush=True)
    print("流程：running → thinking → waiting_background → done，Ctrl+C 停止", flush=True)
    loop = 0
    try:
        while args.loops == 0 or loop < args.loops:
            loop += 1
            started = time.monotonic()
            writer.apply(
                {
                    "status": "running",
                    "summary": "准备启动模拟任务…",
                    "step": 0,
                    "total_steps": 8,
                    "project": PROJECT,
                    "model": MODEL,
                    "elapsed_sec": 0.0,
                    "tokens": 0,
                    "cache_hit_pct": 0.0,
                    "cost": 0.0,
                    "background_tasks": 0,
                    "error": "",
                    "logs": [],
                }
            )
            print(f"\n── 第 {loop} 轮（{'循环' if args.loops == 0 else f'共 {args.loops} 轮'}）──", flush=True)
            for index, frame in enumerate(FRAMES):
                wait, status, step, summary, tokens, cache, background, logs = frame
                if wait > 0:
                    time.sleep(wait / args.speed)
                elapsed = round(time.monotonic() - started, 1)
                cost = round(0.42 * tokens / TARGET_TOKENS, 3)
                writer.apply(
                    {
                        "status": status,
                        "summary": summary,
                        "step": step,
                        "elapsed_sec": elapsed,
                        "tokens": tokens,
                        "cache_hit_pct": cache,
                        "cost": cost,
                        "background_tasks": background,
                        "error": "",
                    },
                    append_logs=logs,
                )
                if not args.quiet:
                    print(f"  [{elapsed:5.1f}s] {status:<18} {step}/8  {summary}", flush=True)
    except KeyboardInterrupt:
        print("\n已停止模拟写入（不会自动把状态改成 done）。", flush=True)
        return 0
    print("\n模拟完成：状态已置为 done。", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
