import type { LocalModelStatus } from "@t3tools/contracts/ipc";

export type LocalRun = LocalModelStatus["runs"][number];

const localDate = new Intl.DateTimeFormat("zh-CN");
const active = new Set([
  "preparing",
  "queued",
  "starting",
  "running",
  "waiting",
  "requested",
  "in_progress",
]);

export function localConversationStatus(
  snapshot: LocalModelStatus,
  threadId: string,
  rootThreadId: string,
  now: number,
) {
  const updated = Date.parse(snapshot.updatedAt);
  const age = now - updated;
  const fresh = age >= -2_000 && age < 12_000;
  const sameDay = Number.isFinite(updated) && localDate.format(now) === localDate.format(updated);
  const runs = new Map<string, LocalRun>();
  const recentSwitches: Array<{
    startedAt: string | null;
    change: NonNullable<LocalRun["switches"]>[number];
  }> = [];
  // Active runs come first in the feed. Keep one row per task, even during a queued follow-up.
  for (const run of snapshot.runs) {
    if (
      run.threadId !== threadId &&
      run.threadId !== rootThreadId &&
      run.rootThreadId !== rootThreadId
    )
      continue;
    for (const change of run.switches ?? []) {
      if (recentSwitches.length < 4) recentSwitches.push({ startedAt: run.startedAt, change });
    }
    const prior = runs.get(run.threadId);
    if (!prior || (active.has(run.status) && !active.has(prior.status)))
      runs.set(run.threadId, run);
  }
  const priority = (run: LocalRun) =>
    run.threadId === threadId ? 0 : run.role === "main" ? 1 : active.has(run.status) ? 2 : 3;
  const tasks = [...runs.values()].sort((a, b) => priority(a) - priority(b));
  return {
    fresh,
    sameDay,
    tasks,
    recentSwitches,
    current: runs.get(threadId),
    total: Object.values(snapshot.today).reduce((sum, count) => sum + count, 0),
  };
}
