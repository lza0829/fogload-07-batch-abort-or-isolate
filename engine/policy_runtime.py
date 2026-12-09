from __future__ import annotations

import importlib
from typing import Any

from engine.dial_store import read_dial, topic


def listed_arms() -> list[str]:
    t = topic()
    return list(t.get("arms") or [])


def arm_module_ready(arm: str) -> bool:
    try:
        mod = importlib.import_module(f"engine.policies.{arm}.handler")
    except Exception:
        return False
    return callable(getattr(mod, "apply", None))


def surface_ready() -> tuple[bool, str]:
    arms = listed_arms()
    if len(arms) < 2:
        return False, "裁决面未齐"
    missing = [a for a in arms if not arm_module_ready(a)]
    if missing:
        return False, "裁决模块未接线：" + ",".join(missing)
    dial = read_dial()
    arm = dial.get("arm")
    if not arm:
        return False, "当前未选定裁决"
    if arm not in arms:
        return False, "当前裁决不在可选集合"
    if not arm_module_ready(arm):
        return False, "当前裁决模块不可用"
    return True, "裁决面就绪"


def apply_to_bundle(bundle: dict[str, Any]) -> dict[str, Any]:
    ok, reason = surface_ready()
    out = dict(bundle)
    out["policy_ready"] = ok
    out["policy_reason"] = reason
    if not ok:
        out["ok"] = False
        return out
    arm = read_dial().get("arm")
    mod = importlib.import_module(f"engine.policies.{arm}.handler")
    return mod.apply(out)


def stamp_active_arm(bundle: dict[str, Any]) -> dict[str, Any]:
    """给单个阶段产物盖上当前 dial 选定的裁决臂账。

    与 apply_to_bundle 的区别：未选定/未就绪时原样返回，绝不把阶段自身的
    事实 ok 改写成 False。供 recover/keypoint 等直接调用路径保证
    「同一本裁决账」（pages_same_authority 探针依赖 rec 与 keys 的 active_arm 一致）。
    """
    try:
        arm = read_dial().get("arm")
        if not arm or arm not in listed_arms():
            return bundle
        if not arm_module_ready(arm):
            return bundle
        mod = importlib.import_module(f"engine.policies.{arm}.handler")
        apply = getattr(mod, "apply", None)
        if not callable(apply):
            return bundle
        return apply(dict(bundle))
    except Exception:  # noqa: BLE001 - 盖章失败不得影响抽取事实
        return bundle
