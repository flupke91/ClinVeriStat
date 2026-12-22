export interface ExecutionGuard {
  begin: () => number;
  invalidate: () => number;
  isCurrent: (token: number) => boolean;
  current: () => number;
}

/**
 * Monotonic token guard preventing stale in-flight analysis responses
 * from overwriting newer drafts, datasets, or subsequent executions (N02).
 */
export function createExecutionGuard(): ExecutionGuard {
  let version = 0;
  return {
    begin() {
      version += 1;
      return version;
    },
    invalidate() {
      version += 1;
      return version;
    },
    isCurrent(token: number) {
      return token === version;
    },
    current() {
      return version;
    },
  };
}

export async function runGuardedExecution<T>(
  guard: ExecutionGuard,
  executor: () => Promise<T>,
  callbacks: {
    onStart?: () => void;
    onSuccess: (result: T) => void;
    onError: (error: unknown) => void;
    onFinishCurrent?: () => void;
  }
): Promise<{ applied: boolean; token: number }> {
  const token = guard.begin();
  callbacks.onStart?.();
  try {
    const result = await executor();
    if (!guard.isCurrent(token)) {
      return { applied: false, token };
    }
    callbacks.onSuccess(result);
    return { applied: true, token };
  } catch (error) {
    if (!guard.isCurrent(token)) {
      return { applied: false, token };
    }
    callbacks.onError(error);
    return { applied: false, token };
  } finally {
    if (guard.isCurrent(token)) {
      callbacks.onFinishCurrent?.();
    }
  }
}
