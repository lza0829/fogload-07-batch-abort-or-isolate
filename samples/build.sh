#!/bin/sh
set -eu
ROOT="$(CDPATH= cd -- "$(dirname "$0")" && pwd)"
mkdir -p "$ROOT/bin"

# 好样是 C 样本：有编译器则重新编译；没有（如精简运行镜像）则保留仓内预置二进制。
CC_BIN=""
if command -v cc >/dev/null 2>&1; then
  CC_BIN=cc
elif command -v gcc >/dev/null 2>&1; then
  CC_BIN=gcc
fi
if [ -n "$CC_BIN" ]; then
  "$CC_BIN" -O0 -g -o "$ROOT/bin/sample_alpha" "$ROOT/src/sample_alpha.c"
  "$CC_BIN" -O0 -g -o "$ROOT/bin/sample_beta" "$ROOT/src/sample_beta.c"
  echo "built alpha beta with $CC_BIN"
else
  echo "no cc/gcc found; keep prebuilt sample_alpha/sample_beta"
fi

# 固定坏样（动态失败 / 半截截断）：自带 shebang 的协议程序，无需编译器。
cp "$ROOT/src/sample_bad_dyn.py" "$ROOT/bin/sample_bad_dyn"
cp "$ROOT/src/sample_bad_cut.py" "$ROOT/bin/sample_bad_cut"
chmod +x "$ROOT/bin/sample_bad_dyn" "$ROOT/bin/sample_bad_cut"
echo "installed bad_dyn bad_cut"
