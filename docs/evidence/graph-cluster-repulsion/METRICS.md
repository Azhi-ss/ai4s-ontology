# L1 簇间 clearance —— 改前 / 改后度量

数据：真实 bundle（`GET /api/v1/domains/<domain>/bundle`），与线上页面同一份。

## 度量定义

1. **跨簇节点间距** `minCross`：对每个 L1 根簇取全部子树成员（**完全展开**，与当前折叠预设无关），
   取「属于不同簇的任意两个节点」的圆心距离最小值。静态半径上限 13.5px（11px 实体 / 13.5px 折叠根，
   `atlasCeladonClusterBuilder.ts` 的 `size`），所以 `minCross >= 2 * 13.5 = 27` 即「0 重叠」；
   本次实现的目标是 `2 * 13.5 + 6 = 33`（6px 额外的簇间留白）。
2. **world**：`getPureInheritanceCeladonLayout` 返回的 bounds 尺寸（含 42/36px 内边距）。
3. **派生 fit zoom**：`max(0.25, min(1.05, min((paneW-52)/worldW, (paneH-52)/worldH)))`，
   即 `useAtlasG6Controller.fitGraphToBounds` 的实体分支。三个复用面板的尺寸在真实页面
   1440×900 视口下**实测**：主画布 738×530、建本体窄栏 385×320、发版变更预览 1024×260
   （三面都是高度受限，两个紧凑面板的高度由 props 固定）。

## 结果

| 域 | 版本 | world | minCross | 主画布 zoom | 窄栏 zoom | 预览 zoom |
| --- | --- | --- | --- | --- | --- | --- |
| steel (21 簇) | 改前 `origin/main` | 600.4×547 | 25.1px | 0.874 | 0.490 | 0.380 |
| steel | 原 PR `44d284d`（外接圆间距） | 952.4×1043 | 41.1px | 0.458 | 0.257 | **0.250**（触底） |
| steel | 现在（逐节点 clearance） | **711.7×671.9** | **33.1px** | **0.711** | **0.399** | **0.310** |
| alu (3 簇) | 改前 | 650.4×547 | 36.7px | 0.874 | 0.490 | 0.380 |
| alu | 原 PR | 846.8×726.6 | 97.3px | 0.658 | 0.369 | 0.286 |
| alu | 现在 | 650.4×547 | 36.7px | 0.874 | 0.490 | 0.380 |
| lfp (3 簇) | 改前 | 666.4×547 | 48.0px | 0.874 | 0.490 | 0.380 |
| lfp | 原 PR | 849.5×708.2 | 98.2px | 0.675 | 0.378 | 0.294 |
| lfp | 现在 | 666.4×547 | 48.0px | 0.874 | 0.490 | 0.380 |

读法：

- **steel 是唯一有回归代价的域**（21 个簇同时展开），三个面的缩放相对改前为 −19% / −19% / −18%
  （原 PR 是 −48% / −48% / 触底 0.25）；`minCross` 从改前的 25.1px 升到 33.1px，
  即实体圆之间的净空从 3.1px 增到 11.1px（折叠根 6.1px），簇间留白这一功能目的仍然达成。
- **alu / lfp 完全回到改前数字**（world、zoom 逐位一致）：这两个域的 3 簇本来就满足逐节点间距，
  插入法一处未动，所以「不需要的地方零影响」。
- 原 PR 的 `minCross` 更大（41.1/97.3/98.2）不是优点：那是外接圆规则把簇两两按整团半径推开的副作用，
  代价就是 world 膨胀和缩放回退。逐节点规则只保留真实节点圆需要的距离。

## 复现

```bash
cd frontend && node scripts/verify-atlas-g6-layout.mjs   # 或仓库根 `make verify-layout`
# 需要 127.0.0.1:8765 上的后端（真实 bundle 是 fixture）：API_BASE=<url> 可指向别处，
# 后端不在时脚本会直接报出 「needs a live backend at ...」 并退出 1。
# PASS 行打印 clusters / minCross / zoom(main narrow preview)：
#   PASS steel: ... celadon(711.7x671.9) clusters=21 minCross=33.1px zoom(main=0.711 narrow=0.399 preview=0.310) ... [0.00px drift]
```

改前 / 原 PR 的数字用同一脚本在对应版本的 `atlasCeladonClusterBuilder.ts` 上测得
（把三处几何断言临时换成 `console.log`，见本文件的提交历史；`make verify-layout` 的断言本身
在改前版本上会如实失败：`steel: cross-cluster nodes too close (25.1px < 33px)`）。

## 截图（真实页面，1440×900，同一数据同一层级）

| 文件 | 面板 | 版本 / 数据 | 图上节点 |
| --- | --- | --- | --- |
| `baseline-l2-steel.png` | 主画布 738×530 | `origin/main`，steel，实体类型 L2 | 105 节点 / 84 实体 |
| `baseline-full-steel.png` | 主画布 | `origin/main`，steel，全量 | 133 / 112 |
| `after-l2-steel.png` | 主画布 | 现在，steel，L2 | 105 / 84 |
| `after-full-steel.png` | 主画布 | 现在，steel，全量 | 133 / 112 |
| `before-narrow-steel.png` / `after-narrow-steel.png` | 建本体窄栏 385×320 | 原 PR `44d284d` / 现在，steel 增量会话 `bld_d5a65b7a5111` | 89 / 67 |
| `before-preview-lfp.png` / `after-preview-lfp.png` | 发版变更预览 1024×260 | 原 PR `44d284d` / 现在，lfp 待审草稿 `lfp-powder-process-v0.1` | 68 / 68 |

## 代价（如实说明）

- 簇间留白仍然要占面积：21 簇同时展开时 world 由 600×547 增到 711.7×671.9（面积 1.46×），
  三个面的「适应画布」因此各自缩小约 19%；这是「簇间留白」与「球大」之间的直接取舍，
  再压回去只能改簇内排布（`stepR`/`spread`）或放大画布/面板，不在本票范围。
- 单簇域（`clusterList.length <= 1`）不进入该 pass，验证脚本对这种域会直接断言失败而不是恒真通过。
