// oxlint-disable effecttsgo/node-builtin-import -- Exercise real file permissions and symlink handling.
import * as NodeFSP from "node:fs/promises";
import * as NodeOS from "node:os";
import * as NodePath from "node:path";
import { expect, it } from "vite-plus/test";
import { readLocalModelStatus } from "./localModelStatus.ts";

it("only discloses bounded model data for this computer, never arbitrary JSON or links", async () => {
  await using root = await NodeFSP.mkdtempDisposable(
    NodePath.join(NodeOS.tmpdir(), "workbench-status-"),
  );
  const dir = NodePath.join(root.path, "Jarvis", "ui");
  await NodeFSP.mkdir(dir, { recursive: true });
  const file = NodePath.join(dir, "status.json");
  const read = () => readLocalModelStatus(root.path, "local");
  expect(await read()).toBeNull();
  const pool = { remaining: null, stale: true, checkedAt: null, windows: [] };
  const snapshot = {
    version: 1,
    environmentId: "local",
    updatedAt: "2026-12-29T16:45:00Z",
    pools: { codex: pool, claude: pool, gemini: pool },
    today: { "gpt-6-luna": 3 },
    runs: [],
  };
  await NodeFSP.writeFile(file, JSON.stringify({ ...snapshot, extra: "private" }), { mode: 0o600 });
  expect(await read()).toEqual(snapshot);
  expect(await readLocalModelStatus(root.path, "other")).toBeNull();
  await NodeFSP.chmod(file, 0o644);
  expect(await read()).toBeNull();
  await NodeFSP.chmod(file, 0o600);
  const copy = NodePath.join(dir, "other.json");
  await NodeFSP.rename(file, copy);
  await NodeFSP.symlink(copy, file);
  expect(await read()).toBeNull();
  await NodeFSP.unlink(file);
  await NodeFSP.writeFile(file, JSON.stringify({ ...snapshot, version: 2 }), { mode: 0o600 });
  expect(await read()).toBeNull();
  await NodeFSP.writeFile(file, JSON.stringify(snapshot) + " ".repeat(512 * 1024));
  expect(await read()).toBeNull();
  await NodeFSP.writeFile(file, "{");
  expect(await read()).toBeNull();
});
