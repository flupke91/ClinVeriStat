# 循证数核：面向临床与护理科研的LLM协议约束及双引擎可复现统计平台研发

> **配套软件著作权登记全称**：循证数核临床科研统计交叉验证系统（V1.2）  
> 面向临床与护理科研的 **「LLM 协议约束 + 双引擎可复现交叉验证 + 本地隐私安全」** 智能统计分析平台  
> 100% 原创开源自主可控 · 零闭源商业软件依赖 · 支持院校与科室 `.env` 定制化部署

## 核心亮点

- **五大高频临床科研场景闭环（16 项 YAML 注册协议：1 项单引擎基线表汇总 + 15 项 Python/R 双引擎交叉验证推断）**：
  1. **临床基线特征表（Table 1）**：自动识别连续/分类/有序等级变量（内置中文医学等级词典防乱序），输出 `x̄±s` / `M(P25,P75)` / `n(%)` 及组间比较 P 值，独立标识「单引擎汇总（口径/结构已核）」，不计入双引擎交叉验证项数。
  2. **定量资料强制防呆比较**：正式检验前强制执行正态性检验（`n≤5000` Shapiro-Wilk / `n>5000` Anderson-Darling）与 Levene 方差齐性检验，自动分流至 Student t / Welch t / Mann-Whitney U / ANOVA+Tukey / Kruskal-Wallis+Dunn。
  3. **分类资料列联表检验**：依据样本量与理论频数自动切换 Pearson χ²、Yates 连续性校正 χ² 或 Fisher 精确检验（稀疏 R×C 蒙特卡洛 `B=10000` + `4×SE` 容差核验）。
  4. **自动相关性与回归分析**：Pearson/Spearman 自动分流、多元线性回归及二元 Logistic 回归（含 β、Wald z、OR 与自定义 CI%）。
  5. **出版级结果一键导出**：中华医学会规范 Word (`.docx`) 标准三线表 + 确定性中文论文文案 + 300 dpi 图表（PNG/SVG/PDF/TIFF）+ SHA-256 审计报告 ZIP。
- **真实 LLM 协议约束与「AI 只规划不算数」**：
  - 架构支持 **纯协议离线模式**、**OpenAI 兼容 API 模式**，以及面向内网场景的 **Ollama/vLLM 兼容接口配置**（注：已完成的 8 场景真实大模型基准均通过 OpenAI 兼容 API 仅传脱敏画像实测，尚未完成本地 Ollama 权重实测）。
  - 仅发送脱敏字段统计画像（全场景 `raw_rows_sent=False`）；全模式前置拦截未注册设计（KM 生存分析 / Cox 回归 / 重复测量 `0.00 s` 零外发拒绝）；`mode="before"` 脏 JSON 容错清洗 + 角色归一化 + 单侧 `1-2α` CI 联动保护 + 强制人工复核。
- **真实临床脏数据容错与不误洗 `999`**：支持 `.csv`（UTF-8/UTF-8-SIG/GB18030/GBK）、`.xlsx`、SPSS `.sav`（只读保留变量标签）；默认保留 `999` 等哨兵值，混合类型告警不崩溃。
- **双模式界面无损切换**：默认 **「智能分析流」**（数据条 + 自然语言/冷启动推荐卡 + 拟执行方案确认卡 + 按需专家微调抽屉），可一键无损切换至 **「专业工作台」**（完整三栏）。

## 实测验证基线（V1.2）

- **自动化测试**：后端 **`160 passed, 0 failed`**（含核心统计内核、NIST StRD `norris` 精度认证与临床全流程测试）；前端 `tsc --noEmit` 零错误，单测 **`8/8 passed`**；双份 `run_analysis.R` SHA-256 逐字节一致。
- **真实公开临床队列（UCI Heart Failure, n=299）**：**1 项单引擎基线表汇总（Table 1）+ 7 项双引擎交叉验证场景 `100% PASS`**（204 项数值指标，常规检验误差 `10^-15` 量级，Logistic 回归相对差 `2.553e-10`、P 值绝对差 `1.440e-13`），详见 [REAL_CLINICAL_VALIDATION_REPORT.md](examples/real_clinical_uci_hf/REAL_CLINICAL_VALIDATION_REPORT.md)。
- **真实大模型 API 实测（`zai-org/GLM-5.3-Flash`，OpenAI 兼容 API）**：8 项真实临床规划 **`8/8 PASS`**（平均耗时 `26.39 s`；KM/Cox **`0.00 s` 零外发拦截**），6 项直通双引擎 **`6/6 PASS`**（149 项指标，连续量最大相对差 `2.672e-10`），详见 [REAL_LLM_EVALUATION_REPORT.md](examples/real_clinical_uci_hf/REAL_LLM_EVALUATION_REPORT.md)。

## 安装步骤与快速开始

```powershell
# 1. 创建并激活虚拟环境
python -m venv .venv
.\.venv\Scripts\activate

# 2. 安装完整运行依赖（含 Web 服务、临床表格解析、图表导出与 MCP 工具）
pip install -e ".[web,clinical,figure,mcp]"

# 3. 可选：安装自动化测试依赖
pip install -e ".[test]"

# 4. Windows 双击 start.bat，或命令行单命令启动：
.\.venv\Scripts\python.exe run_platform.py
```

> **双引擎说明**：如需启用 Python + R 独立交叉验证，请安装 R 4.x 并确保 `Rscript` 在系统 `PATH` 中；若本机未安装 R，系统会诚实回退至 Python 单引擎并标注回退原因，不会伪造双引擎 `PASS` 状态。

复制 `.env.example` 为 `.env` 即可配置品牌名与 LLM 端点（也可直接在网页右上角「系统与模型设置」填写并测试连通性）。

## 自动化验证与复现命令

```powershell
# 全量后端测试 & 前端守卫测试
.\.venv\Scripts\python.exe -m pytest -o addopts='' -q tests
npm --prefix frontend test

# 复现真实 UCI 心衰队列双引擎验证
.\.venv\Scripts\python.exe examples\real_clinical_uci_hf\run_real_clinical_validation.py

# 复现真实大模型 8 场景基准（需在环境变量中注入 LLM_*）
.\.venv\Scripts\python.exe examples\real_clinical_uci_hf\run_real_llm_benchmark.py
```

## 文档导航

- [软件用户操作说明书（V1.2）](docs/USER_MANUAL.md)
- [真实临床队列验证报告（UCI Heart Failure, n=299）](examples/real_clinical_uci_hf/REAL_CLINICAL_VALIDATION_REPORT.md)
- [真实大模型规划评估报告（GLM-5.3-Flash）](examples/real_clinical_uci_hf/REAL_LLM_EVALUATION_REPORT.md)
- [系统技术报告与架构说明](docs/TECHNICAL_REPORT.md) · [安全规范](SECURITY.md)

## 许可证

MIT License（见 [LICENSE](LICENSE)）。第三方开源组件及许可证声明见 [NOTICE](NOTICE)。
