#!/usr/bin/env python3
"""夜间长稳压测纯本地数据记录脚本（零 Agent/LLM 消耗）。

周期采集：
1. astrbot-dev SQLite (data_v4.db) 中的 provider_stats（Token 消耗、前缀缓存命中率、单轮延迟）
2. conversations 表中假人会话体积（字节数、消息数、轮数）
3. astrbot-dev 容器 CPU/内存及近 1 分钟 ERROR/WARNING/APITimeoutError 计数

输出：
- logs/soak_monitor/metrics_<start>.jsonl
- logs/soak_monitor/summary_<start>.csv
- logs/soak_monitor/soak_monitor.pid
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import signal
import sqlite3
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

DEFAULT_DB = Path("/home/supdriver/bluefish/data_dev/data_v4.db")
DEFAULT_OUT_DIR = Path(__file__).resolve().parent.parent / "logs" / "soak_monitor"
CONTAINER_NAME = "astrbot-dev"

_STOP_REQUESTED = False


def _handle_signal(signum: int, _frame: Any) -> None:
    global _STOP_REQUESTED
    _STOP_REQUESTED = True


def _connect_ro(db_path: Path) -> sqlite3.Connection:
    try:
        return sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=5.0)
    except sqlite3.OperationalError:
        return sqlite3.connect(f"file:{db_path}?mode=ro&immutable=1", uri=True, timeout=5.0)


def _query_db_metrics(db_path: Path, since_id: int) -> dict[str, Any]:
    out: dict[str, Any] = {
        "db_ok": False,
        "since_id": since_id,
        "max_id": since_id,
        "calls_since_start": 0,
        "delta_calls": 0,
        "input_other": 0,
        "input_cached": 0,
        "output_tokens": 0,
        "cache_hit_pct": 0.0,
        "avg_latency_sec": 0.0,
        "max_latency_sec": 0.0,
        "last_call_cached": 0,
        "last_call_other": 0,
        "conv_bytes": 0,
        "conv_msgs": 0,
        "conv_turns": 0,
    }
    if not db_path.exists():
        return out

    conn = _connect_ro(db_path)
    try:
        cur = conn.cursor()
        row = cur.execute(
            """
            SELECT
                COUNT(*),
                COALESCE(MAX(id), ?),
                COALESCE(SUM(token_input_other), 0),
                COALESCE(SUM(token_input_cached), 0),
                COALESCE(SUM(token_output), 0),
                COALESCE(AVG(CASE WHEN end_time > start_time THEN end_time - start_time END), 0),
                COALESCE(MAX(CASE WHEN end_time > start_time THEN end_time - start_time END), 0)
            FROM provider_stats
            WHERE umo LIKE 'angelavatar:%' AND id > ?
            """,
            (since_id, since_id),
        ).fetchone()
        if row:
            calls, max_id, in_other, in_cached, out_tok, avg_lat, max_lat = row
            total_in = int(in_other) + int(in_cached)
            out["calls_since_start"] = int(calls)
            out["max_id"] = int(max_id or since_id)
            out["input_other"] = int(in_other)
            out["input_cached"] = int(in_cached)
            out["output_tokens"] = int(out_tok)
            out["cache_hit_pct"] = round((in_cached / total_in * 100.0), 2) if total_in > 0 else 0.0
            out["avg_latency_sec"] = round(float(avg_lat or 0.0), 2)
            out["max_latency_sec"] = round(float(max_lat or 0.0), 2)

        last_row = cur.execute(
            """
            SELECT token_input_other, token_input_cached
            FROM provider_stats
            WHERE umo LIKE 'angelavatar:%'
            ORDER BY id DESC LIMIT 1
            """
        ).fetchone()
        if last_row:
            out["last_call_other"] = int(last_row[0] or 0)
            out["last_call_cached"] = int(last_row[1] or 0)

        conv_rows = cur.execute(
            "SELECT content FROM conversations WHERE user_id LIKE 'angelavatar:%'"
        ).fetchall()
        total_bytes = 0
        total_msgs = 0
        total_turns = 0
        for (raw_content,) in conv_rows:
            if not raw_content:
                continue
            total_bytes += len(raw_content.encode("utf-8", errors="ignore"))
            try:
                msgs = json.loads(raw_content)
                if isinstance(msgs, list):
                    total_msgs += len(msgs)
                    total_turns += sum(1 for m in msgs if isinstance(m, dict) and m.get("role") == "user")
            except json.JSONDecodeError:
                pass
        out["conv_bytes"] = total_bytes
        out["conv_msgs"] = total_msgs
        out["conv_turns"] = total_turns
        out["db_ok"] = True
    finally:
        conn.close()
    return out


def _get_initial_max_id(db_path: Path) -> int:
    if not db_path.exists():
        return 0
    try:
        conn = _connect_ro(db_path)
        try:
            row = conn.execute(
                "SELECT COALESCE(MAX(id), 0) FROM provider_stats WHERE umo LIKE 'angelavatar:%'"
            ).fetchone()
            return int(row[0]) if row else 0
        finally:
            conn.close()
    except Exception:
        return 0


def _query_docker_metrics(container: str, log_window_sec: int) -> dict[str, Any]:
    out: dict[str, Any] = {
        "docker_ok": False,
        "cpu_pct": "",
        "mem_usage": "",
        "mem_pct": "",
        "err_lines": 0,
        "timeout_lines": 0,
    }
    try:
        res = subprocess.run(
            [
                "docker",
                "stats",
                "--no-stream",
                "--format",
                "{{.CPUPerc}}|{{.MemUsage}}|{{.MemPerc}}",
                container,
            ],
            capture_output=True,
            text=True,
            timeout=8,
        )
        if res.returncode == 0 and res.stdout.strip():
            parts = res.stdout.strip().splitlines()[0].split("|")
            if len(parts) == 3:
                out["cpu_pct"], out["mem_usage"], out["mem_pct"] = parts
                out["docker_ok"] = True
    except Exception:
        pass

    try:
        res = subprocess.run(
            ["docker", "logs", "--since", f"{log_window_sec}s", container],
            capture_output=True,
            text=True,
            timeout=8,
        )
        combined = (res.stdout or "") + "\n" + (res.stderr or "")
        for line in combined.splitlines():
            low = line.lower()
            if "apitimeouterror" in low or "timed out" in low:
                out["timeout_lines"] += 1
            elif "[error]" in low or "traceback" in low or "exception" in low:
                out["err_lines"] += 1
    except Exception:
        pass
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description="AngelAvatar 夜间长稳离线数据记录脚本")
    parser.add_argument("--interval", type=int, default=60, help="采样间隔秒数（默认 60）")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB, help="AstrBot data_v4.db 路径")
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR, help="日志输出目录")
    parser.add_argument("--container", type=str, default=CONTAINER_NAME, help="Docker 容器名")
    parser.add_argument("--once", action="store_true", help="仅采样一次并退出（用于自检）")
    args = parser.parse_args()

    signal.signal(signal.SIGTERM, _handle_signal)
    signal.signal(signal.SIGINT, _handle_signal)

    args.out_dir.mkdir(parents=True, exist_ok=True)
    ts_tag = datetime.now().strftime("%Y%m%d_%H%M%S")
    jsonl_path = args.out_dir / f"metrics_{ts_tag}.jsonl"
    csv_path = args.out_dir / f"summary_{ts_tag}.csv"
    pid_path = args.out_dir / "soak_monitor.pid"

    pid_path.write_text(str(os.getpid()), encoding="utf-8")
    baseline_id = _get_initial_max_id(args.db)
    prev_calls = 0

    csv_fields = [
        "timestamp",
        "calls_since_start",
        "delta_calls",
        "input_other",
        "input_cached",
        "output_tokens",
        "cache_hit_pct",
        "avg_latency_sec",
        "max_latency_sec",
        "last_call_other",
        "last_call_cached",
        "conv_bytes",
        "conv_msgs",
        "conv_turns",
        "cpu_pct",
        "mem_usage",
        "timeout_lines",
        "err_lines",
    ]
    with csv_path.open("w", newline="", encoding="utf-8") as f:
        csv.DictWriter(f, fieldnames=csv_fields).writeheader()

    try:
        while not _STOP_REQUESTED:
            now_iso = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            try:
                db_m = _query_db_metrics(args.db, baseline_id)
            except Exception as exc:
                db_m = {"db_ok": False, "db_err": str(exc), "calls_since_start": prev_calls}

            cur_calls = int(db_m.get("calls_since_start", prev_calls))
            db_m["delta_calls"] = max(0, cur_calls - prev_calls)
            prev_calls = cur_calls

            doc_m = _query_docker_metrics(args.container, args.interval + 5)
            record = {"timestamp": now_iso, **db_m, **doc_m}

            with jsonl_path.open("a", encoding="utf-8") as jf:
                jf.write(json.dumps(record, ensure_ascii=False) + "\n")

            with csv_path.open("a", newline="", encoding="utf-8") as cf:
                writer = csv.DictWriter(cf, fieldnames=csv_fields)
                writer.writerow({k: record.get(k, "") for k in csv_fields})

            if args.once:
                break

            for _ in range(max(1, args.interval)):
                if _STOP_REQUESTED:
                    break
                time.sleep(1)
    finally:
        if pid_path.exists() and pid_path.read_text(encoding="utf-8").strip() == str(os.getpid()):
            pid_path.unlink(missing_ok=True)

    return 0


if __name__ == "__main__":
    sys.exit(main())
