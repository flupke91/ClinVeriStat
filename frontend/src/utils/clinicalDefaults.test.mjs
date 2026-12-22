import assert from "node:assert/strict";
import test from "node:test";
import {
  buildExecutionParams,
  computeLinkedCiLevel,
  getMissingRequiredRoles,
  resolveDefaultPositiveLabel,
  resolveEffectiveAlternative,
} from "./clinicalDefaults.ts";

test("computeLinkedCiLevel aligns two-sided (1-a) and one-sided (1-2a)", () => {
  assert.equal(computeLinkedCiLevel(0.05, "two-sided"), 0.95);
  assert.equal(computeLinkedCiLevel(0.05, "less"), 0.9);
  assert.equal(computeLinkedCiLevel(0.05, "greater"), 0.9);
  assert.equal(computeLinkedCiLevel(0.01, "two-sided"), 0.99);
  assert.equal(computeLinkedCiLevel(0.01, "greater"), 0.98);
});

test("getMissingRequiredRoles detects missing protocol roles", () => {
  const emptyDraft = { group: "", outcome: "", factor2: "", paired_by: "", predictors: [] };
  assert.deepEqual(
    getMissingRequiredRoles({ required_roles: ["group", "outcome"] }, emptyDraft),
    ["分组变量", "结局变量"]
  );
  assert.deepEqual(
    getMissingRequiredRoles(
      { required_roles: ["group", "outcome"] },
      { ...emptyDraft, group: "分组", outcome: "SAS评分" }
    ),
    []
  );
  assert.deepEqual(
    getMissingRequiredRoles({ required_roles: ["outcome", "predictors"] }, { ...emptyDraft, outcome: "结局" }),
    ["自变量/协变量"]
  );
});

test("resolveDefaultPositiveLabel handles Chinese, English, and Node_positive word boundary", () => {
  assert.equal(resolveDefaultPositiveLabel(["再入院", "未再入院"]), "再入院");
  assert.equal(resolveDefaultPositiveLabel(["Event", "No"]), "Event");
  assert.equal(resolveDefaultPositiveLabel(["Complication", "None"]), "Complication");
  // "Node_positive" must NOT be misclassified as negative "no"
  assert.equal(resolveDefaultPositiveLabel(["Negative", "Node_positive"]), "Node_positive");
  assert.equal(resolveDefaultPositiveLabel(["0", "1"]), "1");
});

test("N01: buildExecutionParams aligns 3-group to two-sided 95% and keeps 2-group one-sided 90%", () => {
  const autoCmp = { method: "auto_group_comparison", supports_alternative: true };
  const dataset = {
    profile: {
      columns: [
        { name: "g2", categories: ["对照组", "干预组"], unique_count: 2 },
        { name: "g3", categories: ["A", "B", "C"], unique_count: 3 },
      ],
    },
  };

  // 2-group one-sided -> greater / 0.90
  const p2 = buildExecutionParams(autoCmp, dataset, {
    group: "g2",
    alpha: 0.05,
    ci_level: 0.95,
    ci_linked: true,
    alternative: "greater",
  });
  assert.equal(p2.altSupported, true);
  assert.equal(p2.effectiveAlternative, "greater");
  assert.equal(p2.effectiveCiLevel, 0.9);

  // Switch 2 -> 3 groups -> forced two-sided / 0.95 (no silent 90% divergence)
  const p3 = buildExecutionParams(autoCmp, dataset, {
    group: "g3",
    alpha: 0.05,
    ci_level: 0.9,
    ci_linked: true,
    alternative: "greater",
  });
  assert.equal(p3.altSupported, false);
  assert.equal(p3.effectiveAlternative, "two-sided");
  assert.equal(p3.effectiveCiLevel, 0.95);

  // Switch 3 -> 2 groups -> stored alternative is already normalized to two-sided, stays clean 95%
  const normalizedOnSwitch = resolveEffectiveAlternative(autoCmp, 3, "greater");
  const backTo2 = buildExecutionParams(autoCmp, dataset, {
    group: "g2",
    alpha: 0.05,
    ci_level: 0.95,
    ci_linked: true,
    alternative: normalizedOnSwitch,
  });
  assert.equal(backTo2.altSupported, true);
  assert.equal(backTo2.effectiveAlternative, "two-sided");
  assert.equal(backTo2.effectiveCiLevel, 0.95);
});
