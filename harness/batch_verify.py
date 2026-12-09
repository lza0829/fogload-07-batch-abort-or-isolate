#!/usr/bin/env python3
"""题面验收入口：固定好坏批次多轮批跑 + 双纪律翻边对拍。

用法：
    python3 harness/batch_verify.py [--rounds 3] [--no-write]
退出码 0 表示题面全部不变量成立；非 0 表示有对拍失败。
证据写入 data/batch_reports/（batch_ledger.json / per_sample_crosscheck.csv / batch_report.md）。
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)

from engine.batch_runner import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
