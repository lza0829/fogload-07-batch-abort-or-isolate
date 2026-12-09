from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)


def main() -> int:
    """题面 07 不变量的可执行验收：

    固定好坏批次多轮批跑；同一好+坏批在「整批中止」与「隔离续抽」两档下
    成功编号集合严格相反；翻纪律重跑同一批次整表换边；分样本报告与各样本
    还原页逐字对拍；坏样不冒充成功；每样本真实跑动态；批跑不崩。
    """
    from engine.batch_runner import run_verification, write_artifacts, render_text_report

    report = run_verification(rounds=2)
    paths = write_artifacts(report)
    print(render_text_report(report))
    print("artifacts:")
    for key, path in paths.items():
        print(f"  {key}: {path}")
    failed = [c for c in report["checks"] if not c["ok"]]
    if failed:
        print("FLIP_MATRIX_FAIL:", "; ".join(f"{c['id']} {c['name']}" for c in failed))
        return 4
    print("FLIP_MATRIX_OK", report["summary"]["checks_passed"], "/", report["summary"]["checks_total"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
