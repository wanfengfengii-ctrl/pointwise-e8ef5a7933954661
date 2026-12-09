# pointcard — BC01 验封与甲路抽查卡

试验站可能误交乙路；外部复核员只凭一张小卡抽查**甲路**。本工程：

1. 流式校验 BC01 源卷（魔数、计数、周期、截断、尾随、CRC32）；
2. 把甲路规范化后制成不超过 64 KiB 的 BCAC 卡（见 `CARD_FORMAT.md`）；
3. 提供仅凭卡的窗口读取 `at(read, i, n)`，每窗向 `read` 请求
   合计 ≤ 8 KiB；
4. 提供完全独立、仅用标准库的冷读器 `scripts/coldread.py`。

## 目录

```
bandcopy/            内置 bandcopy 库：pack(chunks) 单遍、片长 <=4 KiB
pointcard/
  format.py          两端二进制布局常量
  volume.py          BC01 流式解析/验封（O(记录数) 内存）
  canonical.py       最小周期 + 相邻段合并的规范化
  card.py            制卡、at() 窗口读、整卡 verify_card()
  readers.py         bytes/文件 的 read(offset, k) 实现（支持短读）
  synth.py           备料与演示用的卷生成器
scripts/
  build_materials.py 生成两份 2^38 点额定卷（materials/）
  mint_card.py       卷 -> 卡 的 CLI（拒绝时退出码 3）
  coldread.py        独立 stdlib 冷读器（verify/info/at）
  demo.py            拒卷、续收、同序列同卡、冷读的端到端演示
tests/               unittest 回归（31 项）
verify.py            单一回归入口，失败非零退出
.pointwise-runtime.json  v1/cli 运行清单
```

## 运行

```
python3 -I -B scripts/build_materials.py     # 备料
python3 -I -B verify.py                       # 回归（非零=失败）
python3 -I -B scripts/demo.py                 # 业务演示
python3 -I -B scripts/mint_card.py materials/volume_a.bc01 materials/card_a.bcac
python3 -I -B scripts/coldread.py verify materials/card_a.bcac
```

## 关键约定

- 整数小端；CRC32 = zlib `crc32`，覆盖 CRC 字段之前全部字节。
- 坏卷一律返回 `None`，无进程内残留状态，同进程下一好卷照收。
- 甲路序列相同 => 卡逐字节相同，与乙路、切段、3/6 周期写法无关。
- `at(read, i, n)`：`i >= 0`、`1 <= n <= 64`，越界或参数非法
  （含 `bool`、非 int）抛 `ValueError`；返回
  `(n 个甲路原字节 bytes, 峰峰值 int)`。
- 示例：甲路 `00 ff 00 ff`，`at(read, 1, 2) == (b"\xff\x00", 255)`。
- 额定卷 2^38 点：`00 ff 11` 循环，零基下标 2^37+1 处单点 `42`；
  第二份卷在 2^36+1、2^37+3 重切、改写乙路并混写 p=3/p=6，
  两卡均为 168 字节且逐字节相同。
- 单次制卡实测毫秒级，tracemalloc 峰值增量远低于 16 MiB
 （从不展开 2^38 个点，断言见 `tests/test_resources.py`）。

## 关于 bandcopy

运行环境无包安装器且包索引不存在 `bandcopy` 发行包，故按题述
契约（单遍消费、每片 ≤4 KiB 的 bytes）在 `bandcopy/` 内内置，
契约测试见 `tests/test_bandcopy.py`。
