"""裁决臂：batch_isolate_bad —— 隔离续抽（只踢坏样档）。

单份抽取口径与 batch_abort_all 完全相同（见 engine.batch_runner.evaluate_sample），
纪律翻转只改变批交付账本：

* 批次始终跑完所有样本（stop_after 恒 False），坏样逐个隔离并记失败；
* 每份过单份口径的好样各自交付，delivered_ids = 全部好样编号（保持批次顺序）；
* 坏样正文绝不进入 delivered，也不得冒充成功正文；
* 合取允许分样本部分通过：混合批次状态为 partial_isolated，批跑本身不崩。
"""

from __future__ import annotations

from typing import Any, List, Optional

ARM = "batch_isolate_bad"
LABEL = "隔离续抽"
DISCIPLINE = "isolate_bad"


def apply(bundle: dict[str, Any]) -> dict[str, Any]:
    """harness.policy_runtime 要求的阶段产物盖章（幂等）。"""
    out = dict(bundle)
    out["active_arm"] = ARM
    out["policy_applied"] = True
    out["discipline"] = DISCIPLINE
    return out


def stop_after(verdict: dict[str, Any]) -> bool:
    """坏样只隔离、不中止：无论单份成败都继续抽完本批。"""
    return False


def finalize(
    roster_ids: List[str],
    verdicts: List[dict[str, Any]],
    aborted_at: Optional[int],
) -> dict[str, Any]:
    by_id = {v["sample_id"]: v for v in verdicts}
    delivered_ids = [
        sid for sid in roster_ids
        if sid in by_id and bool(by_id[sid].get("extract_ok"))
    ]
    failed_ids = [
        sid for sid in roster_ids
        if sid in by_id and not bool(by_id[sid].get("extract_ok"))
    ]
    missing_ids = [sid for sid in roster_ids if sid not in by_id]
    if failed_ids or missing_ids:
        status = "partial_isolated" if delivered_ids else "all_failed"
        note = (
            f"坏样 {failed_ids + missing_ids} 已隔离记失败；"
            f"好样 {delivered_ids} 各自交付，合取按样本部分通过。"
        )
    else:
        status = "delivered_all"
        note = "整批全部样本通过，全部交付。"
    return {
        "delivered_ids": delivered_ids,
        "failed_ids": failed_ids,
        "withheld_ids": [],
        "skipped_ids": list(missing_ids),
        "aborted_at": None,
        "aborted_sample": None,
        "status": status,
        "note": note,
    }
