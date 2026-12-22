# 循证数核临床科研统计交叉验证系统（ClinVeriStat V1.2）— 技术报告与架构说明

> **项目名称**：循证数核：面向临床与护理科研的LLM协议约束及双引擎可复现统计平台研发  
> **配套软件全称**：循证数核临床科研统计交叉验证系统 V1.2  
> **技术栈**：Python 3.12 · R 4.6.2 · FastAPI · Pydantic v2 · React 19 · TypeScript · Vite 6 · Tailwind CSS v4  
> **更新日期**：2026-12-21

---

## 一、系统设计目标与核心原则

面向临床医学与护理科研场景，系统聚焦解决四类高频痛点：统计方法误选、通用大模型直接数值计算产生幻觉与患者隐私外泄、真实临床表格脏数据容错不足、以及统计结果难以直接转化为中文医学期刊标准三线表与审计证据。

核心工程原则如下：
1. **AI 只规划不算数**：大语言模型（LLM）仅依据脱敏字段统计画像从声明式 YAML 协议白名单中推荐分析方案与变量映射，所有统计量、P 值、OR 值与置信区间均由确定性双引擎计算。
2. **临床数据零原始行外泄**：默认纯协议离线模式；支持本地 Ollama/vLLM 局域网推理；即使接入 OpenAI 兼容 API 网关，也仅传输列名、推断类型、缺失率与汇总特征（全场景 `raw_rows_sent=False`）。
3. **双引擎独立交叉验证与诚实回退**：同一 YAML 协议同步调度 Python 3.12 与 R 4.6.2 独立执行并逐项核验容差；当 R 环境缺失或超时时诚实标注回退原因，不伪造 PASS 标识。
4. **100% 开源自主可控**：基于公开统计公式、开源科学计算生态（Python `SciPy`/`statsmodels`/`scikit-posthocs` 与 R `stats`/`car`）及标准参考数据集（NIST StRD `norris`、R 官方数据集）构建，零商业闭源统计软件依赖。

---

## 二、总体分层架构

```text
交互展示层（React 19 + TypeScript + Vite 6 + Tailwind v4）
  ├─ 智能分析流（默认）：数据质控条 → 自然语言提问/冷启动推荐 → 拟执行方案确认卡 → 专家微调抽屉
  └─ 专业工作台（可选）：三栏完整参数微调与多视图结果审查
                                      │ REST API（FastAPI 统一静态托管）
                                      ▼
隐私与受约束 AI 规划层（src/researchstat/io/, privacy/, planner/）
  ├─ 多格式只读解析（CSV/XLSX/SPSS .sav）· 默认保留 999 哨兵值 · PII 遮蔽/加盐 SHA-256 脱敏
  ├─ 全模式未注册设计硬边界拦截（KM/Cox/重复测量/PSM 零外发拒绝）
  └─ OpenAI 兼容 API 网关 / 本地 Ollama / 纯离线规则向导 · JSON 容错清洗 · 角色归一化 · 人工复核门禁
                                      │
                                      ▼
声明式协议注册表（src/researchstat/protocols/data/）
  ├─ clinical_v1.yaml（5 项临床高频核心协议）
  └─ v1.yaml（11 项经典统计协议）—— 共 16 项受约束协议
                                      │
                                      ▼
双引擎统计与诊断层（Python 3.12 + R 4.6.2）
  ├─ 强制前置检验：Shapiro-Wilk（n≤5000）/ Anderson-Darling（n>5000）+ Levene 方差齐性
  ├─ 回归诊断：精确 VIF（多重共线性告警）、ROC-AUC（C-statistic）、EPV<10 过拟合预警
  └─ 交叉核验容差：连续量相对误差 ≤ 1e-8 ｜ P 值绝对误差 ≤ 1e-6 ｜ 蒙特卡洛精确检验 4×SE
                                      │
                                      ▼
出版级导出与审计层（src/researchstat/reporting/, figures/, audit/）
  └─ 中华医学会规范 A4 Word 三线表 + 确定性中文文案 + 300 dpi 图表（PNG/SVG/PDF/TIFF）+ SHA-256 审计 ZIP
```

---

## 三、声明式协议注册表（16 项：1 项单引擎基线表汇总 + 15 项双引擎交叉验证推断）

- **临床高频核心协议（`clinical_v1.yaml`，5 项）**：
  - `table1_clinical_v1`：临床基线特征表（自动区分正态/偏态/分类/中文有序等级变量；独立标识为单引擎汇总）
  - `auto_group_comparison_v1`：定量资料强制防呆比较（自动分流 Student t / Welch t / Mann-Whitney U / ANOVA+Tukey / Kruskal-Wallis+Dunn）
  - `chi_square_fisher_v1`：分类资料列联表检验（Pearson χ² / Yates 校正 / Fisher 精确 / 稀疏 R×C 蒙特卡洛 `B=10000`）
  - `auto_correlation_v1`：双变量相关性自动分流（Pearson / Spearman）
  - `logistic_regression_v1`：二元 Logistic 回归（β、SE、Wald z、P、OR 与自定义 CI%、ROC-AUC、VIF、EPV）
- **经典统计协议（`v1.yaml`，11 项）**：涵盖单样本/独立样本/配对 t 检验、Welch t 检验、Mann-Whitney U、单因素/双因素 ANOVA、Kruskal-Wallis、Pearson/Spearman 相关与多元线性回归等。

---

## 四、实测验证基线（V1.2）

### 4.1 自动化测试与数值基准
- **后端全量测试**（`pytest`）：`160 passed, 0 failed`（覆盖统计内核、NIST StRD `norris` 回归认证、大样本 `n=12,000` Anderson-Darling 正态性检验、脏数据/编码容错、未注册设计前置拦截、JSON 容错清洗及 Web API）。
- **前端构建与守卫测试**：`tsc --noEmit && vite build` 零错误，`node --test` `8/8 passed`。
- **R 镜像一致性**：`r_engine/run_analysis.R` 与打包脚本 `src/researchstat/engine/scripts/run_analysis.R` SHA-256 逐字节一致。

### 4.2 真实公开临床队列交叉验证（UCI Heart Failure, n=299）
数据来源：UCI ML Repository ID 519（Chicco & Jurman, 2020, *BMC Med Inform Decis Mak*, 20:16, CC BY 4.0），存活 203 例，死亡 96 例。
- **1 项单引擎基线表汇总（Table 1）+ 7 项双引擎交叉验证场景 `100% PASS`**（累计核验 204 项数值指标）：常规参数/非参数/列联表误差达 `10^-15` 量级；6 协变量多因素 Logistic 回归连续量最大相对差 `2.553e-10`、P 值绝对差 `1.440e-13`；ROC-AUC=`0.797`、EPV=`16.00`、max VIF=`1.08`。
- 完整明细见 [REAL_CLINICAL_VALIDATION_REPORT.md](../examples/real_clinical_uci_hf/REAL_CLINICAL_VALIDATION_REPORT.md) 与 [MULTI_MODEL_STRESS_AND_SPSS_BENCHMARK.md](../examples/real_clinical_uci_hf/MULTI_MODEL_STRESS_AND_SPSS_BENCHMARK.md)。

### 4.3 真实大模型多场景规划与多模型压力测试
- **8 场景临床规划评估（`zai-org/GLM-5.3-Flash`，OpenAI 兼容 API）**：`8/8 PASS`（直连平均耗时 `26.39 s`；KM/Cox `0.00 s` 零外发拦截），6 项直通双引擎 `6/6 PASS`（149 项指标，连续量最大相对差 `2.672e-10`），全场景 `raw_rows_sent=False`。
- **三模型 + 离线基线压力测试**：三款 OpenAI 兼容 API 模型（均为仅传脱敏画像模式，不含本地 Ollama 权重实测）在模糊建模、缺列配对、双因素交互、口语卡方、Prompt 注入、有序等级、隐蔽生存分析拦截及混杂线性回归上均实现 **`8/8 PASS`**。详见 [REAL_LLM_EVALUATION_REPORT.md](../examples/real_clinical_uci_hf/REAL_LLM_EVALUATION_REPORT.md)。

---

## 五、本地复现命令

```powershell
# 一键启动 Web 平台
.\.venv\Scripts\python.exe run_platform.py

# 全量测试
.\.venv\Scripts\python.exe -m pytest -o addopts='' -q tests
npm --prefix frontend run build
npm --prefix frontend test

# 复现真实临床队列验证与性能基准
.\.venv\Scripts\python.exe examples\real_clinical_uci_hf\run_real_clinical_validation.py
.\.venv\Scripts\python.exe benchmarks\run_performance.py
```

---

## 六、V2.0 演进路线
1. 补充经 Python/R 双引擎交叉验证的**护理与临床高频统计协议包**：**护理量表信效度分析（Cronbach's α、KMO 检验、Bartlett 球形检验与探索性因子分析 EFA）**、**配对非参数检验（Wilcoxon 符号秩、Friedman、McNemar）**及**生存分析（Kaplan-Meier、Log-rank、Cox 比例风险回归）**；**倾向性评分匹配（PSM）**列为选做/探索性拓展模块。
2. 开展脱敏护理量表与回顾性队列实证、SUS 可用性测评及医院内网本地轻量化模型（如 `qwen2.5:7b`）真实部署调优。
