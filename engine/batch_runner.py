"""合取批跑：固定好坏批次 × 双纪律臂的交付账与对拍。

这是主题 07（07-batch-abort-or-isolate）的裁决核心。

单份抽取成功的唯一口径（evaluate_sample，不随纪律臂切换、不许偷换）：
  1. 真实跑动态：run_dynamic 每次都真的拉起样本子进程，退出码为 0 且迹中抓到 PAYLOAD；
     —— 任何样本不跑动态就不可能过这一关；
  2. 静态扫读失败面成立（明文/关键点均未被静态命中）；
  3. 荷载还原正文与该样本的「还原页」samples/expected/<id>.json 的 payload_text 逐字一致；
  4. 动态关键点覆盖期望集合。
  四条全过才算该样本本份抽取成功；坏样（动态失败 / 半截截断）必然在 1/3/4 上落榜，
  其正文永远不得冒充成功正文。

纪律臂只决定「本批成功交付样本编号集合」delivered_ids：
  batch_abort_all    遇首个坏样立即中止，delivered_ids 恒为空；
                     坏样之前已抽出的好样正文只作证据（withheld_ids），不计交付；
  batch_isolate_bad  跑完整批，坏样隔离记失败，好样各自交付，允许分样本部分通过。

本模块只纳入两类坏样：dynamic_failure（动态失败）与 truncated_extract（半截）。
迹缓冲顶穿、校验失败隔离是其他议题，明确不并进来。
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import importlib
import json
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from engine.catalog import get_sample
from engine.dial_store import read_dial, topic, write_dial
from engine.dynamic_trace import run_dynamic
from engine.keypoint import compare_keypoints
from engine.paths import ROOT
from engine.payload_recover import recover
from engine.static_scan import scan_sample

REPORT_DIR = ROOT / "data" / "batch_reports"

ABORT_ARM = "batch_abort_all"
ISOLATE_ARM = "batch_isolate_bad"
ARMS: List[str] = [ABORT_ARM, ISOLATE_ARM]

# 固定批次矩阵：编号与构成长期不变，多轮批跑反复使用同一批。
# 坏样位置刻意覆盖「夹在中间」（题面 canonical）与「垫在末尾」（好样已抽出）。
FIXED_BATCHES: List[Dict[str, Any]] = [
    {
        "batch_id": "B01-full-good",
        "title": "全好基线批",
        "ids": ["alpha", "beta"],
        "kind": "all_good",
        "note": "两份都是好样：两条纪律的交付集合应当相同。",
    },
    {
        "batch_id": "B02-mid-cut",
        "title": "中段夹半截坏样",
        "ids": ["alpha", "bad_cut", "beta"],
        "kind": "mixed",
        "note": "好样 alpha 在前、半截坏样 bad_cut 居中、好样 beta 在后。",
    },
    {
        "batch_id": "B03-mid-dyn",
        "title": "中段夹动态失败坏样",
        "ids": ["beta", "bad_dyn", "alpha"],
        "kind": "mixed",
        "note": "换顺序：动态失败坏样 bad_dyn 居中，两侧为好样。",
    },
    {
        "batch_id": "B04-bad-tail",
        "title": "坏样垫末尾",
        "ids": ["alpha", "beta", "bad_dyn"],
        "kind": "mixed",
        "note": "两份好样都已抽出后才碰到坏样，直接检验「已抽出好样不得算交付」。",
    },
    {
        "batch_id": "B05-all-bad",
        "title": "全坏对照批",
        "ids": ["bad_dyn", "bad_cut"],
        "kind": "all_bad",
        "note": "两类坏样同批：隔离档交付集合也为空，作为边界对照。",
    },
]

FIXED_BATCHES_BY_ID: Dict[str, Dict[str, Any]] = {b["batch_id"]: b for b in FIXED_BATCHES}


# --------------------------------------------------------------------------- #
# 单份抽取：唯一成功口径
# --------------------------------------------------------------------------- #

def _sha256_text(text: str) -> Optional[str]:
    if text is None or text == "":
        return None
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def evaluate_sample(sample_id: str) -> Dict[str, Any]:
    """对一份样本跑完整四关，返回可核的分样本结论。任何异常都落成失败结论。"""
    verdict: Dict[str, Any] = {
        "sample_id": sample_id,
        "name": sample_id,
        "fault": None,
        "deliverable_by_design": None,
        "attempted": True,
        "gates": {
            "static_fail_face": False,
            "dynamic_ran_ok": False,
            "payload_recover_match": False,
            "keypoints_cover": False,
        },
        "extract_ok": False,
        "page_match": False,
        "recovered_body": "",
        "expected_body": "",
        "body_sha256": None,
        "body_sha12": None,
        "run_id": None,
        "trace_path": None,
        "trace_exists": False,
        "evidence": {},
        "error": None,
    }
    try:
        meta = get_sample(sample_id)
        verdict["name"] = meta.get("name", sample_id)
        verdict["fault"] = meta.get("fault")
        verdict["deliverable_by_design"] = meta.get("deliverable")

        static = scan_sample(sample_id)
        # 关键：这里每次都是真实子进程动态跑，不接受任何缓存/代跑。
        dyn = run_dynamic(sample_id)
        rec = recover(sample_id, dynamic=dyn)
        keys = compare_keypoints(sample_id, dynamic=dyn)

        got = (rec.get("got") or "").strip()
        want = (rec.get("want") or "").strip()
        gates = {
            "static_fail_face": bool(static.get("static_failed")),
            "dynamic_ran_ok": bool(dyn.get("ok")),
            "payload_recover_match": bool(rec.get("ok")),
            "keypoints_cover": bool(keys.get("ok")),
        }
        body_sha = _sha256_text(got)
        trace_path = dyn.get("trace_path")
        verdict.update(
            gates=gates,
            extract_ok=all(gates.values()),
            page_match=bool(rec.get("ok")),
            recovered_body=got,
            expected_body=want,
            body_sha256=body_sha,
            body_sha12=(body_sha[:12] if body_sha else None),
            run_id=dyn.get("run_id"),
            trace_path=trace_path,
            trace_exists=bool(trace_path and Path(trace_path).is_file()),
            evidence={
                "returncode": dyn.get("returncode"),
                "stdout": dyn.get("stdout"),
                "stderr": dyn.get("stderr"),
                "events": len(dyn.get("events") or []),
                "keypoints_got": keys.get("got") or dyn.get("keypoints") or [],
                "keypoints_missing": keys.get("missing") or [],
                "recover_summary": rec.get("summary"),
                "elapsed_ms": dyn.get("elapsed_ms"),
            },
        )
    except Exception as exc:  # noqa: BLE001 - 批跑不能因单份异常而崩
        verdict["error"] = f"{type(exc).__name__}: {exc}"
    return verdict


# --------------------------------------------------------------------------- #
# 纪律臂加载与批跑
# --------------------------------------------------------------------------- #

def load_handler(arm: str) -> Any:
    return importlib.import_module(f"engine.policies.{arm}.handler")


def arm_label(arm: str) -> str:
    return (topic().get("labels") or {}).get(arm, arm)


def good_ids_of(batch: Dict[str, Any]) -> List[str]:
    out: List[str] = []
    for sid in batch["ids"]:
        if not get_sample(sid).get("fault"):
            out.append(sid)
    return out


def run_batch(
    batch: "str | Dict[str, Any]",
    arm: str,
    round_no: Any = 0,
    phase: str = "matrix",
) -> Dict[str, Any]:
    """按指定纪律臂跑一个固定批次，返回带交付集合与逐样本证据的批结果。

    会把纪律写入 data/dial.json（全仓唯一裁决账），保证阶段盖章与批规则同臂。
    """
    b = FIXED_BATCHES_BY_ID[batch] if isinstance(batch, str) else batch
    if arm not in ARMS:
        raise ValueError(f"未知裁决臂：{arm}")
    write_dial(arm, arm_label(arm))

    handler = load_handler(arm)
    ids: List[str] = list(b["ids"])
    verdicts: List[Dict[str, Any]] = []
    aborted_at: Optional[int] = None
    runner_error: Optional[str] = None

    for idx, sid in enumerate(ids):
        v = evaluate_sample(sid)
        verdicts.append(v)
        try:
            should_stop = bool(handler.stop_after(v))
        except Exception as exc:  # noqa: BLE001
            runner_error = f"stop_after {arm} {sid}: {type(exc).__name__}: {exc}"
            should_stop = (arm == ABORT_ARM) and not v.get("extract_ok")
        if should_stop:
            aborted_at = idx
            break

    try:
        ledger = handler.finalize(ids, verdicts, aborted_at)
    except Exception as exc:  # noqa: BLE001 - 策略侧异常也要落成结构化失败
        runner_error = (runner_error + " | " if runner_error else "") + (
            f"finalize {arm}: {type(exc).__name__}: {exc}"
        )
        ledger = {
            "delivered_ids": [],
            "failed_ids": [v["sample_id"] for v in verdicts if not v.get("extract_ok")],
            "withheld_ids": [],
            "skipped_ids": ids[len(verdicts):],
            "aborted_at": aborted_at,
            "aborted_sample": ids[aborted_at] if aborted_at is not None else None,
            "status": "policy_error",
            "note": f"策略结算异常：{exc}",
        }

    return {
        "phase": phase,
        "round": round_no,
        "batch_id": b["batch_id"],
        "title": b.get("title", b["batch_id"]),
        "kind": b.get("kind"),
        "batch_note": b.get("note", ""),
        "roster_ids": ids,
        "good_ids": good_ids_of(b),
        "arm": arm,
        "arm_label": arm_label(arm),
        "dial_arm_now": read_dial().get("arm"),
        "delivered_ids": list(ledger.get("delivered_ids") or []),
        "failed_ids": list(ledger.get("failed_ids") or []),
        "withheld_ids": list(ledger.get("withheld_ids") or []),
        "skipped_ids": list(ledger.get("skipped_ids") or []),
        "aborted_at": ledger.get("aborted_at"),
        "aborted_sample": ledger.get("aborted_sample"),
        "status": ledger.get("status"),
        "note": ledger.get("note"),
        "runner_error": runner_error,
        "rows": verdicts,
    }


def project_suite_delivery(ids: List[str], table_rows: List[List[str]], policy_ready: bool) -> Dict[str, Any]:
    """供 harness.suite.run_suite 复用：在合取报告的分样本结论上投影交付集合。

    table_rows 与 suite 的 table_data 行同构：[sid, 静态, 还原, 关键点, 样本总评]。
    未选定/未就绪裁决时不产出交付集合。
    """
    if not policy_ready:
        return {"policy_ready": False, "arm": None, "delivered_ids": [], "status": "policy_not_ready"}
    arm = read_dial().get("arm")
    if arm not in ARMS:
        return {"policy_ready": False, "arm": arm, "delivered_ids": [], "status": "policy_not_ready"}
    verdicts_all = [
        {"sample_id": row[0], "extract_ok": len(row) >= 5 and row[4] == "过"}
        for row in table_rows
    ]
    handler = load_handler(arm)
    aborted_at: Optional[int] = None
    if arm == ABORT_ARM:
        # 合取报告为可观测会跑完整个名册，但交付账要按「遇坏即停」投影：
        # 只把中止点及其之前的结论交给中止臂结算，后缀样本归入 skipped。
        for i, v in enumerate(verdicts_all):
            if not v["extract_ok"]:
                aborted_at = i
                break
        cut = (aborted_at + 1) if aborted_at is not None else len(verdicts_all)
        verdicts = verdicts_all[:cut]
    else:
        verdicts = verdicts_all
    ledger = handler.finalize(list(ids), verdicts, aborted_at)
    return {"policy_ready": True, "arm": arm, **ledger}


# --------------------------------------------------------------------------- #
# 多轮矩阵 + 翻转实验 + 不变量校验
# --------------------------------------------------------------------------- #

def _check(checks: List[Dict[str, Any]], cid: str, name: str, ok: bool, detail: str) -> None:
    checks.append({"id": cid, "name": name, "ok": bool(ok), "detail": detail})


def run_verification(rounds: int = 3) -> Dict[str, Any]:
    """跑多轮固定矩阵 + 同批翻边实验，并执行题面全部不变量校验。"""
    rounds = max(1, int(rounds))
    matrix: List[Dict[str, Any]] = []
    for r in range(1, rounds + 1):
        for arm in ARMS:  # 每一轮先全灭档、再隔离档，纪律在 dial 上实际切换
            for b in FIXED_BATCHES:
                matrix.append(run_batch(b, arm, round_no=r, phase="matrix"))

    # 翻边实验：锁定 canonical 批次 B02（好-半截坏-好），
    # 按 中止 → 隔离 → 中止 连跑三次同一批次，看成功编号集合整表换边。
    canonical = FIXED_BATCHES_BY_ID["B02-mid-cut"]
    flip: List[Dict[str, Any]] = []
    for step, arm in enumerate([ABORT_ARM, ISOLATE_ARM, ABORT_ARM], start=1):
        flip.append(run_batch(canonical, arm, round_no=f"flip-{step}", phase="flip"))

    checks: List[Dict[str, Any]] = []

    # C1 每个样本都真实跑动态，且四关与 extract_ok 同口径
    all_rows = [(res, row) for res in matrix + flip for row in res["rows"]]
    no_dynamic = [
        f"{row['sample_id']}@{res['batch_id']}/{res['arm']}"
        for res, row in all_rows
        if not row.get("run_id") or not row.get("trace_exists")
        or row.get("evidence", {}).get("returncode") is None
    ]
    _check(checks, "C1-dynamic-real", "每份样本都真实执行动态（run_id/trace/returncode 齐备）",
           not no_dynamic, "全部 %d 条分样本记录均有真实动态运行证据" % len(all_rows)
           if not no_dynamic else "缺动态证据：" + "、".join(no_dynamic[:8]))

    gate_mismatch = [
        f"{row['sample_id']}@{res['batch_id']}"
        for res, row in all_rows
        if row.get("extract_ok") != all(row["gates"].values())
    ]
    _check(checks, "C2-single-rule", "单份成功口径=四关合取，不随臂偷换",
           not gate_mismatch, "extract_ok 恒等于四关全过" if not gate_mismatch
           else "口径不一致：" + "、".join(gate_mismatch[:8]))

    # C3 好样必须逐字对上还原页；坏样必须失败且正文对不上页
    good_page_bad: List[str] = []
    bad_leak: List[str] = []
    for res, row in all_rows:
        sid = row["sample_id"]
        if not get_sample(sid).get("fault"):
            if not (row["extract_ok"] and row["page_match"]
                    and row["recovered_body"] == row["expected_body"]
                    and row["body_sha256"] == _sha256_text(row["expected_body"])):
                good_page_bad.append(f"{sid}@{res['batch_id']}/r{res['round']}")
        else:
            if row["extract_ok"] or row["page_match"] or row["recovered_body"] == row["expected_body"]:
                bad_leak.append(f"{sid}@{res['batch_id']}/{res['arm']}")
    _check(checks, "C3-good-page-crosscheck", "好样还原正文与各样本还原页逐字一致（对拍）",
           not good_page_bad, "好样全部命中还原页" if not good_page_bad
           else "对拍失败：" + "、".join(good_page_bad[:8]))
    _check(checks, "C4-bad-no-impersonation", "坏样不得通过、不得与还原页等文、不得进入交付集",
           not bad_leak and not any(
               sid in res["delivered_ids"]
               for res in matrix + flip for sid in ("bad_dyn", "bad_cut")
           ),
           "两类坏样在所有轮次/臂中均落榜且从未交付" if not bad_leak
           else "坏样冒充：" + "、".join(bad_leak[:8]))

    # C5 全好批：两臂交付集合相同且等于全部好样
    b01 = [r for r in matrix if r["batch_id"] == "B01-full-good"]
    b01_bad = [
        f"r{r['round']}/{r['arm']}={r['delivered_ids']}"
        for r in b01 if r["delivered_ids"] != ["alpha", "beta"]
    ]
    _check(checks, "C5-all-good-equal", "全好批次在两档下都交付 {alpha,beta}",
           not b01_bad, "全部 %d 个全好批结果交付集合一致" % len(b01)
           if not b01_bad else "异常：" + "；".join(b01_bad))

    # C6 混合批：同一好+坏批次，全灭档空集 vs 隔离档正好好样集合，且严格相反
    opp_fail: List[str] = []
    for b in FIXED_BATCHES:
        if b["kind"] != "mixed":
            continue
        goods = good_ids_of(b)
        for r in range(1, rounds + 1):
            ra = next(x for x in matrix if x["batch_id"] == b["batch_id"] and x["arm"] == ABORT_ARM and x["round"] == r)
            ri = next(x for x in matrix if x["batch_id"] == b["batch_id"] and x["arm"] == ISOLATE_ARM and x["round"] == r)
            expect_withheld = [sid for sid in b["ids"][: (ra["aborted_at"] or 0) + 1] if not get_sample(sid).get("fault")]
            cond = (
                ra["delivered_ids"] == []
                and ri["delivered_ids"] == goods
                and set(ra["delivered_ids"]).isdisjoint(ri["delivered_ids"])
                and set(ri["delivered_ids"]) == set(goods)
                and ra["withheld_ids"] == expect_withheld
                and ri["withheld_ids"] == [] and ri["skipped_ids"] == []
            )
            if not cond:
                opp_fail.append(
                    f"{b['batch_id']} r{r}: abort={ra['delivered_ids']}/hold={ra['withheld_ids']}/skip={ra['skipped_ids']} "
                    f"isolate={ri['delivered_ids']}"
                )
    _check(checks, "C6-opposite-sets", "同一好+坏批：全灭档成功集为空、隔离档恰为好样集（整表相反，无半截绿）",
           not opp_fail,
           "3 个混合批 × %d 轮全部满足换边对立" % rounds if not opp_fail
           else "对立不变量破坏：" + " || ".join(opp_fail[:5]))

    # C7 翻边实验：同一 B02 连跑 中止→隔离→中止，集合整表换边且可翻回
    f0, f1, f2 = flip
    flip_ok = (
        f0["arm"] == ABORT_ARM and f0["delivered_ids"] == [] and f0["withheld_ids"] == ["alpha"]
        and f0["skipped_ids"] == ["beta"]
        and f1["arm"] == ISOLATE_ARM and f1["delivered_ids"] == ["alpha", "beta"]
        and f2["arm"] == ABORT_ARM and f2["delivered_ids"] == []
        and f2["withheld_ids"] == ["alpha"] and f2["skipped_ids"] == ["beta"]
        and all(f["dial_arm_now"] == f["arm"] for f in flip)
    )
    _check(checks, "C7-flip-rerun", "纪律翻到另一边后重跑同一批次，成功编号集合整表换边且能翻回",
           flip_ok,
           "B02 序列：abort→[]（扣 alpha、跳 beta）；isolate→[alpha,beta]；再 abort→[]"
           if flip_ok else
           f"翻转序列异常：{[(f['arm'], f['delivered_ids']) for f in flip]}")

    # C8 多轮稳定：交付集合逐轮不变；同一快照样文 sha 稳定；run_id 每次全新
    stab_fail: List[str] = []
    for b in FIXED_BATCHES:
        for arm in ARMS:
            sets = [tuple(r["delivered_ids"]) for r in matrix
                    if r["batch_id"] == b["batch_id"] and r["arm"] == arm]
            if len(set(sets)) != 1:
                stab_fail.append(f"{b['batch_id']}/{arm} 交付集轮间漂移：{sets}")
    sha_map: Dict[str, set] = {}
    run_ids: Dict[str, List[str]] = {}
    for res, row in all_rows:
        if row.get("body_sha256"):
            sha_map.setdefault(row["sample_id"], set()).add(row["body_sha256"])
        run_ids.setdefault(row["sample_id"], []).append(row.get("run_id"))
    sha_drift = {sid: len(v) for sid, v in sha_map.items() if len(v) > 1}
    dup_runs = {sid: len(ids_) - len(set(ids_)) for sid, ids_ in run_ids.items() if len(ids_) != len(set(ids_))}
    _check(checks, "C8-multi-round-stable", "固定批次多轮批跑：交付集合稳定、还原正文哈希稳定、动态每次重跑",
           not stab_fail and not sha_drift and not dup_runs,
           f"{rounds} 轮 × {len(FIXED_BATCHES)} 批 × 2 臂交付账稳定；正文哈希 { {k: len(v) for k, v in sha_map.items()} }；run_id 无复用"
           if not (stab_fail or sha_drift or dup_runs)
           else f"稳定问题 sets={stab_fail[:3]} sha={sha_drift} rundup={dup_runs}")

    # C9 抽取事实与臂无关：同一批同一轮同一棉签，两臂的关卡/正文哈希必须一致
    fact_diff: List[str] = []
    for b in FIXED_BATCHES:
        for r in range(1, rounds + 1):
            ra = next(x for x in matrix if x["batch_id"] == b["batch_id"] and x["arm"] == ABORT_ARM and x["round"] == r)
            ri = next(x for x in matrix if x["batch_id"] == b["batch_id"] and x["arm"] == ISOLATE_ARM and x["round"] == r)
            ia = {row["sample_id"]: row for row in ra["rows"]}
            ii = {row["sample_id"]: row for row in ri["rows"]}
            for sid, va in ia.items():
                vb = ii.get(sid)
                if vb is None:
                    continue  # abort 早停未执行的样本不参与事实比对
                if (va["gates"] != vb["gates"] or va["extract_ok"] != vb["extract_ok"]
                        or va["page_match"] != vb["page_match"]
                        or va["body_sha256"] != vb["body_sha256"]):
                    fact_diff.append(f"{b['batch_id']}/r{r}/{sid}")
    _check(checks, "C9-arm-independent-facts", "翻纪律只换交付账，不换单份抽取事实",
           not fact_diff, "两臂共执行样本的四关结论与正文哈希逐条一致" if not fact_diff
           else "抽取事实随臂漂移：" + "、".join(fact_diff[:8]))

    # C10 批跑不崩：所有批结果无 runner/policy 异常
    crashes = [f"{r['batch_id']}/{r['arm']}/r{r['round']}: {r['runner_error']}"
               for r in matrix + flip if r.get("runner_error")]
    row_errors = [f"{res['batch_id']}/{row['sample_id']}: {row['error']}"
                  for res, row in all_rows if row.get("error")]
    _check(checks, "C10-batch-no-crash", "批跑全程不崩（单份异常也被落成失败结论）",
           not crashes and not row_errors,
           "全部批跑与分样本评估均无未处理异常" if not crashes and not row_errors
           else "runner 异常：" + "；".join(crashes[:5]) + " | 样本异常：" + "；".join(row_errors[:5]))

    passed = sum(1 for c in checks if c["ok"])
    report = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "topic": topic(),
        "rounds": rounds,
        "arms": ARMS,
        "fixed_batches": FIXED_BATCHES,
        "matrix": matrix,
        "flip": flip,
        "checks": checks,
        "summary": {"checks_total": len(checks), "checks_passed": passed,
                    "all_passed": passed == len(checks),
                    "batch_runs": len(matrix) + len(flip),
                    "sample_evaluations": len(all_rows)},
    }
    return report


# --------------------------------------------------------------------------- #
# 证据落盘
# --------------------------------------------------------------------------- #

def _crosscheck_rows(report: Dict[str, Any]) -> List[List[Any]]:
    header = [
        "phase", "round", "batch_id", "arm", "status", "position", "sample_id", "name",
        "fault", "static_fail_face", "dynamic_ran_ok", "payload_match", "keypoints_cover",
        "extract_ok", "page_match", "body_sha12", "recovered_body", "expected_body",
        "delivered", "run_id", "trace_exists",
    ]
    rows: List[List[Any]] = []
    for res in report["matrix"] + report["flip"]:
        delivered = set(res["delivered_ids"])
        for pos, row in enumerate(res["rows"]):
            g = row["gates"]
            rows.append([
                res["phase"], res["round"], res["batch_id"], res["arm"], res["status"], pos,
                row["sample_id"], row["name"], row.get("fault") or "",
                g["static_fail_face"], g["dynamic_ran_ok"], g["payload_recover_match"],
                g["keypoints_cover"], row["extract_ok"], row["page_match"],
                row.get("body_sha12") or "", row["recovered_body"], row["expected_body"],
                row["sample_id"] in delivered, row.get("run_id") or "", row.get("trace_exists"),
            ])
    return [header] + rows


def write_artifacts(report: Dict[str, Any], out_dir: Path = REPORT_DIR) -> Dict[str, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    ledger_path = out_dir / "batch_ledger.json"
    csv_path = out_dir / "per_sample_crosscheck.csv"
    md_path = out_dir / "batch_report.md"

    ledger_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    table_rows = _crosscheck_rows(report)
    with csv_path.open("w", encoding="utf-8", newline="") as f:
        csv.writer(f).writerows(table_rows)

    md_path.write_text(render_markdown(report), encoding="utf-8")
    return {"ledger": ledger_path, "csv": csv_path, "markdown": md_path}


def _fmt_set(ids: List[str]) -> str:
    return "∅" if not ids else "{" + ", ".join(ids) + "}"


def render_markdown(report: Dict[str, Any]) -> str:
    lines: List[str] = []
    s = report["summary"]
    lines.append("# 雾载 07 · 合取批跑：整批中止 vs 隔离续抽 对拍报告")
    lines.append("")
    lines.append(f"生成时间：{report['generated_at']}；多轮轮数：{report['rounds']}；"
                 f"批运行次数：{s['batch_runs']}；分样本评估条数：{s['sample_evaluations']}")
    lines.append("")
    lines.append("## 0. 单份抽取成功口径（两条纪律共用，不许偷换）")
    lines.append("")
    lines.append("一份样本算成功，必须**同时**满足：")
    lines.append("")
    lines.append("1. **真实跑动态**：子进程实际执行样本，退出码 0 且动态迹抓到 `PAYLOAD`（每次评估新 run_id）；")
    lines.append("2. **静态扫读失败面成立**：二进制静态串扫不到期望明文与关键点；")
    lines.append("3. **荷载还原对拍还原页**：`PAYLOAD` 正文与 `samples/expected/<id>.json` 的 `payload_text` 逐字一致；")
    lines.append("4. **关键点全覆盖**：动态出现的 KEYPOINT 覆盖期望集合。")
    lines.append("")
    lines.append("纪律臂**只改变批交付编号集合**，不改变以上任何一关的事实。")
    lines.append("")
    lines.append("## 1. 固定好坏批次")
    lines.append("")
    lines.append("| 批次 | 构成（顺序） | 类型 | 说明 |")
    lines.append("| --- | --- | --- | --- |")
    for b in report["fixed_batches"]:
        lines.append(f"| {b['batch_id']} | {' → '.join(b['ids'])} | {b['kind']} | {b['note']} |")
    lines.append("")
    lines.append("> 坏样仅两类：`bad_dyn`=动态失败（rc=2、无 PAYLOAD）；`bad_cut`=半截截断（只出 24/34 前缀、缺一个关键点、rc=1）。")
    lines.append("> 迹缓冲顶穿、校验失败隔离属其他议题，本报告未并入。")
    lines.append("")

    lines.append("## 2. 换边总表：成功交付样本编号集合（多轮）")
    lines.append("")
    for b in report["fixed_batches"]:
        lines.append(f"### {b['batch_id']}（{' → '.join(b['ids'])}）")
        lines.append("")
        lines.append("| 轮次 | 整批中止 delivered | 扣下(已抽出好样) | 未执行 | 隔离续抽 delivered | 隔离失败 |")
        lines.append("| --- | --- | --- | --- | --- | --- |")
        for r in range(1, report["rounds"] + 1):
            ra = next(x for x in report["matrix"] if x["batch_id"] == b["batch_id"] and x["arm"] == ABORT_ARM and x["round"] == r)
            ri = next(x for x in report["matrix"] if x["batch_id"] == b["batch_id"] and x["arm"] == ISOLATE_ARM and x["round"] == r)
            lines.append(
                f"| r{r} | `{_fmt_set(ra['delivered_ids'])}` | `{_fmt_set(ra['withheld_ids'])}` | "
                f"`{_fmt_set(ra['skipped_ids'])}` | `{_fmt_set(ri['delivered_ids'])}` | `{_fmt_set(ri['failed_ids'])}` |"
            )
        lines.append("")

    lines.append("## 3. 翻边实验：同一 B02 批次连跑 中止 → 隔离 → 中止")
    lines.append("")
    lines.append("| 步 | dial 纪律 | delivered_ids（成功交付集合） | withheld | skipped | 状态 |")
    lines.append("| --- | --- | --- | --- | --- | --- |")
    for f in report["flip"]:
        lines.append(
            f"| {f['round']} | {f['arm']} | `{_fmt_set(f['delivered_ids'])}` | "
            f"`{_fmt_set(f['withheld_ids'])}` | `{_fmt_set(f['skipped_ids'])}` | {f['status']} |"
        )
    lines.append("")
    lines.append("结论：纪律翻到另一边后重跑**同一批次**，成功编号集合整表换边；再翻回中止档又整表回到空集。")
    lines.append("")

    lines.append("## 4. 分样本报告 × 各样本还原页 对拍（全轮全臂）")
    lines.append("")
    lines.append("| 轮/阶段 | 批 | 臂 | 样本 | 坏样维度 | 静态失败面 | 动态成功 | 还原页一致 | 关键点齐 | 单份成功 | 正文sha12 | 本批交付 |")
    lines.append("| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |")
    for res in report["matrix"] + report["flip"]:
        delivered = set(res["delivered_ids"])
        tag = f"r{res['round']}" if res["phase"] == "matrix" else str(res["round"])
        for row in res["rows"]:
            g = row["gates"]
            mark = lambda b: "✅" if b else "❌"  # noqa: E731
            lines.append(
                f"| {tag} | {res['batch_id']} | {res['arm'].replace('batch_', '')} | {row['sample_id']} | "
                f"{row.get('fault') or '好样'} | {mark(g['static_fail_face'])} | {mark(g['dynamic_ran_ok'])} | "
                f"{mark(g['payload_recover_match'])} | {mark(g['keypoints_cover'])} | "
                f"**{mark(row['extract_ok'])}** | `{row.get('body_sha12') or '—'}` | "
                f"{'是' if row['sample_id'] in delivered else '否'} |"
            )
    lines.append("")
    lines.append("> 好样的 `recovered_body` 与 `expected_body` 逐字相等，完整证据见 `per_sample_crosscheck.csv` 与 `batch_ledger.json`；")
    lines.append("> 坏样 `bad_dyn` 正文为空（rc=2），`bad_cut` 正文仅为 24 字符前缀 `FOGLOAD-BADCUT::half-cut`，均不等于各自完整还原页，且从未进入 delivered。")
    lines.append("")

    lines.append("## 5. 不变量校验清单")
    lines.append("")
    for c in report["checks"]:
        lines.append(f"- {'✅ PASS' if c['ok'] else '❌ FAIL'} **{c['id']}** {c['name']} —— {c['detail']}")
    lines.append("")
    lines.append(f"**合计 {s['checks_passed']}/{s['checks_total']} 项通过；总判定：{'全部满足' if s['all_passed'] else '存在失败'}。**")
    lines.append("")
    return "\n".join(lines)


def render_text_report(report: Dict[str, Any]) -> str:
    """供控制面 / 终端使用的纯文本合取报告。"""
    out: List[str] = []
    out.append("合取批跑报告（07 中止/隔离）")
    out.append(f"轮数 {report['rounds']}；批运行 {report['summary']['batch_runs']}；"
               f"分样本记录 {report['summary']['sample_evaluations']}；"
               f"校验 {report['summary']['checks_passed']}/{report['summary']['checks_total']}")
    out.append("")
    out.append("换边总表（delivered_ids）：")
    for b in report["fixed_batches"]:
        for r in range(1, report["rounds"] + 1):
            ra = next(x for x in report["matrix"] if x["batch_id"] == b["batch_id"] and x["arm"] == ABORT_ARM and x["round"] == r)
            ri = next(x for x in report["matrix"] if x["batch_id"] == b["batch_id"] and x["arm"] == ISOLATE_ARM and x["round"] == r)
            out.append(f"  {b['batch_id']} r{r} abort={_fmt_set(ra['delivered_ids'])} "
                       f"isolate={_fmt_set(ri['delivered_ids'])}")
    out.append("")
    out.append("翻边序列（B02）：")
    for f in report["flip"]:
        out.append(f"  {f['round']:>6} {f['arm']:<20} delivered={_fmt_set(f['delivered_ids'])}")
    out.append("")
    for c in report["checks"]:
        out.append(f"[{'PASS' if c['ok'] else 'FAIL'}] {c['id']} {c['name']}")
    return "\n".join(out)


def batch_view(rounds: int = 1) -> Dict[str, Any]:
    """控制面 view 形态（只含 title/summary/lines/table/report/ok）。"""
    report = run_verification(rounds=rounds)
    paths = write_artifacts(report)
    rows = []
    for b in report["fixed_batches"]:
        ra = next(x for x in report["matrix"] if x["batch_id"] == b["batch_id"] and x["arm"] == ABORT_ARM and x["round"] == 1)
        ri = next(x for x in report["matrix"] if x["batch_id"] == b["batch_id"] and x["arm"] == ISOLATE_ARM and x["round"] == 1)
        rows.append([
            b["batch_id"], " → ".join(b["ids"]),
            ",".join(ra["delivered_ids"]) or "∅",
            ",".join(ra["withheld_ids"]) or "-",
            ",".join(ri["delivered_ids"]) or "∅",
            ",".join(ri["failed_ids"]) or "-",
        ])
    passed = report["summary"]["checks_passed"]
    total = report["summary"]["checks_total"]
    lines = [f"校验 {passed}/{total} 通过；证据：{paths['markdown'].name} / {paths['csv'].name} / {paths['ledger'].name}"]
    lines += [f"[{'PASS' if c['ok'] else 'FAIL'}] {c['id']} {c['name']}" for c in report["checks"]]
    return {
        "title": "合取批跑·双纪律对拍",
        "summary": f"固定 {len(report['fixed_batches'])} 批 × 2 纪律 × {report['rounds']} 轮 + 翻边实验；"
                   f"{'全部不变量满足' if report['summary']['all_passed'] else '存在不变量失败'}",
        "lines": lines,
        "table": {"headers": ["批次", "构成", "中止档交付", "中止扣下", "隔离档交付", "隔离失败"], "rows": rows},
        "report": render_text_report(report),
        "ok": report["summary"]["all_passed"],
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="雾载 07 合取批跑：中止/隔离双纪律对拍")
    parser.add_argument("--rounds", type=int, default=3, help="固定矩阵每臂轮数（默认 3）")
    parser.add_argument("--no-write", action="store_true", help="只校验不落盘证据")
    args = parser.parse_args(argv)

    report = run_verification(rounds=args.rounds)
    if not args.no_write:
        paths = write_artifacts(report)
        print("证据落盘：")
        for k, p in paths.items():
            print(f"  {k:8s} {p}")
    print(render_text_report(report))
    return 0 if report["summary"]["all_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
