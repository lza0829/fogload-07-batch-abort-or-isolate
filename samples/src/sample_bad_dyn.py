#!/usr/bin/env python3
# 固定坏样之一：动态失败（dynamic_failure）。
# 运行到解码阶段即按固定故障退出（退出码 2），始终不写 PAYLOAD / KEYPOINT。
# 敏感正文与关键点全部以 XOR 字节数组存放，本文件内不出现明文字面量，
# 因此静态扫读不会提前命中；失败只发生在动态路径。
import os
import sys

KEY = 0x33

# 完整荷载页（XOR 0x33），长度 34
ENC_PAGE = [
    0x75, 0x7c, 0x74, 0x7f, 0x7c, 0x72, 0x77, 0x1e, 0x71, 0x72, 0x77, 0x77,
    0x6a, 0x7d, 0x09, 0x09, 0x57, 0x4a, 0x5d, 0x1e, 0x55, 0x52, 0x5a, 0x5f,
    0x1e, 0x5f, 0x56, 0x57, 0x54, 0x56, 0x41, 0x1e, 0x03, 0x02,
]
# 两个关键点（XOR 0x33），本坏样一个都不会写出
ENC_KP1 = [0x51, 0x52, 0x57, 0x57, 0x4a, 0x5d, 0x1e, 0x5f, 0x56, 0x57, 0x54, 0x56, 0x41]
ENC_KP2 = [0x57, 0x4a, 0x5d, 0x1e, 0x55, 0x52, 0x5a, 0x5f, 0x1e, 0x03, 0x02]


def xor_decode(enc):
    return bytes((b ^ KEY) for b in enc)


def dump_trace(path, stage, buf):
    if not path or not os.environ.get("FOGLOAD_DUMP"):
        return
    with open(path, "a", encoding="utf-8") as f:
        f.write("EVENT stage=%s len=%d\n" % (stage, len(buf)))
        f.write("HEX " + buf.hex() + "\n")


def main():
    trace = os.environ.get("FOGLOAD_TRACE")
    dump_trace(trace, "enter_main", bytes(ENC_PAGE))
    decoded = xor_decode(ENC_PAGE)
    dump_trace(trace, "decode_attempt", decoded)
    # 固定动态故障：在荷载/关键点落迹之前失败
    sys.stderr.write("sample_bad_dyn: simulated dynamic decode failure\n")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
