// oxlint-disable effecttsgo/node-builtin-import -- Local macOS process boundary. The collector is part of the signed desktop bundle.
import * as NodeChildProcess from "node:child_process";
import type * as NodeStream from "node:stream";
import collector from "./localModelCollector.py?raw";

let heartbeat: NodeStream.Writable | undefined;

// The window can ask only for a read. fd 3 carries a wakeup byte, never a path or a renderer payload.
export function requestLocalModelSnapshot(home: string) {
  if (heartbeat?.writable) {
    if (!heartbeat.writableNeedDrain) heartbeat.write(".");
    return;
  }
  const child = NodeChildProcess.spawn("/usr/bin/python3", ["-IB", "-", "--watch"], {
    cwd: home,
    env: {
      HOME: home,
      PATH: "/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin",
      LANG: "en_US.UTF-8",
    },
    stdio: ["pipe", "ignore", "ignore", "pipe"],
  });
  const pipe = child.stdio[3];
  const release = () => {
    if (heartbeat === pipe) heartbeat = undefined;
  };
  child.once("error", release);
  child.once("exit", release);
  child.stdin?.on("error", release);
  if (!pipe || !("write" in pipe)) {
    child.stdin?.end();
    return;
  }
  pipe.on("error", release);
  child.stdin?.end(collector);
  heartbeat = pipe;
  pipe.write(".");
}
