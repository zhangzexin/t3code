"""Local Workbench status. No listener, user prompts, API keys, or chat exports."""
import collections
import concurrent.futures
import contextlib
import datetime as dt
import fcntl
import json
import math
import os
from pathlib import Path
import re
import select
import sqlite3
import stat
import subprocess
import sys
import tempfile
import time

HOME = Path.home()
APP = HOME / "Library/Application Support/Local Workbench"
STATE = APP / "Runtime/userdata"
UI = APP / "Jarvis/ui"
CODEX = HOME / ".codex"
MODELS = {
    "astra": "gpt-6.3-astra", "luna": "gpt-6-luna", "sol": "gpt-6.2-sol",
    "opus": "claude-opus-5-5", "sonnet": "claude-sonnet-5-5",
    "neon": "gemini-4-neon", "helium": "gemini-helium",
}
PRIMARY = {
    "implement": "luna", "test": "luna", "routine": "luna", "complex": "astra",
    "architecture_review": "opus", "concurrency_review": "opus", "algorithm_review": "opus",
    "diff_review": "sonnet", "ui_review": "sonnet", "media": "neon", "long_context": "neon",
}
WHY = {"pool_excluded", "model_excluded", "exhausted", "unknown_or_reserve",
       "media_reserve", "command_reserve"}
LEVELS = {"minimal", "none", "low", "medium", "high", "xhigh", "max", "ultra", "persistent"}
POOLS = ("codex", "claude", "gemini")
UUID = re.compile(r"[0-9a-fA-F-]{36}")
IDENTIFIER = re.compile(r"[-a-zA-Z0-9_:.%]{1,192}")
MODEL = re.compile(r"[a-zA-Z0-9][-a-zA-Z0-9_./:]{0,127}")
END = ("completed", "failed", "interrupted", "cancelled", "canceled", "skipped", "superseded")
PREFIX = "orchestration_v2_projection_"


def now():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def timestamp(value):
    if not isinstance(value, str) or len(value) > 48:
        return None
    try:
        parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo:
            return parsed.astimezone(dt.timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    except (ValueError, OverflowError):
        pass
    return None


def clean(value, pattern=IDENTIFIER):
    return value if isinstance(value, str) and pattern.fullmatch(value) else None


def age(value):
    iso = timestamp(value)
    return time.time() - dt.datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp() if iso else math.inf


def percent(value):
    if type(value) not in (int, float) or not math.isfinite(value) or not 0 <= value <= 100:
        raise ValueError("invalid percentage")
    return round(value, 2)


def quota(windows, checked, max_age):
    if not windows or len(windows) > 32 or len({w["kind"] for w in windows}) != len(windows):
        return None
    expired = any(w["resetAt"] and age(w["resetAt"]) >= 0 for w in windows)
    stale = expired or not -30 <= age(checked) <= max_age
    return dict(remaining=None if stale else min(w["remaining"] for w in windows),
                checkedAt=timestamp(checked), stale=stale, windows=windows)


def parse_codex(data):
    accounts = [a for a in data["accounts"] if a["driver"] == "codex"]
    if len(accounts) != 1:
        return {"codex": None}
    limits = accounts[0]["limits"]
    windows = []
    for w in limits["windows"]:
        if w["id"] in ("primary", "secondary") and not w.get("modelIds"):
            kind = "5h" if w.get("windowDurationMins") == 300 else clean(w.get("kind")) or w["id"]
            windows.append(dict(kind=kind, remaining=percent(w.get("remainingPercent")),
                                resetAt=timestamp(w.get("resetsAt"))))
    return {"codex": quota(windows, limits["checkedAt"], 1800)}


def parse_agy(data):
    windows = {"claude": [], "gemini": []}
    for group in data["command"]["data"]["groups"]:
        for b in group["buckets"]:
            name, _, kind = b["id"].partition("-")
            pool = {"3p": "claude", "gemini": "gemini"}.get(name)
            if pool and clean(kind):
                fraction = b["remaining_fraction"]
                if type(fraction) not in (float, int):
                    raise ValueError("invalid fraction")
                windows[pool].append(dict(kind=kind, remaining=percent(100 * fraction),
                                          resetAt=timestamp(b.get("reset_time"))))
    return {k: quota(v, now(), 180) for k, v in windows.items()}


def read_quota(command, parse):
    reply = subprocess.run(command, cwd=HOME, timeout=16, check=True, stdin=subprocess.DEVNULL,
                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    if len(reply.stdout) > 1048576:
        raise ValueError("quota response too large")
    return parse(json.loads(reply.stdout))


class Limits:
    """Read the same non-inference CLI endpoints as Jarvis, independently of the UI tick."""
    def __init__(self):
        self.values = dict.fromkeys(POOLS)
        self.jobs = {}
        self.next = 0
        self.worker = concurrent.futures.ThreadPoolExecutor(max_workers=2)

    def tick(self):
        if time.monotonic() >= self.next and not self.jobs:
            self.next = time.monotonic() + 90
            self.jobs = {
                self.worker.submit(read_quota, [APP / "Runtime/bin/t3", "usage", "limits", "--log-level", "none"], parse_codex): ("codex",),
                self.worker.submit(read_quota, [HOME / ".local/bin/agy", "usage", "--json"], parse_agy): ("claude", "gemini"),
            }
        for job in list(self.jobs):
            if job.done():
                names = self.jobs.pop(job)
                try:
                    self.values.update(job.result())
                except Exception:
                    self.values.update(dict.fromkeys(names))
        return {name: quota(p["windows"], p["checkedAt"], 1800 if name == "codex" else 180) if p else None
                for name, p in self.values.items()}


@contextlib.contextmanager
def readonly(path):
    if path.resolve(strict=True) != path or not path.is_file():
        raise ValueError("unexpected database")
    with contextlib.closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=.15)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA trusted_schema=OFF")
        yield db


class Receipts:
    """Index only native turn_context records for T3-bound Codex threads. Never use last-thread defaults."""
    def __init__(self, codex=CODEX):
        self.root = codex
        self.cache = collections.OrderedDict()
        self.budget = 0

    def get(self, db, thread, turn):
        if not db or not clean(thread, UUID) or not clean(turn, UUID):
            return None, None
        row = db.execute("SELECT rollout_path FROM threads WHERE id=?", (thread,)).fetchone()
        if not row:
            return None, None
        path = Path(row[0])
        allowed = self.root / "sessions" in path.parents or path.parent == self.root / "archived_sessions"
        if (not allowed or not path.name.endswith(thread + ".jsonl")
                or path.resolve(strict=True) != path or not path.is_file()):
            return None, None
        with path.open("rb") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid():
                return None, None
            key = (path, info.st_dev, info.st_ino)
            offset, records = self.cache.pop(key, (0, {}))
            if offset > info.st_size:
                offset, records = 0, {}
            stream.seek(offset)
            while self.budget > 0 and stream.tell() < info.st_size:
                line = stream.readline(4 * 1024 * 1024)
                if not line:
                    break
                self.budget -= len(line)
                if not line.endswith(b"\n"):
                    if len(line) >= 4 * 1024 * 1024:
                        offset = stream.tell()
                        continue
                    break
                offset = stream.tell()
                if b'"turn_context"' not in line[:128]:
                    continue
                try:
                    obj = json.loads(line)
                    ctx = obj["payload"]
                    if obj["type"] != "turn_context" or not clean(ctx.get("turn_id"), UUID):
                        continue
                    effort = ctx.get("effort")
                    records[ctx["turn_id"]] = (clean(ctx.get("model"), MODEL),
                                                effort if effort in LEVELS else None)
                except (KeyError, TypeError, ValueError, AttributeError):
                    continue
            self.cache[key] = (offset, records)
            while len(self.cache) > 55:
                self.cache.popitem(last=False)
            return records.get(turn, (None, None))

def fallbacks(db, parent_ids, rows):
    """Separate a route suggestion from a matching delegation and its actual T3 run status."""
    if not parent_ids:
        return {}
    marks = ",".join("?" for _ in parent_ids)
    tools = db.execute(f"""
        SELECT run_id, json_extract(payload_json,'$.toolName') AS tool,
            CASE WHEN json_extract(payload_json,'$.toolName')='jarvis.jarvis_route'
                 THEN json_extract(payload_json,'$.output[0].text') END AS plan,
            json_extract(payload_json,'$.output.childRunId') AS child,
            json_extract(payload_json,'$.output.childThreadId') AS thread,
            json_extract(payload_json,'$.input.target.model') AS target
        FROM {PREFIX}turn_items WHERE run_id IN ({marks}) AND type='dynamic_tool'
          AND json_extract(payload_json,'$.toolName') IN
              ('jarvis.jarvis_route', 't3-code-direct.delegate_task', 't3-code.delegate_task')
        ORDER BY rowid DESC LIMIT 256""", list(parent_ids)).fetchall()
    outcomes = {}
    live = {(r["id"], r["thread_id"]): r for r in rows}
    proposals = {}
    for item in reversed(tools):
        if item["tool"] == "jarvis.jarvis_route":
            try:
                raw = item["plan"]
                if not isinstance(raw, str) or len(raw) > 32768:
                    continue
                for role, choice in json.loads(raw)["routing"].items():
                    first = PRIMARY.get(role)
                    if not first:
                        continue
                    k = (item["run_id"], role)
                    reason = choice["skipped"].get(first)
                    target = (choice.get("target") or {}).get("model")
                    proposals.pop(k, None)
                    if reason in WHY and target != MODELS[first] and (not target or target in MODELS.values()):
                        hit = dict(role=role, original=MODELS[first], target=target, reason=reason,
                                   status="suggested" if target else "unavailable")
                        outcomes.setdefault(item["run_id"], []).append(hit)
                        if target:
                            proposals[k] = hit
            except (ValueError, KeyError, AttributeError, TypeError):
                continue
        else:
            child = live.get((item["child"], item["thread"]))
            if not child or child["model"] != item["target"] or child["parent"] != live_parent(rows, item["run_id"]):
                continue
            matched = [k for k, hit in proposals.items()
                       if k[0] == item["run_id"] and hit["target"] == child["model"]]
            if len(matched) == 1:
                proposals.pop(matched[0])["status"] = clean(child["status"]) or "unknown"
    return {key: values[-6:] for key, values in outcomes.items()}


def live_parent(rows, run):
    return next((r["thread_id"] for r in rows if r["id"] == run), None)


def project(db, native, receipts, environment, pools):
    receipts.budget = 12 * 1024 * 1024
    midnight = dt.datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    start = midnight.astimezone(dt.timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    stop = (midnight + dt.timedelta(days=1)).astimezone(dt.timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    counts = db.execute(f"""
        SELECT json_extract(r.payload_json,'$.modelSelection.model') AS model, count(*) AS n
        FROM {PREFIX}runs r JOIN {PREFIX}threads t USING(thread_id)
        WHERE t.deleted_at IS NULL AND json_extract(r.payload_json,'$.startedAt') >= ?
            AND json_extract(r.payload_json,'$.startedAt') < ? GROUP BY 1""", (start, stop))
    today = {r["model"]: r["n"] for r in counts if clean(r["model"], MODEL)}
    rows = db.execute(f"""
        SELECT r.run_id AS id, r.thread_id, r.status, r.provider_instance_id AS provider,
            json_extract(t.payload_json,'$.lineage.parentThreadId') AS parent,
            json_extract(t.payload_json,'$.lineage.rootThreadId') AS root,
            json_extract(r.payload_json,'$.modelSelection.model') AS model,
            json_extract(r.payload_json,'$.startedAt') AS started, r.completed_at AS ended,
            (SELECT json_extract(o.value,'$.value') FROM json_each(r.payload_json,'$.modelSelection.options') o
                WHERE json_extract(o.value,'$.id') IN ('reasoningEffort','thought_level','effort') LIMIT 1) AS requested,
            json_extract(p.payload_json,'$.nativeThreadRef.nativeId') AS native,
            json_extract(v.payload_json,'$.nativeTurnRef.nativeId') AS turn,
            json_extract(v.payload_json,'$.tokenUsage.inputTokens') AS input,
            json_extract(v.payload_json,'$.tokenUsage.outputTokens') AS output
        FROM {PREFIX}runs r JOIN {PREFIX}threads t USING(thread_id)
        LEFT JOIN {PREFIX}provider_turns v ON v.provider_turn_id=(
            SELECT pt.provider_turn_id FROM {PREFIX}provider_turns pt
            JOIN {PREFIX}run_attempts a ON a.attempt_id=pt.run_attempt_id
            WHERE a.run_id=r.run_id AND pt.thread_id=r.thread_id
            ORDER BY a.attempt_ordinal DESC, pt.ordinal DESC LIMIT 1)
        LEFT JOIN {PREFIX}provider_threads p ON p.provider_thread_id=v.provider_thread_id
            AND p.thread_id=r.thread_id AND p.driver='codex'
        WHERE t.deleted_at IS NULL
        ORDER BY r.status IN ({','.join('?' for _ in END)}), r.status='queued', r.requested_at DESC LIMIT 50""", END).fetchall()
    changes = fallbacks(db, [r["id"] for r in rows if not r["parent"]], rows)
    runs = []
    for r in rows:
        if not clean(r["thread_id"]):
            continue
        requested = r["requested"] if isinstance(r["requested"],str) and r["requested"] in LEVELS else None
        actual_model, actual = None, None
        if r["provider"] == "codex":
            try:
                actual_model, actual = receipts.get(native, r["native"], r["turn"])
            except (OSError, ValueError, sqlite3.Error):
                pass
        requested_model = clean(r["model"], MODEL)
        pool = {"codex": "codex", "agy-shared-local": "claude"}.get(r["provider"])
        if r["provider"] == "agy-shared-local":
            if (requested_model or "").startswith("gemini-"):
                pool = "gemini"
            elif not (requested_model or "").startswith(("claude-", "gpt-")):
                pool = None
        src = "actual" if actual else ("requested" if requested else "unknown")
        runs.append(dict(threadId=r["thread_id"], rootThreadId=clean(r["root"]) or clean(r["parent"]) or r["thread_id"],
                         role="child" if r["parent"] else "main", model=actual_model or requested_model,
                         requestedModel=requested_model, actualModel=actual_model, provider=clean(r["provider"]), pool=pool,
                         status=clean(r["status"]) or "unknown", effort=actual or requested, source=src,
                         requestedEffort=requested, startedAt=timestamp(r["started"]), endedAt=timestamp(r["ended"]),
                         inputTokens=r["input"] if type(r["input"]) is int else None,
                         outputTokens=r["output"] if type(r["output"]) is int else None,
                         switches=changes.get(r["id"], [])))
    return dict(version=1, environmentId=environment, updatedAt=now(), pools=pools, runs=runs, today=today)


def snapshot(receipts, pools):
    env = clean((STATE / "environment-id").read_text().strip())
    if not env:
        raise ValueError("environment id unavailable")
    with readonly(STATE / "statev2.sqlite") as db, contextlib.ExitStack() as stack:
        try:
            account = stack.enter_context(readonly(receipts.root / "state_5.sqlite"))
        except (OSError, sqlite3.Error, ValueError):
            account = None
        db.execute("BEGIN")
        return project(db, account, receipts, env, pools)


def check_dir(folder):
    mode = folder.stat()
    if folder.resolve(strict=True) != folder or mode.st_uid != os.getuid() or mode.st_mode & 0o077:
        raise PermissionError("private local directory required")


def publish(data, folder=UI):
    check_dir(folder)
    raw = json.dumps(data, separators=(",", ":"), allow_nan=False).encode()
    if len(raw) > 256 * 1024:
        raise ValueError("snapshot exceeds IPC limit")
    with tempfile.NamedTemporaryFile(dir=folder, delete=False) as f:
        try:
            f.write(raw)
            f.flush()
            os.replace(f.name, folder / "status.json")
        finally:
            Path(f.name).unlink(missing_ok=True)


def watch(fd):
    # A packaged local window maintains this pipe. Never keep a daemon after the last reader.
    os.umask(0o077)
    check_dir(UI)
    descriptor = os.open(UI / ".monitor.lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    try:
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            return
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        receipts, limits = Receipts(), Limits()
        last = -100
        while select.select([fd], [], [], 12)[0] and os.read(fd, 4096):
            if time.monotonic() - last < 1.5:
                continue
            last = time.monotonic()
            try:
                publish(snapshot(receipts, limits.tick()))
            except (sqlite3.Error, ValueError, OSError):
                continue
    except BlockingIOError:
        pass
    finally:
        os.close(descriptor)


if __name__ == "__main__":
    if sys.argv[1:] == ["--watch"]:
        watch(3)
    else:
        raise SystemExit("Requires the private Workbench monitor pipe")
