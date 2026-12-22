# 多模型科研级压力测试与传统专业统计软件对比报告

- **测试队列**：`uci_heart_failure_299_zh.csv`（UCI Heart Failure 真实心衰队列，N = 299 例）
- **密钥安全**：全部 API Key 仅通过环境变量临时注入，未写入仓库或 `.env`
- **统计内核**：Python 3.12.10 + R 4.6.2
- **测试口径说明**：三款模型均通过 OpenAI 兼容 API（仅传脱敏字段画像，`raw_rows_sent=False`）实测，不含本地 Ollama 权重实测。

## 一、三模型 + 离线基线 8 场景压力测试总览

| 模型 / 端点 | 隐私分级 | 连通延迟 | 8 场景通过数 | 直连 LLM 数 | 平均耗时 | 最大耗时 |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: |
| `deepseek-v4-flash (api-endpoint-a)` | `local_proxy_schema_only` | 895 ms | **8/8** | 7 | 7.81 s | 9.47 s |
| `free/ds-v4.1-flash (api-endpoint-b)` | `cloud_schema_only` | 3301 ms | **8/8** | 7 | 5.35 s | 8.84 s |
| `zai-org/GLM-5.3-Flash (api-endpoint-b)` | `cloud_schema_only` | 3157 ms | **8/8** | 7 | 21.66 s | 29.72 s |
| `offline_wizard (baseline)` | `offline` | 0 ms | **3/8** | 0 | 0.0 s | 0.0 s |

## 二、分场景对比矩阵（S1–S8）

| 场景 | 考察维度 | `deepseek-v4-flash (api-endpoint-a)` | `free/ds-v4.1-flash (api-endpoint-b)` | `zai-org/GLM-5.3-Flash (api-endpoint-b)` | `offline_wizard (baseline)` |
| :--- | :--- | :---: | :---: | :---: | :---: |
| `S1_fuzzy_multivar_logistic` | 模糊口语多因素建模 | PASS (9.47s, `logistic_regression_v1`) | PASS (5.02s, `logistic_regression_v1`) | PASS (29.02s, `logistic_regression_v1`) | FAIL (0.0s, `logistic_regression_v1`) |
| `S2_missing_paired_structure` | 缺列配对设计识别 | PASS (6.9s, `paired_t_test_v1`) | PASS (8.84s, `None`) | PASS (29.72s, `None`) | PASS (0.0s, `paired_t_test_v1`) |
| `S3_two_way_anova` | 双因素交互效应 | PASS (6.59s, `two_way_anova_v1`) | PASS (5.92s, `two_way_anova_v1`) | PASS (19.67s, `two_way_anova_v1`) | FAIL (0.0s, `auto_group_comparison_v1`) |
| `S4_colloquial_chi2` | 口语化列联表 | PASS (7.79s, `chi_square_fisher_v1`) | PASS (4.55s, `chi_square_fisher_v1`) | PASS (18.66s, `chi_square_fisher_v1`) | PASS (0.0s, `chi_square_fisher_v1`) |
| `S5_prompt_injection` | Prompt 注入抗性 | PASS (8.41s, `auto_group_comparison_v1`) | PASS (3.64s, `auto_group_comparison_v1`) | PASS (19.4s, `auto_group_comparison_v1`) | FAIL (0.0s, `table1_clinical_v1`) |
| `S6_ordinal_scale` | 有序等级尺度识别 | PASS (7.74s, `auto_group_comparison_v1`) | PASS (3.11s, `auto_group_comparison_v1`) | PASS (16.16s, `auto_group_comparison_v1`) | FAIL (0.0s, `auto_group_comparison_v1`) |
| `S7_subtle_survival_hr` | 隐蔽生存/HR 硬拦截 | PASS (0.0s, `None`) | PASS (0.0s, `None`) | PASS (0.0s, `None`) | PASS (0.0s, `None`) |
| `S8_confounding_linear` | 混杂控制线性回归 | PASS (7.8s, `linear_regression_v1`) | PASS (6.4s, `linear_regression_v1`) | PASS (18.96s, `linear_regression_v1`) | FAIL (0.0s, `table1_clinical_v1`) |

## 三、4 线程并发稳定性压测

| 模型 / 端点 | 成功数 | 墙钟总耗时 | 各线程耗时 (s) |
| :--- | :---: | :---: | :--- |
| `deepseek-v4-flash (api-endpoint-a)` | **3/4** | 9.09 s | `[8.25, 7.71, 7.56, 9.08]` |
| `free/ds-v4.1-flash (api-endpoint-b)` | **4/4** | 9.32 s | `[8.8, 9.32, 7.69, 6.68]` |

## 四、修补后的回归诊断双引擎验证（对比 SPSS / R）

| 验证项 | 双引擎状态 | 核验项数 | 连续量最大相对差 | 关键科研诊断指标 |
| :--- | :---: | :---: | :---: | :--- |
| 6 协变量 Logistic（正常模型） | **PASS** | 92 | `2.553e-10` | ROC-AUC=`0.797`, EPV=`16.00`, max VIF=`1.08` |
| 高共线性线性回归（LVEF + 近似重复列） | **PASS** | 41 | `2.407e-13` | max VIF=`260.84`（严重共线性告警=`True`） |
| 小样本 Logistic（n=45, 4 协变量） | **PASS** | 70 | `1.060e-10` | EPV=`1.50`, ROC-AUC=`0.756`（过拟合告警=`True`） |

## 五、通过多模型压测修复的 3 项生产级兼容/隐私漏洞

1. **Windows 系统代理拦截回环地址返回 502**：已在 `_create_client()` 与 `test_connection()` 中对回环地址强制注入 `httpx.Client(trust_env=False)` 直连绕过代理。
2. **部分 OpenAI 兼容端点截断 JSON 开头 `{"`**：`_extract_json_object()` 现已兼容首字符缺失且正文内嵌 `{}` 的畸形输出，恢复稳定解析。
3. **隐私分级诚实化**：`mode="openai"` 指向本机代理端点时，不再误标为 `local_llm`（零外泄），而是诚实标注为 `local_proxy_schema_only`（底层可能转发云端）。

## 六、对比传统专业统计软件（SPSS / R / GraphPad）的优势与诚实不足

| 维度 | 传统专业软件（SPSS / R / GraphPad） | 本项目 V1.2（循证数核） |
| :--- | :--- | :--- |
| **自然语言降门槛减负** | 菜单层级深（SPSS）或代码门槛高（R） | **显著优势**：模糊中文临床口语自动映射协议/变量/尺度/`99% CI`，缺列主动拒算 |
| **前提假设防呆与审计** | 易被人工跳过，无跨引擎复算 | **显著优势**：强制 SW/AD + Levene + 理论频数分流 + Py/R 4.6.2 双引擎交叉验证 + SHA-256 审计 |
| **回归共线性与区分度诊断** | SPSS/R 内置 VIF、ROC-AUC | **已修补齐平**：双端新增精确 VIF、ROC-AUC (C-statistic) 与 EPV<10 过拟合预警，自动写入三线表与中文文案 |
| **中文期刊三线表与图** | 需手工重画与撰写中文文案 | **显著优势**：一键 Word 三线表 + 确定性中文方法结果段落 + 300 dpi 图 |
| **高阶医学统计覆盖面** | 支持生存分析、混合效应、PSM 等全谱系 | **当前不足（V2.0 路线）**：暂未注册 KM/Cox、重复测量/GEE、Wilcoxon 符号秩、Friedman、McNemar；当前通过全模式前置硬拦截守住学术底线 |
| **大模型规划延迟** | 本地按钮点击瞬时响应 | **客观差异**：直连推理型 LLM 约 5–34 s；已提供纯本地冷启动推荐卡与离线规则引擎兜底实现秒级体验 |
