# 循证数核临床科研统计交叉验证系统 · Python / R 双引擎交叉验证对比报告

- **生成时间 (UTC)**：`2026-12-20T03:45:24.089802+00:00`
- **演示数据集**：`nursing_intervention_demo.csv`（120 例 × 10 列）
- **脏数据清洗**：自动识别并清洗 `4` 个明确缺失标记（`NA` / 空白；`999` 等疑似编码默认保留原值并提示）
- **Table 1 基线汇总**：共自动生成 `14` 行指标记录
- **R 双引擎状态**：已启用

| 临床验证场景 | 注册协议 | 实际分流/检验 | 比对项数 | 最大连续相对误差 | 最大 P 值绝对误差 | 结论 |
|---|---|---|---:|---:|---:|---|
| 定量资料自动分流（正态：干预后焦虑评分_SAS） | `auto_group_comparison_v1` | `independent_t_test_student_v1` | 11 | 2.29e-15 | 3.41e-23 | **通过** |
| 定量资料自动分流（偏态：住院总费用_元） | `auto_group_comparison_v1` | `mann_whitney_u_v1` | 5 | 5.34e-16 | 6.07e-18 | **通过** |
| 分类资料检验（护理分组 × 30天再入院） | `chi_square_fisher_v1` | `chi2_pearson` | 12 | 8.32e-16 | 6.78e-21 | **通过** |
| 相关性自动分流（住院天数 vs 住院总费用_元） | `auto_correlation_v1` | `spearman_correlation_v1` | 4 | 3.76e-16 | 3.92e-54 | **通过** |
| 二元 Logistic 回归（30天再入院危险因素） | `logistic_regression_v1` | `logistic_regression_v1` | 53 | 3.08e-10 | 1.74e-14 | **通过** |
| NIST StRD norris 认证回归基准 | `linear_regression_v1` | `linear_regression_v1` | 23 | 2.46e-12 | 6.58e-13 | **通过** |

> 验收阈值：连续型统计量相对误差 ≤ `1e-8`，P 值绝对误差 ≤ `1e-6`。

© 2026 循证数核临床科研统计交叉验证系统 · 开源自主可控医学科研统计平台
