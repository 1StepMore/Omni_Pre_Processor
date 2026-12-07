# Omni_Pre_Processor · 提取契约（条款卡 v1）

> OPP 的判定层清单。每条指到 H1–H5、代码位置、测试证据。
> 核心问题：OPP 是**上游**，它报错的方式决定 OL/ORF 能不能及时发现坏输入。

## 规则

### R1 探测能力必须 ⊆ 提取能力（H2）

- **条款**：`detect_format()` 能返回的每个 `FormatType` 必须有对应 extractor；映射表里每个后缀必须出现在该 extractor 的 `supported_extensions()` 中。做不到的扩展名 ⇒ 明确拒绝 + 可行动提示（「请另存为 .docx」）。
- **为什么**：#174 之前 `.doc/.docm/.potx/.pptm/.odt` 被探测成 DOCX/PPTX/ODT，然后必然在 extract 阶段硬失败，错误文案还像「库不支持」，把契约破裂伪装成能力缺失。
- **代码**：`src/opp/detector.py`（`UNSUPPORTED_EXTENSIONS` + `EXTENSION_FORMATS` 两张表）、`src/opp/pipeline.py`。
- **测试**：`tests/test_format_contract.py`（改前 9 failed / 改后 10 passed）。

### R2 UNKNOWN ≠ 失败（H2）

- **条款**：无法识别格式时返回 `UNKNOWN` + 空内容 + warning，**不报 error**；CLI `exit 0`，MCP `success: true`。
- **为什么**：UNKNOWN 是「我不认识」，不是「提取失败」。把它当失败会让 agent 误以为文件坏了（#175）。
- **代码**：`src/opp/pipeline.py`、`src/opp/mcp/serializers.py`。
- **测试**：`tests/mcp/test_issue173_success_semantics.py`。

### R3 MCP 的 success 语义与 CLI 对齐（H2）

- **条款**：`success = not errors`。失败必须 `success: false`，不许「`success: true` + errors 里写失败」。
- **为什么**：#173 之前 MCP 序列化器恒返回 true，坏结果静默流进 OL/ORF。
- **代码**：`src/opp/mcp/serializers.py`、`src/opp/mcp/tools/batch_extract.py`。
- **测试**：`tests/mcp/test_issue173_success_semantics.py`（回退源码 5 failed）。

### R4 `.tsv` 是制表符分隔（H2）

- **条款**：`.tsv` 一律按 `\t` 解析，不用「≥2 个 tab 才算 tsv」的启发式。
- **为什么**：合法的两列 TSV 会被读成单列，字段错位不报错（#174 附带修）。
- **代码**：`src/opp/extractors/csv.py`（`if input_path.suffix.lower() == ".tsv"` 分支直接定分隔符）。
- **测试**：`tests/test_csv_extractor.py`。

### R5 缓存键包含影响产物的全部配置（H3）

- **条款**：缓存键 = 文件内容 + 解析参数；换任何影响结果的参数都必须 miss。
- **代码**：`src/opp/utils/cache.py`。
- **测试**：`tests/test_opp_cache.py`；隔离由 `tests/conftest.py` 的 autouse fixture 保证（缓存相关用例必须用独立 `OMNI_CACHE_DIR`）。

### R6 错误信息必须能指导下一步动作（H2）

- **条款**：失败文案要么说清「换个格式」，要么说清「哪个文件、哪一步」；禁止只回 `Unknown format`。
- **为什么**：agent 是消费者，它只读错误串来决策。
- **代码**：`src/opp/mcp/_errors.py`、`src/opp/mcp/tools/detect_format.py`。
- **测试**：`tests/mcp/test_allowed_extensions_contract.py`。

### R7 候选抽取结果按确定性指标择优，并记决策日志（H2）

- **条款**：`check_quality` 只保留一条事实——输出 `strip()` 后为空 ⇒ 不可用。原三条主观阈值（导航词 ≥3、`text_ratio < 0.5`、`<100` 字符且原文 `>500`）全部删除。两个候选（readability / docling）都抽出来后交给 `compare_extractions`：先比链接保留率（差 >0.05 才分胜负，0.05 是链接计数整数噪声的容差带），再比正文字符数，再比段落数；全平手取调用顺序第一个并在日志写 `tie`。胜者、各项指标、决定依据以 `{chosen, metrics, reason}` 写进既有结构化 logger（事件 `html_extraction_decision`），不新建第二套记录机制。
- **为什么**：#181 之前这三条常数都是「拍脑袋」：合法的一页文档会被长度下限判死，堆满导航词的正文却被放过；换不换引擎取决于阈值调参而不是哪份结果真的留住了更多原文。指标是可复现、可对比、可在事后日志里复核的。
- **代码**：`src/opp/extractors/html/markdown_converter.py:358`（`compare_extractions`）、`src/opp/extractors/html/markdown_converter.py:236`（容差常量及其注释）、`src/opp/extractors/html/__init__.py:523`（`_select_extraction` 写决策日志）。
- **测试**：`tests/test_html_extraction_metrics.py`、`tests/test_e2e_82_docling_fallback.py::TestSimpleModePickByMetrics`。

## 明确不做

| 项 | 结论 | 依据 |
|:--|:--|:--|
| `.docm/.pptm` 宏包支持 | 拒绝 | python-docx/pptx 会拒宏包 content-type；不把宏载荷带过管线 |
| ODT 跨格式转换 | 拒绝（另开单） | 无 extractor，属新能力不是修 bug |
| 图像/音视频内容理解 | 不在 OPP | 只做提取，语义理解在 OL/AutoInfo |
