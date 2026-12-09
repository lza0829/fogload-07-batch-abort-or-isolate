# 雾载（fogload）

动态二进制取证观测仓：静态扫读失败面 + 动态调试迹 + 荷载还原 + 关键点合取。

## 端口

- 观测页 http://127.0.0.1:9600
- 控制面 http://127.0.0.1:14600

## 起栈

```bash
cd claude-workspace/fogload/source
docker compose down -v
docker compose up -d --build
```

## 0-1

1. 样本目录能看到晨雾 / 夜雾
2. 静态扫读：明文未出现（失败面成立）
3. 动态调试迹 / 荷载还原 / 关键点对读通过
4. 抽取合取总评通过；页面无原始结构包

## 主题 07：合取批跑——整批中止 / 隔离续抽

裁决臂由 `data/dial.json` 选定（观测页「裁决选择」或夹具脚本写入），两个臂在
`engine/policies/<arm>/handler.py`：

- `batch_abort_all`（整批中止，全灭档）：一批多份顺序抽取时夹进任一坏样
  （动态失败 `bad_dyn` 或半截截断 `bad_cut`）即立刻中止；本批
  **成功交付样本编号集合恒为空**，坏样之前已经抽出的好样正文只作对拍证据
  （`withheld_ids`），不计本批交付，排在坏样之后的样本不执行。
- `batch_isolate_bad`（隔离续抽，只踢坏样档）：整批跑完，坏样隔离记失败，
  过口径的好样各自交付，`delivered_ids` 恰为好样编号集合，允许分样本部分通过。

**单份抽取成功口径两臂共用、不许偷换**（`engine/batch_runner.evaluate_sample`）：
真实子进程跑动态（退出码 0 且迹中有 `PAYLOAD`，每次新 run_id）＋静态扫读失败面
成立＋还原正文与 `samples/expected/<id>.json` 的还原页逐字一致＋关键点全覆盖。
纪律翻转只换交付账本，不换任何一关的抽取事实。

固定好坏批次（`engine/batch_runner.FIXED_BATCHES`，多轮复用同一批）：

| 批次 | 构成 | 检验点 |
| --- | --- | --- |
| B01-full-good | alpha → beta | 全好批两臂集合相同 |
| B02-mid-cut | alpha → bad_cut → beta | 坏样夹中间（半截），翻边 canonical |
| B03-mid-dyn | beta → bad_dyn → alpha | 坏样夹中间（动态失败，换序） |
| B04-bad-tail | alpha → beta → bad_dyn | 好样已抽出才遇坏样，扣下纪律 |
| B05-all-bad | bad_dyn → bad_cut | 全坏边界对照 |

> 迹缓冲顶穿、校验失败隔离属于其他议题，本主题不并入；坏样只有上述两类。
> 运行镜像若无 cc/gcc，`samples/build.sh` 保留预置 alpha/beta 二进制，
> 两个坏样是自带 shebang 的协议程序（`samples/src/sample_bad_*.py` 安装到 `samples/bin/`）。

### 验收与证据

```bash
# 题面不变量（10 项）的可执行验收：多轮矩阵 + 同批翻边 + 分样本还原页对拍
python3 fixtures/batchrun/assert_batch_flip_matrix.py   # 退出码 0 即全部满足

# 手工多轮批跑并落盘证据（默认 3 轮，可 --rounds N）
python3 harness/batch_verify.py --rounds 4
```

证据目录 `data/batch_reports/`：

- `batch_report.md`：口径声明、固定批次、换边总表、中止→隔离→中止翻边序列、
  全轮全臂分样本×还原页对拍表、10 项校验清单；
- `per_sample_crosscheck.csv`：每条分样本记录的四关结果、正文哈希、还原页正文、
  是否交付、run_id / trace 证据；
- `batch_ledger.json`：完整机器可读账本。

原有机制探针（`assert_batch_abort_all.py` / `assert_batch_isolate_bad.py` 会先写 dial）：

```bash
for f in fixtures/batchrun/assert_batch_abort_all.py \
         fixtures/batchrun/assert_batch_isolate_bad.py \
         fixtures/batchrun/baseline_full_ok.py \
         fixtures/batchrun/kill_mid_extract.py \
         fixtures/batchrun/pages_same_authority.py \
         fixtures/batchrun/peer_sample_safe.py \
         fixtures/batchrun/twin_race_sessions.py \
         fixtures/batchrun/assert_batch_flip_matrix.py; do
  python3 "$f" || { echo "FAILED $f"; break; }
done
```

控制面另提供 `POST /api/batch/run`（body `{"rounds": 1}`）与前端「批跑对拍」页
（导航 `/batch`），返回换边总表与校验报告。
