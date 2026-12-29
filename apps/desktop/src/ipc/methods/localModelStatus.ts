// oxlint-disable effecttsgo/node-builtin-import -- Bound reads to a regular file opened with O_NOFOLLOW.
import * as NodeFSP from "node:fs/promises";
import * as NodePath from "node:path";
import { LocalModelStatus } from "@t3tools/contracts/ipc";
import * as Schema from "effect/Schema";

const decode = Schema.decodeUnknownSync(Schema.fromJsonString(LocalModelStatus));
const limit = 256 * 1024;

export async function readLocalModelStatus(appData: string, hostId: string) {
  if (!hostId) return null;
  try {
    const file = NodePath.join(appData, "Jarvis", "ui", "status.json");
    if ((await NodeFSP.realpath(file)) !== file) return null;
    await using handle = await NodeFSP.open(
      file,
      NodeFSP.constants.O_RDONLY | NodeFSP.constants.O_NOFOLLOW | NodeFSP.constants.O_NONBLOCK,
    );
    const stat = await handle.stat();
    if (
      !stat.isFile() ||
      stat.nlink !== 1 ||
      stat.size > limit ||
      stat.size === 0 ||
      (stat.mode & 0o077) !== 0
    )
      return null;
    const bytes = Buffer.alloc(stat.size);
    const result = await handle.read(bytes, 0, stat.size, 0);
    if (result.bytesRead !== stat.size) return null;
    const status = decode(bytes.toString("utf8"));
    return status.environmentId === hostId ? status : null;
  } catch {
    return null;
  }
}
