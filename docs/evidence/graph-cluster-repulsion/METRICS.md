# L1 簇间 clearance —— 改前 / 改后度量

数据：真实 bundle（`GET /api/v1/domains/<domain>/bundle`），与线上页面同一份。

## 度量定义

对每个 L1 根簇，取其**完全展开**后所有成员相对簇心的最大距离 + 节点半径 = 该簇的包围圆；
簇间最小间距 = min over all pairs ( d(center_i, center_j) − R_i − R_j )；重叠对数 = 满足 d < R_i + R_j 的簇对数。
用**完全展开**的 footprint 而不是当前可见节点，是因为要求「展开到任何层都不跳动」：间距必须在所有折叠预设下都成立。

## 结果

| 域 | 簇数 | 改前最小间距 | 改前重叠对数 | 改前 bounds | 改后最小间距 | 改后重叠对数 | 改后 bounds |
| --- | --- | --- | --- | --- | --- | --- | --- |
| steel | 21 | −213.8px | 77 | 600×547 | **+13.4px** | **0** | 952×1043 |
| alu | 3 | −261.8px | 3 | 650×547 | **+19.7px** | **0** | 847×727 |
| lfp | 3 | −232.7px | 3 | 666×547 | **+20.1px** | **0** | 850×708 |

改前 3 簇的 3 对全部互相重叠（alu/lfp），steel 21 簇里 77 对互相压叠。

## 复现

改后（当前分支）：

```bash
cd frontend && node scripts/verify-atlas-g6-layout.mjs   # 三域 PASS，clusterGap 19.7 / 20.1 / 13.4
```

改前（`origin/main` 的 `atlasCeladonClusterBuilder.ts`）：

```bash
git stash push -- frontend/src/components/atlas/atlasCeladonClusterBuilder.ts
cd frontend && node scripts/verify-atlas-g6-layout.mjs
# 断言失败即打印改前值：`alu: expanded L1 clusters overlap (min gap -261.8px)`
# 想要三域全部数字：把该 assert 换成 console.log(minClusterGap)，即得 −261.8 / −232.7 / −213.8
```

## 真实页面截图（同一数据、同一层级）

`?tab=atlas&domain=steel` → 视图切面「实体类型」→ 层级 `L2`（L1 多簇展开）/ `全量`：

| 文件 | 层级 | 节点 / 实体 / 边 |
| --- | --- | --- |
| `before-L1-expanded-steel.png` | L1 多簇展开 | 105 / 84 / 84 |
| `after-L1-expanded-steel.png` | L1 多簇展开 | 105 / 84 / 84 |
| `before-full-steel.png` | 全量 | 133 / 112 / 112 |
| `after-full-steel.png` | 全量 | 133 / 112 / 112 |

## 几何代价

0 重叠是拿面积换的：21 个簇完全展开时 ΣπR² 约为原画布的 3.4 倍，面板尺寸不变，
所以「适应画布」后整幅图等比缩小（同一面板里球变小）。steel bounds 由 600×547 变为 952×1043（面积约 3.0×）。
要同时保住「球大」与「不挤压」，只能再压紧簇内排布或放大画布/面板 —— 不在本 PR 范围内。
