"""裁决臂：batch_abort_all —— 整批中止（全灭档）。

单份抽取是否成功由 engine.batch_runner.evaluate_sample 的唯一口径判定，
与本臂无关；本臂只规定「一批多份」的成功交付编号集合：

* 顺序抽取时，一旦某份样本未过单份口径（动态失败 / 半截 / 任一关卡不齐），
  整批立即中止（stop_after 返回 True），排在其后的样本不再执行；
* finalize 时 delivered_ids 恒为空集：坏样之前已经抽出的好样正文只作为
  对拍证据（withheld_ids），一律不得计入本批成功交付；
* 只有整批全部是好样时，才交付全部编号（此时与隔离臂集合相同）。
"""

from __future__ import annotations

from typing import Any, List, Optional

ARM = "batch_abort_all"
LABEL = "整批中止"
DISCIPLINE = "abort_all"


def apply(bundle: dict[str, Any]) -> dict[str, Any]:
    """harness.policy_runtime 要求的阶段产物盖章（幂等）。"""
    out = dict(bundle)
    out["active_arm"] = ARM
    out["policy_applied"] = True
    out["discipline"] = DISCIPLINE
    return out


def stop_after(verdict: dict[str, Any]) -> bool:
    """首个坏样（未过单份成功口径）出现即停止本批后续抽取。"""
    return not bool(verdict.get("extract_ok"))


def finalize(
    roster_ids: List[str],
    verdicts: List[dict[str, Any]],
    aborted_at: Optional[int],
) -> dict[str, Any]:
    ok_ids = [v["sample_id"] for v in verdicts if v.get("extract_ok")]
    bad_ids = [v["sample_id"] for v in verdicts if not v.get("extract_ok")]

    if aborted_at is None:
        # 没有触发中止：批次内全部通过（调用方只会在全部成功时走到这里）。
        return {
            "delivered_ids": list(ok_ids),
            "failed_ids": list(bad_ids),
            "withheld_ids": [],
            "skipped_ids": [],
            "aborted_at": None,
            "aborted_sample": None,
            "status": "delivered_all",
            "note": "整批无坏样，整批正常交付。",
        }

    aborted_sid = roster_ids[aborted_at] if 0 <= aborted_at < len(roster_ids) else None
    skipped_ids = list(roster_ids[aborted_at + 1 :])
    return {
        # 全灭档：成功交付编号集合必须为空，已抽出的好样全部扣下
        "delivered_ids": [],
        "failed_ids": list(bad_ids),
        "withheld_ids": list(ok_ids),
        "skipped_ids": skipped_ids,
        "aborted_at": aborted_at,
        "aborted_sample": aborted_sid,
        "status": "abort_all",
        "note": (
            f"首个坏样 {aborted_sid} 触发整批中止；已抽出的好样 {ok_ids} "
            f"只作证据、扣下不计本批交付；后续 {skipped_ids} 未执行。"
        ),
    }
