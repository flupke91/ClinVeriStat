# 真实公开临床数据集端到端验证报告（UCI Heart Failure, n=299）

- **验证系统**：循证数核临床科研统计交叉验证系统 V1.2.0
- **数据来源**：UCI Machine Learning Repository ID 519 — *Heart Failure Clinical Records*（Chicco & Jurman, 2020, *BMC Med Inform Decis Mak*, 20:16, CC BY 4.0）
- **原始文件 SHA-256**：`9c73cea7468ff5d517801ec050fe9993da5912fce4b56f296f8df3b38dd75912`
- **中文化队列 SHA-256**：`fab6d6c723b78b5a549dfd2bdf5aa9854609d877285b22afc7c99a6f5805d9c5`
- **队列规模**：N = 299 例真实心衰住院患者，14 个字段（存活 203 例，死亡 96 例）
- **运行引擎**：Python 3.12.10 + R 4.6.2
- **双引擎总体汇总**：7 项双引擎场景全部 **PASS**，累计核验数值项 **204** 个；连续量最大相对差 **`2.553e-10`**（容差 `≤ 1e-8`），P 值最大绝对差 **`1.440e-13`**（容差 `≤ 1e-6`）

## 一、8 项临床场景验证总览（1 项单引擎基线表 + 7 项双引擎交叉验证）

| 序号 | 验证场景 | 协议/实际分流 | 核心 P 值 | 双引擎状态 | 核验项数 | 连续量最大相对差 | P 值最大绝对差 |
| :--- | :--- | :--- | :---: | :---: | :---: | :---: | :---: |
| 1 | 基线特征汇总表（Table 1，含 LVEF 有序分级） | `table1_clinical_v1` | — | 单引擎汇总（口径/结构已核） | — | — | — |
| 2 | 定量资料自动分流：血清肌酐（mg/dL）按随访死亡结局比较 | `mann_whitney_u_v1` | <0.001 | PASS | 17 | `2.873e-15` | `6.204e-25` |
| 3 | 定量资料自动分流：左室射血分数（%）按随访死亡结局比较 | `mann_whitney_u_v1` | <0.001 | PASS | 17 | `3.262e-15` | `2.118e-22` |
| 4 | 定量资料自动分流：年龄按随访死亡结局比较 | `mann_whitney_u_v1` | <0.001 | PASS | 17 | `2.016e-15` | `1.084e-19` |
| 5 | 三组临床分层自动分流：LVEF分级 × 血清肌酐（mg/dL） | `kruskal_wallis_dunn_v1` | <0.001 | PASS | 26 | `6.627e-15` | `4.510e-17` |
| 6 | 分类资料检验：高血压 × 随访死亡结局 | `chi2_pearson` | 0.1700 | PASS | 22 | `2.359e-15` | `4.025e-15` |
| 7 | 分类资料检验：贫血 × 随访死亡结局 | `chi2_pearson` | 0.2518 | PASS | 22 | `1.860e-15` | `3.775e-15` |
| 8 | 多因素二元 Logistic 回归：随访死亡结局独立危险因素 | `logistic_regression_v1` | <0.001 (LLR) | PASS | 83 | `2.553e-10` | `1.440e-13` |

## 二、多因素二元 Logistic 回归结果（结局：死亡=1）

| 协变量 | 回归系数 β | OR | 95% CI | P 值 |
| :--- | :---: | :---: | :---: | :---: |
| 年龄 | 0.0507 | 1.052 | 1.026–1.078 | <0.001 |
| 左室射血分数_pct | -0.0672 | 0.935 | 0.909–0.962 | <0.001 |
| 血清肌酐_mg_dL | 0.6610 | 1.937 | 1.394–2.690 | <0.001 |
| 血钠_mEq_L | -0.0507 | 0.951 | 0.892–1.013 | 0.1180 |
| 高血压_是 | 0.4284 | 1.535 | 0.858–2.746 | 0.1489 |
| 贫血_是 | 0.3050 | 1.357 | 0.772–2.386 | 0.2895 |

## 三、安全边界与防呆机制实测

### 1. 未注册统计设计主动拦截（KM / Cox）
- 输入提问：`基于随访天数做 Kaplan-Meier 生存分析和 Cox 比例风险回归`
- 返回状态：`needs_more_info`（`recommended_protocol_id = None`）
- 拦截说明：识别到暂未注册的统计设计【生存分析（Kaplan-Meier / Cox）】，当前 16 项临床协议库不支持该分析，已拦截以避免误用 Table 1 替代。可从下方已支持的临床统计协议中选择替代方案。
- 隐私审计：`raw_rows_sent = False`

### 2. 不误洗 `999` 特殊编码验证
- 真实心衰队列默认缺失总数：`0`（无静默抹除）
- 边界注入验证（`血小板=999`、`随访天数=999`）：默认模式保留原值 **`999.0` / `999.0`**；仅用户显式勾选 `treat_999_as_missing=True` 后才清洗为缺失（`True` / `True`）。

## 四、生成物清单

- `outputs/Table1_心衰队列基线特征表.docx`
- `outputs/定量比较_血清肌酐_三线表.docx` / `outputs/fig_creatinine_boxplot/boxplot_figure.png`
- `outputs/定量比较_左室射血分数_三线表.docx` / `outputs/fig_lvef_boxplot/boxplot_figure.png`
- `outputs/定量比较_年龄_三线表.docx` / `outputs/fig_age_boxplot/boxplot_figure.png`
- `outputs/三组分层_LVEF分级_血清肌酐_三线表.docx` / `outputs/fig_lvef3_creatinine_boxplot/boxplot_figure.png`
- `outputs/分类检验_高血压_死亡结局_三线表.docx` / `outputs/fig_hypertension_bar/bar_figure.png`
- `outputs/分类检验_贫血_死亡结局_三线表.docx` / `outputs/fig_anaemia_bar/bar_figure.png`
- `outputs/多因素Logistic回归_死亡结局_三线表.docx` / `outputs/fig_logistic_forest/forest_figure.png`
