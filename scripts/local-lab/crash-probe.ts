// Synthetic local effect sink. Only installed inside crash_test.py's disposable home.
import { DatabaseSync } from "node:sqlite";
import { join } from "node:path";

const { workflow, step, stop } = T3;

function transact<A>(body: (db: DatabaseSync) => A) {
  const db = new DatabaseSync(join(process.env.T3CODE_HOME!, "probe.sqlite"));
  try {
    db.exec("PRAGMA synchronous=FULL; BEGIN IMMEDIATE");
    const result = body(db);
    db.exec("COMMIT");
    return result;
  } finally {
    db.close();
  }
}

workflow(
  "crash-probe",
  { version: 1, payload: Schema.Struct({ fail: Schema.Boolean }), resumeAfter: [], concurrency: 1 },
  Effect.fn(function* ({ fail }, run) {
    const key = yield* step(
      "checkpoint",
      { returns: Schema.String, retry: { times: 0 } },
      Effect.sync(() =>
        transact((db) => {
          db.prepare("INSERT INTO checkpoints VALUES (?)").run(run.id);
          return run.id;
        }),
      ),
    );
    const result = yield* step.try(
      "deliver",
      { returns: Schema.String, retry: { times: 1 } },
      Effect.gen(function* () {
        const attempt = yield* Effect.sync(() =>
          transact((db) => {
            const claimed = db
              .prepare(
                "INSERT INTO tries VALUES (?,1) ON CONFLICT(id) DO UPDATE SET n=n+1 WHERE n<2 RETURNING n",
              )
              .get(key);
            if (!claimed) return 0;
            if (!fail)
              db.prepare("INSERT INTO effects VALUES (?) ON CONFLICT(id) DO NOTHING").run(key);
            return claimed.n;
          }),
        );
        if (!attempt || fail) return yield* Effect.fail("delivery unavailable");
        // Hold the first return after the destination commits but before T3 journals completion.
        if (attempt === 1) return yield* Effect.never;
        return key;
      }),
    );
    if (result.outcome === "failed") return yield* stop("delivery budget exhausted");
    yield* step(
      "finish",
      { returns: Schema.Void, retry: { times: 0 } },
      Effect.sync(() => {
        transact((db) =>
          db.prepare("INSERT INTO finishes VALUES (?) ON CONFLICT(id) DO NOTHING").run(key),
        );
      }),
    );
  }),
);
