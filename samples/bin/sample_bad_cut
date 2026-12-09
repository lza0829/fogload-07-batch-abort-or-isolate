#!/usr/bin/env python3
# 固定坏样之二：半截截断（truncated_extract）。
# 只把荷载页的前 24/34 字节作为半截 PAYLOAD 写出，只写出第一个关键点，
# 随后以退出码 1 中断（模拟抽取中途被切）。半截正文与完整还原页不可能判等。
# 敏感内容全部以 XOR 字节数组存放，本文件内不出现明文字面量。
import os
import sys

KEY = 0x5C

# 完整荷载页（XOR 0x5c），长度 34 —— 仅用于与期望还原页对齐的构造依据
ENC_PAGE = [
    0x1a, 0x13, 0x1b, 0x10, 0x13, 0x1d, 0x18, 0x71, 0x1e, 0x1d, 0x18, 0x1f,
    0x09, 0x08, 0x66, 0x66, 0x34, 0x3d, 0x30, 0x3a, 0x71, 0x3f, 0x29, 0x28,
    0x71, 0x30, 0x39, 0x38, 0x3b, 0x39, 0x2e, 0x71, 0x6c, 0x6e,
]
# 被截断的前缀（XOR 0x5c），长度 24
ENC_CUT_PREFIX = [
    0x1a, 0x13, 0x1b, 0x10, 0x13, 0x1d, 0x18, 0x71, 0x1e, 0x1d, 0x18, 0x1f,
    0x09, 0x08, 0x66, 0x66, 0x34, 0x3d, 0x30, 0x3a, 0x71, 0x3f, 0x29, 0x28,
]
# 第一个关键点（XOR 0x5c），半截样只写出它
ENC_KP1 = [0x3f, 0x29, 0x28, 0x71, 0x30, 0x39, 0x38, 0x3b, 0x39, 0x2e]
# 第二个关键点（XOR 0x5c）—— 截断后永远缺失
ENC_KP2 = [0x34, 0x3d, 0x30, 0x3a, 0x71, 0x6c, 0x6e]


def xor_decode(enc):
    return bytes((b ^ KEY) for b in enc)


def main():
    trace = os.environ.get("FOGLOAD_TRACE")
    dumping = bool(trace) and bool(os.environ.get("FOGLOAD_DUMP"))
    full = xor_decode(ENC_PAGE)
    prefix = xor_decode(ENC_CUT_PREFIX)
    kp1 = xor_decode(ENC_KP1)

    if dumping:
        with open(trace, "a", encoding="utf-8") as f:
            f.write("EVENT stage=enter_main len=%d\n" % len(ENC_PAGE))
            f.write("HEX " + bytes(ENC_PAGE).hex() + "\n")
            f.write("EVENT stage=decode_prefix len=%d\n" % len(prefix))
            f.write("HEX " + prefix.hex() + "\n")
            # 半截荷载：只有前缀，且在此处被切断
            f.write("PAYLOAD " + prefix.decode("utf-8") + "\n")
            f.write("KEYPOINT " + kp1.decode("utf-8") + "\n")
            f.write("EVENT stage=cut_off len=0\n")

    sys.stderr.write("sample_bad_cut: extract truncated mid-page\n")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
