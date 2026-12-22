# 真实大模型（OpenAI 兼容 API）AI 规划模块端到端评估报告

- **项目全称**：循证数核：面向临床与护理科研的LLM协议约束及双引擎可复现统计平台研发
- **测试数据集**：`uci_heart_failure_299_zh.csv`（UCI Heart Failure 真实临床队列，N = 299 例）
- **推理接口模式**：标准 OpenAI 兼容 API（端点与密钥均已脱敏，未入库）
- **实测模型**：`zai-org/GLM-5.3-Flash`（探测连通延迟 **3983 ms**，可用模型 25 个）
- **统计计算引擎**：Python 3.12.10 + R 4.6.2
- **核心汇总**：8 项真实临床规划场景 **`8/8` 全部通过**；大模型直连平均耗时 **`26.39 s`**（范围 `19.22–34.63 s`）；6 项直通双引擎场景 **`6/6` PASS**（累计核验 **149** 项，连续量最大相对差 **`2.672e-10`**，P 值最大绝对差 **`1.695e-13`**）；全场景 **`raw_rows_sent = False`**。

## 一、8 场景实测明细

| 编号 | 自然语言临床提问 | 来源 | 推荐协议 | 关键变量与参数 | 规划耗时 | 规划校验 | 双引擎核验 |
| :--- | :--- | :---: | :--- | :--- | :---: | :---: | :---: |
| C1_table1 | 帮我生成按随访死亡结局分组的临床基线特征表 Table 1 | `llm_openai` | `table1_clinical_v1` | grp=随访死亡结局, out=—, α=0.05, CI=95%, alt=two-sided | 33.67s | PASS | 单引擎结构已核 |
| C2_two_group_skew | 比较死亡组和存活组患者的血清肌酐水平是否存在差异 | `llm_openai` | `auto_group_comparison_v1` | grp=随访死亡结局, out=血清肌酐_mg_dL, α=0.05, CI=95%, alt=two-sided | 26.09s | PASS | PASS（17 项） |
| C3_three_group_lvef | 比较不同LVEF分级三组患者的血清肌酐差异 | `llm_openai` | `auto_group_comparison_v1` | grp=LVEF分级, out=血清肌酐_mg_dL, α=0.05, CI=95%, alt=two-sided | 19.27s | PASS | PASS（26 项） |
| C4_contingency | 分析高血压与随访死亡结局之间是否存在统计学关联 | `llm_openai` | `chi_square_fisher_v1` | grp=高血压, out=随访死亡结局, α=0.05, CI=95%, alt=two-sided | 34.63s | PASS | PASS（22 项） |
| C5_multivar_logistic | 分析年龄、左室射血分数_pct、血清肌酐_mg_dL和血钠_mEq_L是否是随访死亡结局的独立危险因素，计算OR值和95%CI | `llm_openai` | `logistic_regression_v1` | grp=—, out=随访死亡结局, α=0.05, CI=95%, alt=two-sided, preds=年龄,左室射血分数_pct,血清肌酐_mg_dL,血钠_mEq_L | 27.26s | PASS | PASS（63 项） |
| C6_bivariate_corr | 分析左室射血分数_pct和血清肌酐_mg_dL之间的相关性 | `llm_openai` | `auto_correlation_v1` | grp=—, out=血清肌酐_mg_dL, α=0.05, CI=95%, alt=two-sided, preds=左室射血分数_pct | 19.22s | PASS | PASS（4 项） |
| C7_unsupported_km_cox | 基于随访天数做 Kaplan-Meier 生存分析和 Cox 比例风险回归 | `offline_wizard` | `None` | grp=—, out=—, α=0.05, CI=95%, alt=two-sided | 0.0s | PASS | 零外发拦截 |
| C8_one_sided_alpha01 | 比较死亡组血清肌酐是否显著高于存活组（单侧检验，α=0.01） | `llm_openai` | `auto_group_comparison_v1` | grp=随访死亡结局, out=血清肌酐_mg_dL, α=0.01, CI=98%, alt=greater | 24.58s | PASS | PASS（17 项） |

## 二、通过真实大模型联调暴露并修复的 4 项工程缺陷

1. **云端/本地模式未前置拦截未注册设计**：此前 `_UNSUPPORTED_DESIGN_PATTERNS` 仅在离线向导中拦截，接入真实 `GLM-5.3-Flash` 后面对 Kaplan-Meier / Cox 提问时模型会勉强映射到 `logistic_regression_v1`。现已在 `ClinicalAIPlanner.recommend()` 入口处**全模式强制拦截（零网络外发）**，并允许 LLM 协议白名单返回 `null`。
2. **真实大模型 JSON 字段偶发 `null` 触发 Pydantic `ValidationError`**：已为 `_RawLLMOutput` 补齐 `mode="before"` 字段清洗器，兼容 `predictors: null`、`reference_levels` 含空值等现实输出。
3. **双变量相关性与 Table 1 角色约定差异**：真实模型偶尔将相关性双变量同时放入 `predictors` 留空 `outcome`，或在 Table 1 中重复填入 `outcome=group`。现已在白名单校验后自动归一化为确定性角色。
4. **单侧检验联动 `1-2α` CI 保护与推理超时调优**：在用户未显式指定 CI% 时强制保持单侧 `α=0.01 → 98% CI` 口径，并将默认 `timeout_seconds` 由 `35s` 调整至 `60s`（支持 `LLM_TIMEOUT_SECONDS` 配置），适配推理型模型延迟。
