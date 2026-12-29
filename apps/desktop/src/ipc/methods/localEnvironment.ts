import * as Effect from "effect/Effect";
import * as FileSystem from "effect/FileSystem";
import * as Schema from "effect/Schema";

import { LocalModelStatus } from "@t3tools/contracts/ipc";
import { requestLocalModelSnapshot } from "./localModelMonitor.ts";
import { readLocalModelStatus } from "./localModelStatus.ts";
import { getDesktopUrl } from "../../electron/ElectronProtocol.ts";
import * as DesktopCustomFrontend from "../../app/DesktopCustomFrontend.ts";
import * as DesktopEnvironment from "../../app/DesktopEnvironment.ts";
import * as DesktopLifecycle from "../../app/DesktopLifecycle.ts";
import * as DesktopAppSettings from "../../settings/DesktopAppSettings.ts";
import * as IpcChannels from "../channels.ts";
import { makeIpcMethod, makeSyncIpcMethod } from "../DesktopIpc.ts";

export const getLocalEnvironmentEnabled = makeSyncIpcMethod({
  channel: IpcChannels.GET_LOCAL_ENVIRONMENT_ENABLED_CHANNEL,
  result: Schema.Boolean,
  handler: Effect.fn("desktop.ipc.localEnvironment.getEnabled")(function* () {
    const appSettings = yield* DesktopAppSettings.DesktopAppSettings;
    return (yield* appSettings.get).localEnvironmentEnabled;
  }),
});

export const setLocalEnvironmentEnabled = makeIpcMethod({
  channel: IpcChannels.SET_LOCAL_ENVIRONMENT_ENABLED_CHANNEL,
  payload: Schema.Boolean,
  result: Schema.Void,
  handler: Effect.fn("desktop.ipc.localEnvironment.setEnabled")(function* (enabled) {
    const appSettings = yield* DesktopAppSettings.DesktopAppSettings;
    const lifecycle = yield* DesktopLifecycle.DesktopLifecycle;
    const change = yield* appSettings.setLocalEnvironmentEnabled(enabled);
    if (change.changed) {
      yield* lifecycle.relaunch(`localEnvironmentEnabled=${enabled}`);
    }
  }),
});

const readHostId = Effect.gen(function* () {
  const environment = yield* DesktopEnvironment.DesktopEnvironment;
  const fileSystem = yield* FileSystem.FileSystem;
  const contents = yield* fileSystem
    .readFileString(environment.path.join(environment.stateDir, "environment-id"))
    .pipe(Effect.orElseSucceed(() => ""));
  return contents.trim() || null;
});

// A background service sharing this app's T3 home records its environment ID in the same state dir.
export const getHostEnvironmentId = makeIpcMethod({
  channel: IpcChannels.GET_HOST_ENVIRONMENT_ID_CHANNEL,
  payload: Schema.Void,
  result: Schema.NullOr(Schema.String),
  handler: Effect.fn("desktop.ipc.localEnvironment.getHostEnvironmentId")(function* () {
    return yield* readHostId;
  }),
});

export const getLocalModelStatus = makeIpcMethod({
  channel: IpcChannels.GET_LOCAL_MODEL_STATUS_CHANNEL,
  payload: Schema.Void,
  result: Schema.NullOr(LocalModelStatus),
  handler: Effect.fn("desktop.ipc.localEnvironment.getLocalModelStatus")(function* (_, event) {
    const environment = yield* DesktopEnvironment.DesktopEnvironment;
    const frame = event?.senderFrame;
    if (
      !environment.isPackaged ||
      environment.platform !== "darwin" ||
      !frame ||
      typeof frame !== "object" ||
      !("url" in frame) ||
      typeof frame.url !== "string" ||
      !frame.url.startsWith(getDesktopUrl(false))
    )
      return null;
    if ((yield* DesktopCustomFrontend.DesktopCustomFrontend).current() !== undefined) return null;
    if (!(yield* (yield* DesktopAppSettings.DesktopAppSettings).get).localEnvironmentEnabled)
      return null;
    const hostId = yield* readHostId;
    if (!hostId) return null;
    return yield* Effect.promise(async () => {
      requestLocalModelSnapshot(environment.homeDirectory);
      return readLocalModelStatus(environment.appDataDirectory, hostId);
    });
  }),
});
