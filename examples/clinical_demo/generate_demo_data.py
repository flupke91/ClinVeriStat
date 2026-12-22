"""Generate realistic anonymized clinical nursing intervention demo dataset.

Covers:
- Chinese column headers & PII columns (for privacy redaction demo)
- Dirty missing tokens (NA, 999, '-', blank)
- Normally distributed outcome (干预后焦虑评分_SAS -> Student t)
- Heavily skewed outcome (住院总费用_元 -> automatic Mann-Whitney U)
- Correlated skewed pair (住院天数 vs 住院总费用_元 -> Spearman)
- Binary outcome (30天再入院 -> Chi-square / Logistic Regression with OR & 95% CI)
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd


def generate_nursing_demo_csv(output_path: str | Path | None = None, seed: int = 2026) -> Path:
    rng = np.random.default_rng(seed)
    n_per_group = 60
    n = n_per_group * 2

    groups = np.array(["常规护理组"] * n_per_group + ["循证干预组"] * n_per_group)
    names = [f"模拟患者{i + 1:03d}" for i in range(n)]
    phones = [f"1390000{i + 1:04d}" for i in range(n)]
    sex = rng.choice(["男", "女"], size=n, p=[0.48, 0.52])
    edu = rng.choice(
        ["初中及以下", "高中及中专", "大专及以上"], size=n, p=[0.35, 0.40, 0.25]
    )

    age = np.round(rng.normal(64.0, 7.5, size=n), 0)
    age = np.clip(age, 42, 85)

    # Normal, equal variance -> triggers Student t
    is_inter = (groups == "循证干预组").astype(float)
    sas = np.round(54.5 - 7.7 * is_inter + rng.normal(0.0, 6.0, size=n), 1)
    sas = np.clip(sas, 25.0, 78.0)

    # Right-skewed hospital stay & cost -> triggers Mann-Whitney U & Spearman
    los_raw = rng.lognormal(mean=2.15 - 0.25 * is_inter, sigma=0.48, size=n)
    los = np.clip(np.round(los_raw, 0), 3, 45)
    cost = np.round(los * rng.lognormal(mean=7.35, sigma=0.22, size=n), 0)

    # Binary outcome driven by group, age, SAS -> realistic ~28% event rate with finite ORs
    logit = -1.2 + 0.08 * (age - 60) + 0.09 * (sas - 50) - 1.15 * is_inter
    prob = 1.0 / (1.0 + np.exp(-logit))
    readmit_bin = rng.binomial(1, prob)
    readmit = np.where(readmit_bin == 1, "再入院", "未再入院")

    df = pd.DataFrame(
        {
            "患者姓名": names,
            "联系电话": phones,
            "护理分组": groups,
            "性别": sex,
            "文化程度": edu,
            "年龄": [f"{int(v)}" for v in age],
            "干预后焦虑评分_SAS": [f"{v:.1f}" for v in sas],
            "住院天数": [f"{int(v)}" for v in los],
            "住院总费用_元": [f"{int(v)}" for v in cost],
            "30天再入院": readmit,
        }
    )

    # Inject realistic unambiguous missing markers (NA, blank) and a REAL
    # clinical value `999` (NOT a missing code!) to verify non-destructive loading.
    df.loc[4, "年龄"] = "NA"
    df.loc[67, "年龄"] = ""
    df.loc[15, "住院总费用_元"] = "NA"
    df.loc[88, "住院总费用_元"] = ""
    df.loc[22, "住院总费用_元"] = "999"

    target = (
        Path(output_path)
        if output_path is not None
        else Path(__file__).resolve().parent / "nursing_intervention_demo.csv"
    )
    target.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(target, index=False, encoding="utf-8-sig")
    return target


if __name__ == "__main__":
    out = generate_nursing_demo_csv()
    print(f"Generated clinical demo dataset: {out}")
