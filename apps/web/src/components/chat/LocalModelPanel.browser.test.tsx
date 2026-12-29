import type { LocalModelStatus } from "@t3tools/contracts/ipc";
import { expect, it, vi } from "vite-plus/test";
import { userEvent } from "vite-plus/test/browser";
import "~/index.css";
import { act, fakeTimers, render } from "../../../test/render";
import { LocalModelPanel } from "./LocalModelPanel";

const updatedAt = "2026-12-29T16:45:00Z";
const pool = { remaining: 71.9, checkedAt: updatedAt, stale: false, windows: [] };
const run = {
  threadId: "current",
  rootThreadId: "current",
  model: "gpt-6.3-astra",
  role: "main",
  status: "completed",
  effort: "high",
  source: "actual",
  startedAt: updatedAt,
} as const;
const snapshot: LocalModelStatus = {
  version: 1,
  environmentId: "local",
  updatedAt,
  pools: { codex: { ...pool, remaining: null }, claude: pool, gemini: { ...pool, stale: true } },
  today: { "gpt-6.3-astra": 7, "gpt-6-luna": 2 },
  runs: [
    { ...run, threadId: "other", rootThreadId: "other", model: "unrelated", status: "running" },
    run,
    {
      ...run,
      threadId: "child",
      model: "gpt-6-luna",
      role: "child",
      source: "requested",
      effort: "medium",
      status: "waiting",
    },
  ],
};
it("keeps this conversation first and distinguishes stale data, requested effort and shared pools", async () => {
  await using screen = await render(
    <LocalModelPanel
      environmentId="local"
      threadId="current"
      rootThreadId="current"
      read={async () => snapshot}
    />,
    { router: false }, // No navigation in the local status strip.
  );
  const toggle = screen.getByRole("button");
  await expect.element(toggle.getByText("已过期")).toBeInTheDocument();
  expect(toggle.element().textContent).not.toContain("unrelated");
  await userEvent.click(toggle);
  await expect.element(toggle).toHaveAttribute("aria-expanded", "true");
  const text = screen.container.textContent!;
  expect(text).toContain("Claude / GPT 共享");
  expect(text).toContain("实际 High");
  expect(text).toContain("请求 Medium");
  expect(text).toContain("71.9%");
  expect(text).not.toContain("实时");
  expect(text).not.toContain("unrelated");
  await userEvent.click(toggle);
  await expect.element(toggle).toHaveAttribute("aria-expanded", "false");
});
it("does not display another environment's snapshot", async () => {
  await using screen = await render(
    <LocalModelPanel
      environmentId="other"
      threadId="current"
      rootThreadId="current"
      read={async () => snapshot}
    />,
    { router: false }, // No navigation.
  );
  await expect.element(screen.getByRole("button").getByText("暂无数据")).toBeInTheDocument();
  expect(screen.container.textContent).not.toContain("Astra");
});

it("refreshes the active task, expires an unchanged feed and stops after unmount", async () => {
  using _time = fakeTimers();
  vi.setSystemTime(Date.parse(updatedAt));
  let sample: LocalModelStatus | null = snapshot;
  const read = vi.fn(async () => sample);
  await using screen = await render(
    <LocalModelPanel environmentId="local" threadId="current" rootThreadId="current" read={read} />,
    { router: false }, // Isolated desktop update lifecycle.
  );
  const advance = (ms: number) =>
    act(async () => {
      await vi.advanceTimersByTimeAsync(ms);
    });
  await advance(0);
  const toggle = screen.getByRole("button");
  expect(toggle.element().textContent).toContain("实时");
  sample = { ...snapshot, runs: [{ ...run, status: "running", source: "unknown", effort: null }] };
  await advance(2000);
  expect(toggle.element().textContent).toContain("运行中 · 强度未知");
  await advance(12000);
  expect(toggle.element().textContent).toContain("已过期");
  expect(toggle.element().textContent).toContain("上次采集");
  expect(toggle.element().textContent).not.toContain("运行中");
  sample = null;
  await advance(2000);
  expect(toggle.element().textContent).toContain("暂无数据");
  await screen.unmount();
  const calls = read.mock.calls.length;
  await advance(4000);
  expect(read.mock.calls).toHaveLength(calls);
});

it("keeps a route recommendation distinct from a confirmed fallback, reports both efforts and filters unrelated switches", async () => {
  const fallback = {
    role: "architecture_review",
    original: "claude-opus-5-5",
    target: "gemini-4-neon",
    reason: "exhausted",
    status: "completed",
  };
  const data: LocalModelStatus = {
    ...snapshot,
    runs: [
      {
        ...run,
        requestedEffort: "medium",
        switches: [fallback, { ...fallback, role: "diff_review", status: "suggested" }],
      },
      { ...run, role: "child", threadId: "child%3Ax", model: "gemini-4-neon", source: "requested" },
      {
        ...run,
        rootThreadId: "other",
        threadId: "other",
        switches: [{ ...fallback, role: "algorithm_review" }],
      },
    ],
  };
  await using screen = await render(
    <LocalModelPanel
      environmentId="local"
      threadId="current"
      rootThreadId="current"
      read={async () => data}
    />,
    { router: false }, // Standalone private desktop feed.
  );
  const toggle = screen.getByRole("button");
  await expect.element(toggle.getByText("已过期")).toBeInTheDocument();
  await userEvent.click(toggle);
  const text = screen.container.textContent!;
  expect(text).toContain("请求 Medium · 实际 High");
  expect(text).toContain("请求 High · 实际未知");
  expect(text).toContain("架构审查 · Claude Opus 5.5 → Gemini 4 Neon");
  expect(text).toContain("额度耗尽已完成");
  expect(text).toContain("已建议，未确认委派");
  expect(text).not.toContain("算法审查");
});
