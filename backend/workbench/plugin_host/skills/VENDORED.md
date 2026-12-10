# Vendored Ontology Construction Skills (`02` 原版三套建本体技能)

- **来源归档包**：`02_四个本体与图谱技能.zip`
- **来源包完整 SHA-256**：`45c019e792b67fa5517310411729e353055e81be590201117d90c65c8fd1d312`
- **架构依据**：Q11、Q12、Q19、[`docs/EXTRACTION-SPEC.md`](../../../../docs/EXTRACTION-SPEC.md) §6 / §8.1、[`docs/adr/0013-vendor-three-ontology-skills-without-auto-publish.md`](../../../../docs/adr/0013-vendor-three-ontology-skills-without-auto-publish.md)
- **未纳入运行时的第 4 套技能**：`kg-project-adapter`（按 Q11 仅将其 `assets/reference-project/` 作为 [`docs/STACK-MIGRATION.md`](../../../../docs/STACK-MIGRATION.md) 的老工作台换栈对照底本，不 vendor 进平台代码仓）
- **跨行业通用边界**：本目录不包含任何领域专属 `domain-rules.txt`（各领域补充抽取规则统一存放在独立资产数据仓 `ONTOLOGY_DATA_DIR/domains/<domain_id>/`）。

## 三套 Skill 文件数与校验摘要

全部 **83** 个文件（合计 **2,723,465 B**）均从 `02_四个本体与图谱技能.zip` 原样复制（**Zero-Diff**，与原包 `文件清单.tsv` 逐文件字节数及 SHA-256 100% 一致）：

| Skill 目录 | 文件数 | 总字节数 | `SKILL.md` SHA-256 | 目录清单摘要 SHA-256 |
|---|---:|---:|---|---|
| `materials-kg-method/` | 63 | 1,585,647 B | `18245460c0243536…` | `5371190e9a276170…` |
| `domain-ontology-design/` | 2 | 6,170 B | `70448138e4140764…` | `01bea0d1c09647a1…` |
| `domain-ontology-studio/` | 18 | 1,131,648 B | `908841d3c3a09480…` | `0794d647d068f12e…` |

## 唯一受控改动点说明（Q19 / ADR 0013）

1. **原版 `SKILL.md` 及配套脚本/参考文档零改动**：`materials-kg-method/SKILL.md`、`domain-ontology-design/SKILL.md`、`domain-ontology-studio/SKILL.md`、`scripts/research_files.py`、`scripts/build_bundle.py` 等全部 83 个文件正文保持 100% 原样，不做任何增删改写。
2. **平台运行时适配器层唯一行为收口——禁用第 8 步自动发布**：
   - 原版 `domain-ontology-design/SKILL.md` 第 8 步（及参考项目 `steelkg/ontology_design.py`）在完成结构校验与独立大模型语义建议审核后会自动向版本表写入新正式版本并继续抽实例。
   - 平台在在线建本体运行时适配器层（`backend/workbench/extraction/`）完整保留前置检索核验（`materials-kg-method`）、四槽位增量设计、结构门禁（`G01–G10` 及 `G09` 原文逐字匹配）、独立大模型语义复核（`G11` `ontology-auto-review-v1`，未收敛细粒度建议转入 `modeling-notes.json` `open_questions` 标「待人工复核」）与 `domain-ontology-studio/scripts/build_bundle.py` 标准打包，**唯一改动是在平台调度层禁用自动发布动作**：所有抽取产物强制落为 `status = "draft_for_audit"`（`V0.x` 待审议题草稿包），必须经单负责人（`WORKBENCH_OWNER`）在「变更与发版」页面逐项勾选审定后方可正式发版。

## 逐文件 SHA-256 校验清单

### `materials-kg-method/`（共 63 个文件）

| 相对路径 | 字节数 | SHA-256 |
|---|---:|---|
| `SKILL.md` | 4233 | `18245460c02435364bc7864c0c26af965949ac4843dec7c2bc7735710f119f8b` |
| `assets/steel-reference-app/.env.example` | 389 | `91158c1db69ea881a500a4bbb9d14f00ab560ab0d822890e060c4f3a40b5f87d` |
| `assets/steel-reference-app/.gitignore` | 63 | `d6e3c23a8386a44f001a0ae79d08cfd982e0ae0696ed5ef44f1e34f6f8c2d796` |
| `assets/steel-reference-app/README.md` | 1385 | `9e5e6d3d918fd200c253c330eccdd06dc636de87131e327f7361404a3d1002c4` |
| `assets/steel-reference-app/app.py` | 13351 | `7cc302dae814b44aaf5f0a0ef489ed85a15e000ae7ce4bb0cc15b380cd7ab471` |
| `assets/steel-reference-app/data/ontology_provenance.json` | 596 | `aed2135367e2cae7a02b0609cd0f6c12cfc17eb950998bfc85882c942b1f471d` |
| `assets/steel-reference-app/data/ontology_v0.4.json` | 677575 | `30c75d589683046ea89448ce8dee110e572d0b805cc9cc64e65986a03ae3ee0c` |
| `assets/steel-reference-app/examples/钢铁工艺提取示例.docx` | 37251 | `5c21b8d0c5b8e0689b07afc9f567cb331df40261ee5d449b9d45d9f9c1d1a9ef` |
| `assets/steel-reference-app/prompts/extraction.md` | 2626 | `9115d1c2c67d725f96a34c4f17e7ef0d9181a7483a2b9a09b5c6110b80d6e012` |
| `assets/steel-reference-app/prompts/vision.md` | 843 | `c3f7d840a704b1864c9e4460c2fe3fb52c4ffe56dd6bdf49345c2503724e7d30` |
| `assets/steel-reference-app/requirements.txt` | 188 | `c2fa392873eb161c1da434cb0a37fcdb13e5b8efe66473a7223bc916f90713ce` |
| `assets/steel-reference-app/run-yolo.cmd` | 86 | `3e3e1e1cda331f12b1ddbb8e4ae23dd4ef130a4244a30a11dced710b630e877b` |
| `assets/steel-reference-app/static/app.css` | 9056 | `dc26f6b213426d46455615cbfbc008d8eba21e2a8aea050dd179104132d74a22` |
| `assets/steel-reference-app/static/app.js` | 13902 | `a423115b20876cfa65e447ff78d0cc7f9d721a799681b73e12c4ab2389d7b012` |
| `assets/steel-reference-app/static/icons.svg` | 2202 | `ca524fac1a0adff0430612800c02c30c29815f044301049b07cc2310a981b80b` |
| `assets/steel-reference-app/static/images/materials-warm-detail.webp` | 138008 | `a7d0028548d32292343be19ade3d07d410aa6cffb2ce76173c9479cea945b691` |
| `assets/steel-reference-app/static/images/materials-warm-hero.webp` | 108530 | `77f0ec1e6403ea2214b5fe0261fcea31924ce6e7d80e984e889fab241087637b` |
| `assets/steel-reference-app/static/motion.js` | 1741 | `fe889e7d30e604da61e54ecb7b8c83d6de263b290a288fd3a3c6d8685ac6d18d` |
| `assets/steel-reference-app/static/vendor/GSAP-README.md` | 6194 | `7675b3310fbe9bbed4d904d9f9afc617ae923f0463b30e4a47ae37c6bf9abb93` |
| `assets/steel-reference-app/static/vendor/gsap-3.13.0.min.js` | 72435 | `96c01b81f44a3290e2b4532f55e2c9534b2adc43273a19f3756b2cb41f0fd0b6` |
| `assets/steel-reference-app/static/warm.css` | 17710 | `5efe0d9d412fdfe277c782168691c9a9e730545792e0924f21a5b168b8e22252` |
| `assets/steel-reference-app/steelkg/__init__.py` | 50 | `e4402a8b1140eaa678447ef2e0e1c03f50e86ae5cdde39ff20b62074e13fc988` |
| `assets/steel-reference-app/steelkg/chunking.py` | 1925 | `91a507d793f581662d45a6c3ede31145825292e6ac3013d3a3c7db077a0a1ea1` |
| `assets/steel-reference-app/steelkg/config.py` | 3826 | `39a63087fae2cb5676aa7515d653553a44c8d173295d35f2a24988c31d8d4144` |
| `assets/steel-reference-app/steelkg/integrations.py` | 10403 | `802738fde9799b454c637010bda79e7ecc1044d9eb2f10f1636d2a93e27eecf1` |
| `assets/steel-reference-app/steelkg/parsing.py` | 9032 | `0035d7705c62e1643c0e8ccec5065dc95b6acc1f52a1f0d92d51f63139cc4c85` |
| `assets/steel-reference-app/steelkg/pipeline.py` | 16103 | `54d2aef66547f45264b48e82d5cd2ab4132e2e71c7c2d181d2ea03c55a9ce404` |
| `assets/steel-reference-app/steelkg/provider.py` | 7168 | `12f9a9317b38f7dc251c4d4ed90f89c804d68a5d7dc2b83a33c71aa11c5978f6` |
| `assets/steel-reference-app/steelkg/retrieval.py` | 4190 | `d6c0be92a898f498da44c6efbdf18efd0893261b0a4299925a1923c66332b7cd` |
| `assets/steel-reference-app/steelkg/schema.py` | 2945 | `f9315ba60a4be8c96798694826ec6a73493bed5ac92764f01b2cce56ff53f70d` |
| `assets/steel-reference-app/steelkg/store.py` | 7460 | `72ce7f739fe298a682a0c1b16fd7c4d4b437142063788197135ce2ec82850841` |
| `assets/steel-reference-app/steelkg/validation.py` | 9884 | `abc307cc699303136f67b9d327630815202563f36ea1fc13bd0cab14fdf9d6ff` |
| `assets/steel-reference-app/templates/_icons.html` | 318 | `214dca5dbd6d7d93948ef52de6149ba41fe8e243f60120fd8e4eff7785484bc8` |
| `assets/steel-reference-app/templates/base.html` | 1511 | `b389789ed61667b48f3f8bd325a1298c1ab639885309628d9e1956b1a07bb523` |
| `assets/steel-reference-app/templates/document.html` | 2820 | `b26cd70ead0f11120f3e9f39416f27413fc5c59ff99a36676c282520ea742941` |
| `assets/steel-reference-app/templates/index.html` | 3973 | `4219348762e794495188aafbd2393d9e44cff890b0cec40041f91e69b5607227` |
| `assets/steel-reference-app/templates/settings.html` | 3655 | `e3a28498186322a0f9a4b27d5501442873b0461c194012d65f36bfa1ed5785e8` |
| `assets/steel-reference-app/tests/test_extraction.py` | 12038 | `195405692109e70045b487357e8bc10110a128738bc112c185355f43958d2d2d` |
| `assets/templates/ontology-ledger.json` | 1630 | `567156be4f39e4275a9e3fa60f2006f6f8914c44c1f8eced3d911e140890f2fb` |
| `assets/templates/project-workbook.md` | 1937 | `9fcf800ae3c71a41095eea88f84022c3ccbbd06eabed4f1a80b47b14456df0ea` |
| `assets/templates/source-and-facts.json` | 1498 | `b5c6aa2633ec32b1525343d59b17a842be9012a6b1336add3905427e4189d5ce` |
| `references/case-evidence/chinese-reading-log.md` | 13760 | `761171074303b6f7e06712767a90ddceda4b64e8e79f2c11f22ffaeee3a2aa49` |
| `references/case-evidence/environment-versions.json` | 480 | `8c4e464ff2501c4f685e6edfaacf686e5ab96746f529ab1690ab55f6d965a9a6` |
| `references/case-evidence/evidence-index.json` | 124510 | `31b9da707fd5bb200534927e8edc03aa5117c589e0059ca6dc6db3dbe3660f81` |
| `references/case-evidence/ontology-traceability-v04.md` | 59317 | `762e9417360afd2f5ebb01237bafefc57c3a190d6a9d07a12b55e0a2c498227f` |
| `references/case-evidence/paper-reading-log.md` | 4291 | `14d39857c666b4ee438d89c02310be8b7dd1d93d34226338ce22934f963dd2d4` |
| `references/case-evidence/reference-app-manifest.json` | 3521 | `ebae1badcff2f85a8674711e28327decbef0cee48df7d038ba78f7e623b9191a` |
| `references/design-rationale.md` | 3528 | `8978be1fa6012d0be2ecc27641c85a69bb78afb3e45689b14584899a86c676c6` |
| `references/evidence-and-incremental.md` | 2234 | `d2628a971c5f4fb6811777ee9174c588a90c8204a3d16106b46b59e4cf894609` |
| `references/fulltext-acquisition.md` | 2122 | `f1522d1cd9740d97fb10ef137126fa9479589bec5ee2a38e9c489859d7631c1e` |
| `references/hybrid-retrieval.md` | 1546 | `a8cf38af5d06678f99686c59be9bbdd8cd3b323f152da75cdee5f7ae3045b7a0` |
| `references/lfp-transfer.md` | 3716 | `c60ff944a268c1ae06067666f91afe18d7c9f8e7b27589db8db6fcc21274d0df` |
| `references/literature-search.md` | 3151 | `d47f6eafc91d66d74194298a9d7e38f751733d4877df3e3ffb82ee6ee5154af5` |
| `references/long-document-extraction.md` | 2281 | `a923d61644287277e5e555dcb34e5368ea2372cfa9e536bf39db553d18a93a4e` |
| `references/ontology-design.md` | 5895 | `482405d5bf830a3fc6672420fd4b281fea90730eb62629fc2250e68d3dd8dd22` |
| `references/source-catalog.md` | 27683 | `e8a7d55e0b5115d6a21d0c848acf927ac662b36c4878729da8f0c749db27ddb5` |
| `references/source-guide.md` | 2026 | `ca80a1d16e428060a67cc5b817cd4c8663ade5d779debab1bb2a75ad74f457dc` |
| `references/source-registry.json` | 94490 | `c4c0336d09482ee2a53568663d5dde4db59b5557f48172e32038223ad046c16a` |
| `references/system-architecture.md` | 7910 | `ad643032ddfe065b98d2f20746e8d7cad299904033d8827e5ff91be55bf43f0b` |
| `references/validation-boundaries.md` | 1800 | `5bf823a5e23cb3bb8beffd7d29e218dd468d257c846d916041794324aca7b63f` |
| `references/workflow.md` | 5210 | `1f179fd671c0f6130215b64923326c2406c48bc2d4aaa35ded8555375c63e528` |
| `scripts/inspect_reference.py` | 2099 | `dd7d1d0449e45f794f14f112c5b2485da4efa75aa408a0e99b459cb0aed7debd` |
| `scripts/research_files.py` | 3347 | `fe4720989e80c40bcdaac6f19bdcd3dd21cd80ce41575ff9c36e10403c297084` |
### `domain-ontology-design/`（共 2 个文件）

| 相对路径 | 字节数 | SHA-256 |
|---|---:|---|
| `SKILL.md` | 4811 | `70448138e414076430728d1e636a33c905e3638a95705b59f2faa76e66afe16d` |
| `references/steel-method-origin.md` | 1359 | `29dd9472520cdeb014c359ad954e963af6e340fb88dce9c47e223351e10094f3` |
### `domain-ontology-studio/`（共 18 个文件）

| 相对路径 | 字节数 | SHA-256 |
|---|---:|---|
| `SKILL.md` | 4954 | `908841d3c3a0948028be120eac5b92854a0c867d0277113a2b4dd838f952f59b` |
| `agents/openai.yaml` | 367 | `8241c7f0bbcbd7fe15753b0a5bd1e179641e1ce6416dc68ca50d55aebea5bf14` |
| `assets/atlas/ECHARTS-LICENSE.txt` | 12212 | `9ef11df57e751e8c6d10d54e1855c64d316627bbe89e73326de7e3ccdb8184aa` |
| `assets/atlas/ECHARTS-NOTICE.txt` | 172 | `6e991b88000ad9e981472373befe6968be3673c5020ae8e5954be54725abe104` |
| `assets/atlas/atlas.js` | 14805 | `2c475a1ffa77d2ce4dc4021386553ecbb818ea67b50875e4764c6a790479abae` |
| `assets/atlas/echarts.min.js` | 1034102 | `bf4a223524e40b77c304bec67e1222cf551f14880cf42c69dc046558e11c07b1` |
| `assets/atlas/structure.js` | 10105 | `2a6bda4554fad72dd9a35b8d4a705422381fcba4c207192c6a980c7fd738d353` |
| `assets/atlas/template.html` | 14742 | `5d57f4ef69b15e72d5a8c308143f9e5ebdcffaa356b586ce3922f19d0155c5c9` |
| `assets/example-input/design.json` | 4979 | `569ee954966f6078bff694e9b3c64c510581ea00017a8cc94bf033812980fa16` |
| `assets/example-input/modeling-notes.json` | 9783 | `dbadf932b6c18625972105509d39b163da2fbf60191f2ac5ece018cbbc0ef83a` |
| `assets/example-input/专家访谈.txt` | 532 | `f26544586d9e86c249f3b80bba54a5d5a3d4b34b57df24f42005d44f0aeff0e6` |
| `assets/example-input/维度维值表.csv` | 311 | `ac787c288b5628157c719796a6ebe7c268157ee5b701afc2f63cc4d92561376f` |
| `assets/example-input/自然语言说明.txt` | 289 | `38f1a4e9772616645c0bff6375f9c1acd7b9f1c6494fca40032aa0b941040d2f` |
| `assets/ontology-template.json` | 1312 | `3b890fb681fdd96ab0a39840a6520056a40ab19512fb870c9fc348f986614e7f` |
| `references/atlas-design.md` | 1413 | `b08103b9e4a70611da51df20ba078a69cf6115f4bef72dfbd18fe1e7309f92a6` |
| `references/modeling-method.md` | 3200 | `c96a40dd04a69bdf0db6e2d34be97e31b1696a808a3ab985983704c1e3ec3ded` |
| `references/workbench-contract.md` | 3611 | `337df330df76fc0742ced97dc5848cf11d14377387740cba61e70ea30cce1e2f` |
| `scripts/build_bundle.py` | 14759 | `43664c27c2359e81925e209e0233c0f51869461796bcdc2f18970ea5a335e773` |
