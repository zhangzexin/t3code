import type { LocalModelStatus } from "@t3tools/contracts/ipc";
import { localConversationStatus, type LocalRun } from "@t3tools/client-runtime/local-model-status";
import { ActivityIcon, ChevronDownIcon, CornerDownRightIcon } from "lucide-react";
import { useEffect, useId, useState } from "react";
import { SharedTooltipTrigger } from "../ui/shared-tooltip";
import { cn } from "~/lib/utils";

// The Mac-only Workbench extension uses Chinese in every application locale.
const copy = {
  // oxlint-disable-next-line t3code/no-untranslated-copy -- This private Mac panel is explicitly Chinese in all locales.
  heading: "模型动态",
  unavailable: "暂无数据",
  loading: "读取中",
  missing: "本对话暂无记录",
  live: "实时",
  expired: "已过期",
  previous: "上次采集",
  atSample: "采集时",
  main: "主任务",
  child: "子任务",
  fallback: "切换",
  updated: "更新",
  noQuota: "暂无额度数据",
  remaining: "剩余",
  last: "上次剩余",
  tasks: (count: number) => "本对话 · " + count + " 个任务",
  count: (day: string, count: number | undefined) => day + " " + (count ?? "未知") + " 轮",
  local: (day: string, count: number) => "本机" + day + " " + count + " 轮",
  daily: (day: string) => "本机" + day + "轮次",
};

type ReadStatus = () => Promise<LocalModelStatus | null>;
const pools = [
  ["codex", "Codex 共享", "bg-info"],
  ["claude", "Claude / GPT 共享", "bg-warning"],
  ["gemini", "Gemini 共享", "bg-success"],
] as const;

const states: Record<string, string> = {
  preparing: "准备中",
  queued: "排队中",
  starting: "启动中",
  requested: "已请求",
  running: "运行中",
  in_progress: "运行中",
  waiting: "等待中",
  completed: "已完成",
  interrupted: "已中断",
  failed: "失败",
  cancelled: "已取消",
  rolled_back: "已回退",
  suggested: "已建议，未确认委派",
  unavailable: "没有可用候选",
};
const names: Record<string, string> = {
  "gpt-6.3-astra": "GPT-6.3 Astra",
  "gpt-6.2-sol": "GPT-6.2 Sol",
  "gpt-6-luna": "GPT-6 Luna",
  "claude-opus-5-5": "Claude Opus 5.5",
  "claude-sonnet-5-5": "Claude Sonnet 5.5",
  "gemini-4-neon": "Gemini 4 Neon",
  "gemini-helium": "Gemini Helium",
};
const levels: Record<string, string> = {
  minimal: "Minimal",
  low: "Low",
  medium: "Medium",
  high: "High",
  xhigh: "XHigh",
  max: "Max",
  ultra: "Ultra",
  persistent: "Persistent",
};

function modelName(model: string | null) {
  return model ? (Object.hasOwn(names, model) ? names[model] : model) : "未知模型";
}

function effort(run: LocalRun) {
  if (!run.effort || run.source === "unknown") return "强度未知";
  const level = Object.hasOwn(levels, run.effort) ? levels[run.effort] : run.effort;
  return (run.source === "actual" ? "实际 " : "请求 ") + level;
}

const reasons: Record<string, string> = {
  unknown: "原因未知",
  pool_excluded: "已排除共享池",
  model_excluded: "模型不可用",
  exhausted: "额度耗尽",
  unknown_or_reserve: "余量未知或低于保留线",
  media_reserve: "保留多模态额度",
  command_reserve: "保留主控额度",
};
const roles: Record<string, string> = {
  architecture_review: "架构审查",
  algorithm_review: "算法审查",
  concurrency_review: "并发审查",
  diff_review: "改动审查",
  ui_review: "界面审查",
  media: "多模态",
  long_context: "长上下文",
  implement: "执行",
  routine: "日常",
  test: "测试",
  complex: "复杂任务",
};

function effortDetail(run: LocalRun) {
  if (run.source !== "actual") return effort(run) + " · 实际未知";
  const requested = run.requestedEffort;
  if (requested)
    return (
      "请求 " +
      (Object.hasOwn(levels, requested) ? levels[requested] : requested) +
      " · " +
      effort(run)
    );
  return (
    (run.role === "main" &&
    run.model &&
    ["gpt-6.3-astra", "gpt-6-luna", "gpt-6.2-sol"].includes(run.model)
      ? "请求未指定 · "
      : "") + effort(run)
  );
}

function statusHeadline(current: LocalRun | undefined, updatedAt: string, fresh: boolean) {
  if (!fresh) return copy.previous + " " + clock(updatedAt);
  return current
    ? [modelName(current.model), state(current), effort(current)].join(" · ")
    : copy.missing;
}

function state(run: { status: string }) {
  return Object.hasOwn(states, run.status) ? states[run.status] : "状态未知";
}

function clock(value: string | null) {
  if (!value || !Number.isFinite(Date.parse(value))) return "--:--:--";
  return new Date(value).toLocaleTimeString("zh-CN", {
    hour12: false,
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });
}

function percent(value: number | null | undefined) {
  return value == null ? "未知" : String(Math.round(value * 10) / 10) + "%";
}

function PoolUsage({ snapshot, fresh }: { snapshot: LocalModelStatus; fresh: boolean }) {
  return (
    <div className="grid grid-cols-1 gap-x-5 gap-y-1.5 @lg:grid-cols-3">
      {pools.map(([key, label, color]) => {
        const pool = snapshot.pools[key];
        const stale = !fresh || pool?.stale;
        const detail = pool?.windows
          .map((entry) =>
            [
              entry.kind,
              "剩余 " + percent(entry.remaining),
              entry.resetAt && "重置 " + new Date(entry.resetAt).toLocaleString("zh-CN"),
            ]
              .filter(Boolean)
              .join(" · "),
          )
          .join("\n");
        return (
          <SharedTooltipTrigger
            key={key}
            render={
              <div className="grid min-w-0 grid-cols-[minmax(0,1fr)_auto] items-center gap-x-3 @lg:block" />
            }
            disabled={!detail}
            label={<span className="whitespace-pre-line">{detail}</span>}
          >
            <div className="flex items-center justify-between gap-1">
              <span className="truncate font-medium text-foreground/90">{label}</span>
              <span className="shrink-0 tabular-nums">{percent(pool?.remaining)}</span>
            </div>
            <div className="col-span-2 row-start-2 mt-1 h-1 overflow-hidden rounded-full bg-muted @lg:mb-1">
              {pool?.remaining != null && (
                <div
                  className={cn("h-full rounded-full", stale ? "bg-muted-foreground/50" : color)}
                  style={{ width: pool.remaining + "%" }}
                />
              )}
            </div>
            <div className="col-start-2 row-start-1 flex justify-between gap-1.5 text-2xs text-muted-foreground">
              <span>
                {pool?.remaining == null ? copy.noQuota : stale ? copy.last : copy.remaining}
              </span>
              <span className="tabular-nums">
                {pool?.stale ? copy.expired + " · " : ""}
                {clock(pool?.checkedAt ?? null)}
              </span>
            </div>
          </SharedTooltipTrigger>
        );
      })}
    </div>
  );
}

function useLocalSnapshot(read: ReadStatus) {
  const [value, setValue] = useState<{ snapshot: LocalModelStatus | null; now: number } | null>(
    null,
  );
  // oxlint-disable-next-line t3code/no-unreasoned-state-sync -- Poll the private desktop feed only while the window is visible.
  useEffect(() => {
    let disposed = false;
    let busy = false;
    let timer: number | undefined;
    async function refresh() {
      window.clearTimeout(timer);
      if (disposed || busy || document.hidden) return;
      busy = true;
      try {
        const snapshot = await read();
        if (!disposed) setValue({ snapshot, now: Date.now() });
      } catch {
        if (!disposed) setValue({ snapshot: null, now: Date.now() });
      } finally {
        busy = false;
        if (!disposed && !document.hidden) timer = window.setTimeout(refresh, 2000);
      }
    }
    void refresh();
    document.addEventListener("visibilitychange", refresh);
    return () => {
      disposed = true;
      window.clearTimeout(timer);
      document.removeEventListener("visibilitychange", refresh);
    };
  }, [read]);
  return value;
}

export function LocalModelPanel(props: {
  environmentId: string;
  threadId: string;
  rootThreadId: string;
  read: ReadStatus;
}) {
  const [expanded, setExpanded] = useState(false);
  const id = useId();
  const sample = useLocalSnapshot(props.read);
  const snapshot = sample?.snapshot?.environmentId === props.environmentId ? sample.snapshot : null;
  const summary =
    snapshot && sample
      ? localConversationStatus(snapshot, props.threadId, props.rootThreadId, sample.now)
      : null;
  const current = summary?.current;
  const fresh = summary?.fresh === true;
  const day = summary?.sameDay ? "今日" : "采集日";
  return (
    <section className="@container shrink-0 border-b border-border/60 bg-muted/15 text-xs text-muted-foreground">
      <button
        type="button"
        aria-expanded={expanded}
        aria-controls={id}
        onClick={() => setExpanded(!expanded)}
        className="flex h-8 w-full cursor-pointer items-center gap-2 px-4 text-left hover:bg-accent/40 focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-ring"
      >
        <ActivityIcon className={cn("size-3.5 shrink-0", fresh && "text-success")} aria-hidden />
        <span className="shrink-0 font-medium text-foreground">{copy.heading}</span>
        {snapshot && summary ? (
          <>
            <span className={cn("shrink-0 text-2xs", !fresh && "text-warning-foreground")}>
              {fresh ? copy.live : copy.expired}
            </span>
            <span className="min-w-0 truncate border-l border-border pl-2">
              {statusHeadline(current, snapshot.updatedAt, fresh)}
            </span>
            <span className="ms-auto hidden shrink-0 tabular-nums @md:inline">
              {copy.local(day, summary.total)}
            </span>
            <span className="hidden shrink-0 tabular-nums @lg:inline">
              {clock(snapshot.updatedAt)} {copy.updated}
            </span>
          </>
        ) : (
          <span>{sample ? copy.unavailable : copy.loading}</span>
        )}
        <ChevronDownIcon
          aria-hidden
          className={cn(
            "ms-auto size-3.5 shrink-0",
            summary && "@md:ms-0",
            expanded && "rotate-180",
          )}
        />
      </button>
      <div
        id={id}
        hidden={!expanded}
        className="max-h-[min(32dvh,16rem)] overflow-y-auto overscroll-contain px-4 pb-3"
      >
        {expanded && snapshot && summary ? (
          <>
            <div className="mb-2 flex flex-wrap items-center justify-between gap-x-3 border-t border-border/50 pt-2 text-2xs">
              <span>{copy.tasks(summary.tasks.length)}</span>
              <span className="tabular-nums @lg:hidden">
                {clock(snapshot.updatedAt)} {copy.updated}
              </span>
            </div>
            <div className="mb-3 space-y-1.5">
              {summary.tasks.length === 0 ? <p>{copy.missing}</p> : null}
              {summary.tasks.map((run) => (
                <div
                  key={run.threadId}
                  className="grid grid-cols-[3.5rem_minmax(0,1fr)_auto] items-center gap-x-2 gap-y-0.5 @xl:grid-cols-[3.5rem_minmax(0,1fr)_auto_auto_5rem] @xl:gap-x-3"
                >
                  <span className="flex items-center gap-1 whitespace-nowrap text-2xs">
                    {run.role === "child" ? (
                      <>
                        <CornerDownRightIcon className="size-3" aria-hidden />
                        {copy.child}
                      </>
                    ) : (
                      copy.main
                    )}
                  </span>
                  <span className="truncate font-medium text-foreground">
                    {run.actualModel && run.requestedModel && run.actualModel !== run.requestedModel
                      ? modelName(run.requestedModel) + " → " + modelName(run.actualModel)
                      : modelName(run.model)}
                  </span>
                  <span
                    className={cn(
                      "shrink-0",
                      fresh && run.status === "running" && "text-success-foreground",
                      run.status === "failed" && "text-destructive",
                    )}
                  >
                    {fresh ? state(run) : copy.atSample + state(run)}
                  </span>
                  <span className="col-start-2 text-2xs @xl:col-start-auto">
                    {effortDetail(run)}
                  </span>
                  <span className="text-end tabular-nums">
                    {copy.count(
                      day,
                      run.model && Object.hasOwn(snapshot.today, run.model)
                        ? snapshot.today[run.model]
                        : undefined,
                    )}
                  </span>
                </div>
              ))}
            </div>
            {summary.recentSwitches.length > 0 ? (
              <div className="mb-2 space-y-1 border-t border-border/60 pt-2 text-2xs">
                {summary.recentSwitches.map(({ change, startedAt }, index) => (
                  <div
                    key={[startedAt, change.role, index].join("-")}
                    className="flex flex-wrap items-center gap-x-2 gap-y-0.5"
                  >
                    <span>{clock(startedAt)}</span>
                    <span className="font-medium text-foreground">
                      {Object.hasOwn(roles, change.role) ? roles[change.role] : copy.fallback}
                      {" · "}
                      {modelName(change.original)}
                      {change.target ? " → " + modelName(change.target) : ""}
                    </span>
                    <span>
                      {Object.hasOwn(reasons, change.reason)
                        ? reasons[change.reason]
                        : reasons.unknown}
                    </span>
                    <span className={cn(change.status === "failed" && "text-destructive")}>
                      {state(change)}
                    </span>
                  </div>
                ))}
              </div>
            ) : null}
            <div className="border-t border-border/60 pt-2.5">
              <PoolUsage snapshot={snapshot} fresh={fresh} />
            </div>
            <div className="mt-2 flex flex-wrap gap-x-3 gap-y-1 text-2xs">
              <span>{copy.daily(day)}</span>
              {Object.entries(snapshot.today)
                .sort((a, b) => b[1] - a[1])
                .map(([model, count]) => (
                  <span className="max-w-full truncate tabular-nums" key={model}>
                    {modelName(model)} · {count}
                  </span>
                ))}
            </div>
          </>
        ) : (
          <span>{copy.unavailable}</span>
        )}
      </div>
    </section>
  );
}
