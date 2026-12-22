# L1 簇间 clearance —— 改前 / 改后度量

数据：真实 bundle（`GET /api/v1/domains/<domain>/bundle`），与线上页面同一份。

## 度量定义

1. **逐对净空 `minClear`（主判据）**：对每个 L1 根簇取全部子树成员（**完全展开**，与折叠预设无关），
   遍历所有**跨簇节点对**，取 `圆心距 - (size_i + size_j) / 2` 的最小值，其中 `size` 是节点实际渲染直径
   （22 实体 / 27 折叠根 / 30 虚拟模块，见 `buildAtlasCeladonEntityGraph`）。
   规则是 `minClear >= 6px`：两个相邻簇的圆之间至少留 6px 净空。`minClear < 0` 即两圆相交。
   验证脚本从**已构建图谱的 `style.size`** 读半径逐对判定，不引用布局内部公式（见 `assertClusterClearance`）。
   坐标导出时取整到 0.1px，最坏把未取整的 6.00 量成 `6 − √(0.1² + 0.1²) = 5.86`，因此脚本的判定带
   `0.15px` 的量化容差（`CLEARANCE_ROUNDING_EPSILON`）；这个容差远小于它要抓的 4.55px（上一版 steel）。
2. **跨簇中心距 `minCross`**：同上取跨簇节点的圆心距最小值（只有和信息，不参与判定）。
3. **world**：`getPureInheritanceCeladonLayout` 返回的 bounds 尺寸（含 42/36px 内边距）。
4. **派生 fit zoom**：`max(0.25, min(1.05, min((paneW-52)/worldW, (paneH-52)/worldH)))`，
   即 `useAtlasG6Controller.fitGraphToBounds` 的实体分支。三个复用面板的尺寸在真实页面
   1440×900 视口下实测：主画布 738×530、建本体窄栏 385×320、发版变更预览 1024×260
   （三面都是高度受限）。

## 结果（同一脚本、同一面板尺寸下测得）

| 域 | 版本 | world | minCross | **minClear** | 主画布 | 窄栏 | 预览 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| steel (21 簇) | 改前 `origin/main` | 600.4×547 | 25.1px | **−0.55px**（圆相交） | 0.874 | 0.490 | 0.380 |
| steel | 上一版 `965ae44` | 711.7×671.9 | 33.1px | **4.55px**（不达 6px） | 0.711 | 0.399 | 0.310 |
| steel | **现在** | **723.1×651.1** | 28.4px | **6.43px** | **0.734** | **0.412** | **0.319** |
| alu (3 簇) | 改前 / 上一版 / 现在 | 650.4×547 | 36.7px | 14.73px | 0.874 | 0.490 | 0.380 |
| lfp (3 簇) | 改前 / 上一版 / 现在 | 666.4×547 | 48.0px | 26.01px | 0.874 | 0.490 | 0.380 |

读法：

- **主判据从「中心距 ≥ 33px」换成「逐对净空 ≥ 6px」**。旧式子 `2 × 13.5 + 6` 用了最大的*静态*
  半径 13.5px，但 steel 的 21 个 L1 簇全是 size 30 的虚拟模块（半径 15px），所以对它只等于 3px
  净空——`965ae44` 实测最紧的一对 `vmod::质量处置 × vmod::规范来源` 只有 4.55px，
  由新断言如实报出：`steel: initial preset cross-cluster clearance 4.55px < 6px`。
  现在按每对节点的真实半径判定（布局侧 `r_i + r_j + 6px`），同一对达到 6.43px。
- steel 的 world 由 711.7×671.9 变为 **723.1×651.1**（更宽、更矮，面积 0.96×）：逐对规则对
  实体×实体只要求 28px（旧规则一律 33px），因此部分簇反而可以靠得更近；三面缩放同步回升到
  **0.734 / 0.412 / 0.319**（相对改前 0.874 / 0.490 / 0.380 仍是 −16% / −16% / −16%）。
- alu / lfp **逐位不变**：3 簇本来就满足逐对净空，插入循环在 ring 0 即无冲突，一处未移动。
- 「0 重叠」在改前其实**不成立**（steel `minClear = −0.55px`）：改前的 `minDist = 25` 全局松弛
  对 size 30 的相邻虚拟模块不足。这也是本 pass 的存在理由。

## 复现

```bash
cd frontend && node scripts/verify-atlas-g6-layout.mjs   # 或仓库根 `make verify-layout`
# 需要 127.0.0.1:8765 上的后端（真实 bundle 是 fixture）：API_BASE=<url> 可指向别处，
# 后端不在时脚本会直接报出 「needs a live backend at ...」 并退出 1。
# PASS 行打印 clusters / minCross / minClear 与三面 zoom：
#   PASS steel: ... clusters=21 minCross=28.4px minClear=6.43px zoom(main=0.734 narrow=0.412 preview=0.319) ... [0.00px drift]
```

改前与上一版的数字用同一脚本在对应提交的 `atlasCeladonClusterBuilder.ts` 上测得（把断言临时换成
`console.log` 或把阈值放宽）。`make verify-layout` 在 `965ae44` 几何上会如实失败：

```
AssertionError [ERR_ASSERTION]: steel: initial preset cross-cluster clearance 4.55px < 6px (vmod::质量处置 x vmod::规范来源)
```

## 截图（真实页面，1440×900，同一数据同一层级）

| 文件 | 面板 | 版本 / 数据 | 图上节点 |
| --- | --- | --- | --- |
| `baseline-l2-steel.png` | 主画布 738×530 | `origin/main`，steel，实体类型 L2 | 105 节点 / 84 实体 |
| `baseline-full-steel.png` | 主画布 | `origin/main`，steel，全量 | 133 / 112 |
| `after-l2-steel.png` | 主画布 | 现在，steel，L2 | 105 / 84 |
| `after-full-steel.png` | 主画布 | 现在，steel，全量 | 133 / 112 |
| `before-narrow-steel.png` / `after-narrow-steel.png` | 建本体窄栏 385×320 | 上一版 `965ae44` / 现在，steel 增量会话 `bld_d5a65b7a5111` | 89 / 67 |
| `before-preview-lfp.png` / `after-preview-lfp.png` | 发版变更预览 1024×260 | 上一版 `965ae44` / 现在，lfp 待审草稿 `lfp-powder-process-v0.1` | 68 / 68 |

## 代价与已知边界（如实说明）

- 簇间留白仍然占面积：21 簇同时展开时 world 由 600×547 增到 723×651（面积 1.44×），
  三个面的「适应画布」各自缩小约 16%；这是「簇间留白」与「球大」之间的直接取舍，
  再压回去只能改簇内排布（`stepR` / `spread`）或放大画布/面板，不在本票范围。
- 插入 pass 的代价是「候选位置 × 已放置成员 × 簇成员」，最坏情况对节点数二次。
  真实语料最大 21 个 L1 簇（冷启动 steel 20ms 量级）；r2 复审在合成森林上测得
  200 簇 / 40 子节点约 4.8s、100×40 约 12s。当前语料没有这个规模，真要支持需要网格剪枝。
- 单簇域（`clusterList.length <= 1`）不进入该 pass，验证脚本对这种域直接断言失败而不是恒真通过。
- **选中态是瞬态**：选中节点渲染 36px（r18），而布局按静态半径（11 / 13.5 / 15）预留，所以选中球相对
  邻居最多外溢 1px 圆（r18 对 22px 实体）或约 3px 的 4px 描边；同一时刻只有一个节点选中，属高亮而非布局
  状态，未改行为。
- **属性/指标卫星节点**（`expandProperties`）不在净空规则内：它们挂在所属实体旁，若实体贴着簇边界，
  卫星可能伸入邻簇留白。与旧 pass 行为一致，不在本票判据内。
