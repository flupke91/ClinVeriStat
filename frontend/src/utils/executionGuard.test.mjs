import assert from "node:assert/strict";
import test from "node:test";
import { createExecutionGuard, runGuardedExecution } from "./executionGuard.ts";

function createDeferred() {
  let resolve;
  let reject;
  const promise = new Promise((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

test("N02: editing params mid-flight discards stale response A", async () => {
  const guard = createExecutionGuard();
  const reqA = createDeferred();
  let runData = null;
  let executing = false;

  const taskA = runGuardedExecution(guard, () => reqA.promise, {
    onStart: () => {
      executing = true;
    },
    onSuccess: (res) => {
      runData = res;
    },
    onError: () => {
      runData = "error";
    },
    onFinishCurrent: () => {
      executing = false;
    },
  });

  // User edits draft mid-flight -> invalidate
  guard.invalidate();
  runData = null;
  executing = false;

  reqA.resolve({ id: "A" });
  const outcome = await taskA;
  assert.equal(outcome.applied, false);
  assert.equal(runData, null);
  assert.equal(executing, false);
});

test("N02: switching dataset mid-flight discards stale response A", async () => {
  const guard = createExecutionGuard();
  const reqA = createDeferred();
  const applied = [];

  const taskA = runGuardedExecution(guard, () => reqA.promise, {
    onSuccess: (res) => applied.push(res),
    onError: (err) => applied.push(err),
  });

  // User uploads dataset B -> invalidate
  guard.invalidate();
  reqA.reject(new Error("old dataset failed"));

  const outcome = await taskA;
  assert.equal(outcome.applied, false);
  assert.deepEqual(applied, []);
});

test("N02: request A resolving after newer request B keeps only B and executing state", async () => {
  const guard = createExecutionGuard();
  const reqA = createDeferred();
  const reqB = createDeferred();
  let runData = null;
  let executing = false;

  const taskA = runGuardedExecution(guard, () => reqA.promise, {
    onStart: () => {
      executing = true;
    },
    onSuccess: (res) => {
      runData = res;
    },
    onError: () => {
      runData = "errA";
    },
    onFinishCurrent: () => {
      executing = false;
    },
  });

  const taskB = runGuardedExecution(guard, () => reqB.promise, {
    onStart: () => {
      executing = true;
    },
    onSuccess: (res) => {
      runData = res;
    },
    onError: () => {
      runData = "errB";
    },
    onFinishCurrent: () => {
      executing = false;
    },
  });

  // Request B finishes first
  reqB.resolve({ id: "B" });
  const outB = await taskB;
  assert.equal(outB.applied, true);
  assert.deepEqual(runData, { id: "B" });
  assert.equal(executing, false);

  // Stale request A finishes later -> must NOT overwrite B
  reqA.resolve({ id: "A" });
  const outA = await taskA;
  assert.equal(outA.applied, false);
  assert.deepEqual(runData, { id: "B" });
  assert.equal(executing, false);
});

test("N02: normal single request applies result cleanly", async () => {
  const guard = createExecutionGuard();
  let runData = null;
  let executing = false;

  const outcome = await runGuardedExecution(guard, async () => ({ id: "OK" }), {
    onStart: () => {
      executing = true;
    },
    onSuccess: (res) => {
      runData = res;
    },
    onError: () => {
      runData = "err";
    },
    onFinishCurrent: () => {
      executing = false;
    },
  });
  assert.equal(outcome.applied, true);
  assert.deepEqual(runData, { id: "OK" });
  assert.equal(executing, false);
});
