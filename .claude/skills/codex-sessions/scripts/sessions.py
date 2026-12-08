#!/usr/bin/env python3

from __future__ import annotations

import argparse
import io
import json
import os
import shutil
import subprocess
import sys
import time
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Set, TextIO

from session_activity import Activity, activity_fields, native_history, observe, rollout_stem

INDEX_PATH = Path.home() / ".codex/session_index.jsonl"
SESSIONS_ROOT = Path.home() / ".codex/sessions"
ARCHIVED_SESSIONS_ROOT = Path.home() / ".codex/archived_sessions"


def cwd_slug() -> str:
    return str(Path.cwd()).replace("/", "-")


def resolve_state_dir() -> Path:
    """Where `mine` writes artifacts: the harness-side per-project dir, same slug
    convention as Claude's ~/.claude/projects/<slug>/memory. Created lazily, never at
    import time — the old bug was a module-level Path('tools/codex-sessions/state')
    that mkdir'd into the cwd on every run, polluting whatever repo you were in."""
    state = Path.home() / ".claude" / "projects" / cwd_slug() / "codex-mining"
    state.mkdir(parents=True, exist_ok=True)
    return state


def ts_from_iso(value: Optional[str]) -> Optional[float]:
    if not value:
        return None
    try:
        if value.endswith("Z"):
            value = value[:-1] + "+00:00"
        return datetime.fromisoformat(value).timestamp()
    except Exception:
        return None


def utcnow() -> float:
    return time.time()


def safe_get(obj: Any, *keys: str, default: Any = None) -> Any:
    cur = obj
    for key in keys:
        if not isinstance(cur, dict) or key not in cur:
            return default
        cur = cur[key]
    return cur


@dataclass
class SessionRecord:
    sid: str
    title: str = ""
    path: Optional[Path] = None
    updated_at: Optional[float] = None
    mtime: Optional[float] = None
    status: str = "unknown"
    archived: bool = False
    line_count: int = 0
    meta: Dict[str, Any] = field(default_factory=dict)
    turn_context: Dict[str, Any] = field(default_factory=dict)
    cwd: Optional[str] = None
    last_user: Optional[str] = None
    last_user_ts: Optional[float] = None
    last_assistant_tail: Optional[str] = None
    last_final_tail: Optional[str] = None
    last_task_started: Optional[float] = None
    last_task_complete: Optional[Dict[str, Any]] = None
    context_remaining_percent: Optional[float] = None
    context_used: Optional[int] = None
    context_total: Optional[int] = None
    recent_tool_calls: List[str] = field(default_factory=list)
    recent_execs: List[str] = field(default_factory=list)
    revision_events: List[str] = field(default_factory=list)
    timeline_tail: List[Dict[str, Any]] = field(default_factory=list)
    commits: List[Dict[str, str]] = field(default_factory=list)
    mention_files: List[str] = field(default_factory=list)
    open_turns: int = 0
    latest_turn_id: Optional[str] = None
    last_tool_event: Optional[Dict[str, Any]] = None
    last_wait: Optional[Dict[str, Any]] = None
    native_history: Optional[Dict[str, Any]] = None

    def to_summary(self, json_mode: bool = False) -> Dict[str, Any]:
        return {
            "sid": self.sid,
            "title": self.title,
            "status": self.status,
            "archived": self.archived,
            "updated_at": self.updated_at,
            "mtime": self.mtime,
            "path": str(self.path) if self.path else None,
            "line_count": self.line_count,
            "open_turns": self.open_turns,
            "latest_turn_id": self.latest_turn_id,
            "last_tool_event": self.last_tool_event,
            "last_wait": self.last_wait,
            "native_history": self.native_history,
            "context_remaining_percent": self.context_remaining_percent,
            "context_used": self.context_used,
            "context_total": self.context_total,
            "cwd": self.cwd,
            "last_user": self.last_user,
            "last_user_ts": self.last_user_ts,
            "last_assistant_tail": self.last_assistant_tail,
            "last_final_tail": self.last_final_tail,
            "last_task_complete": self.last_task_complete,
            "recent_tool_calls": self.recent_tool_calls[-10:],
            "recent_execs": self.recent_execs[-10:],
            "revisions": self.revision_events[-10:],
            "commits": self.commits,
            "commits_count": len(self.commits),
            "path_exists": bool(self.path and self.path.exists()),
            "meta": self.meta if json_mode else {
                "originator": self.meta.get("originator"),
                "cli_version": self.meta.get("cli_version"),
                "source": self.meta.get("source"),
                "model_provider": self.meta.get("model_provider"),
            },
            "turn_context": self.turn_context if json_mode else {
                "approval_policy": self.turn_context.get("approval_policy"),
                "sandbox_policy": self.turn_context.get("sandbox_policy"),
                "permission_profile": self.turn_context.get("permission_profile"),
                "effort": self.turn_context.get("effort"),
            },
            "timeline_tail": self.timeline_tail[-15:],
        }


def load_index() -> List[Dict[str, Any]]:
    records = []
    if not INDEX_PATH.exists():
        return records
    with INDEX_PATH.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                payload = json.loads(line)
            except Exception:
                continue
            records.append(payload)
    return records


# Rollouts that could not be opened (zstd missing or decompression failed);
# main() reports the count on stderr so a skipped file is never silent.
UNREADABLE_ROLLOUTS: Set[Path] = set()


def list_rollouts(root: Path, name: str = "*") -> List[Path]:
    """Plain and zstd-compressed rollouts under root whose stem matches name."""
    if not root.exists():
        return []
    return sorted([*root.rglob(f"{name}.jsonl"), *root.rglob(f"{name}.jsonl.zst")])


@contextmanager
def open_rollout(path: Path) -> Iterator[TextIO]:
    """Open a rollout as text, decompressing `.zst` via the zstd CLI (python 3.9 has no zstd)."""
    if path.name.endswith(".zst"):
        zstd = shutil.which("zstd")
        result = (
            subprocess.run([zstd, "-dc", str(path)], capture_output=True)
            if zstd else None
        )
        if result is None or result.returncode != 0:
            UNREADABLE_ROLLOUTS.add(path)
            reason = "zstd not installed" if result is None else result.stderr.decode("utf-8", "replace").strip()
            raise OSError(f"cannot decompress {path}: {reason}")
        yield io.StringIO(result.stdout.decode("utf-8", "replace"))
        return
    with path.open("r", encoding="utf-8") as handle:
        yield handle


def build_transcript_paths() -> List[Path]:
    paths: List[Path] = []
    for root in (SESSIONS_ROOT, ARCHIVED_SESSIONS_ROOT):
        paths.extend(list_rollouts(root))
    return paths


def is_archived_transcript(path: Path) -> bool:
    try:
        path.resolve().relative_to(ARCHIVED_SESSIONS_ROOT.resolve())
        return True
    except (OSError, ValueError):
        return False


def parse_transcript_header(path: Path) -> SessionRecord:
    """Read enough metadata for shallow list output without walking a full rollout."""
    sid = extract_sid_from_path(path)
    record = SessionRecord(sid=sid, path=path)
    try:
        record.mtime = path.stat().st_mtime
        with open_rollout(path) as handle:
            for line in handle:
                try:
                    obj = json.loads(line)
                except Exception:
                    continue
                if obj.get("type") != "session_meta":
                    continue
                payload = obj.get("payload", {}) or {}
                record.sid = str(payload.get("id") or payload.get("session_id") or sid)
                record.title = str(payload.get("thread_name") or "")
                record.cwd = payload.get("cwd")
                record.meta = payload
                record.updated_at = ts_from_iso(
                    payload.get("timestamp") or obj.get("timestamp")
                )
                break
    except Exception:
        pass
    record.updated_at = record.updated_at or record.mtime
    record.archived = is_archived_transcript(path)
    record.status = "archived" if record.archived else "indexed"
    return record


def extract_sid_from_path(path: Path) -> str:
    stem = rollout_stem(path)
    if "-" not in stem:
        return stem
    parts = stem.split("-")
    if len(parts) >= 6:
        return "-".join(parts[-5:])
    return stem


def record_search_blob(record: SessionRecord) -> str:
    values: List[str] = [
        record.sid,
        record.title or "",
        record.cwd or "",
        str(record.path or ""),
        record.last_user or "",
        record.last_assistant_tail or "",
        record.last_final_tail or "",
        str(record.turn_context.get("cwd") or ""),
    ]
    values.extend(record.recent_execs[-10:])
    values.extend(record.revision_events[-20:])
    values.extend(record.mention_files[-20:])
    return " ".join(v for v in values if v).lower()


def find_transcript_for_session(sid: str, cached: Dict[str, Path], index_entry: Dict[str, Any]) -> Optional[Path]:
    if sid in cached:
        return cached[sid]

    # Direct or explicit path from session index
    for key in ("path", "transcript", "transcript_path", "session_path"):
        value = index_entry.get(key)
        if isinstance(value, str):
            p = Path(os.path.expanduser(value))
            if p.exists():
                cached[sid] = p
                return p

    for root in (SESSIONS_ROOT, ARCHIVED_SESSIONS_ROOT):
        matches = list_rollouts(root, f"*{sid}*")
        if matches:
            cached[sid] = max(matches, key=lambda p: p.stat().st_mtime)
            return cached[sid]

    # Fallback: scan by session_meta.id
    for path in build_transcript_paths():
        try:
            with open_rollout(path) as f:
                for line in f:
                    try:
                        obj = json.loads(line)
                    except Exception:
                        continue
                    if obj.get("type") == "session_meta":
                        sid_value = safe_get(obj, "payload", "id")
                        if sid_value == sid:
                            cached[sid] = path
                            return path
        except Exception:
            continue
    return None


def match_filter(text: str, terms: List[str]) -> bool:
    lower = text.lower()
    return all(t in lower for t in terms)


def entry_timestamp(entry: Dict[str, Any]) -> Optional[float]:
    return ts_from_iso(entry.get("updated_at") or entry.get("timestamp"))


def parse_since_date(value: Optional[str]) -> Optional[float]:
    if not value:
        return None
    for fmt in ("%Y-%m-%d", "%Y-%m-%dT%H:%M:%S"):
        try:
            dt = datetime.strptime(value, fmt).replace(tzinfo=timezone.utc)
            return dt.timestamp()
        except ValueError:
            continue
    return ts_from_iso(value)


def shallow_record(entry: Dict[str, Any]) -> SessionRecord:
    sid = str(entry.get("id") or "").strip()
    title = entry.get("thread_name") or entry.get("title") or ""
    updated = entry_timestamp(entry)
    rec = SessionRecord(sid=sid, title=title, updated_at=updated, mtime=updated)
    rec.meta = {
        "id": sid,
        "cwd": entry.get("cwd"),
        "source": entry.get("source"),
        "originator": entry.get("originator"),
        "cli_version": entry.get("cli_version"),
        "base_instructions": None,
    }
    if updated:
        age = utcnow() - updated
        if age < 120:
            rec.status = "active"
        elif age < 1800:
            rec.status = "warm"
        else:
            rec.status = "indexed"
    else:
        rec.status = "indexed"
    return rec


def parse_transcript(path: Path, sid: str) -> SessionRecord:
    record = SessionRecord(sid=sid)
    line_count = 0
    now = utcnow()
    timer_stack = []
    activity = Activity()
    try:
        stat = path.stat()
        record.mtime = stat.st_mtime
    except Exception:
        pass

    try:
        with open_rollout(path) as f:
            for raw in f:
                line_count += 1
                raw = raw.strip()
                if not raw:
                    continue
                try:
                    obj = json.loads(raw)
                except Exception:
                    continue

                etype = obj.get("type")
                payload = obj.get("payload", {})
                when = ts_from_iso(str(obj.get("timestamp") or payload.get("timestamp") or ""))
                activity = observe(activity, obj, when)

                if etype == "session_meta":
                    sid_value = safe_get(payload, "id")
                    if sid_value:
                        record.sid = str(sid_value)
                    if not record.title:
                        record.title = safe_get(payload, "thread_name") or safe_get(payload, "title", default="") or record.title
                    record.cwd = safe_get(payload, "cwd")
                    record.meta = {
                        "id": safe_get(payload, "id"),
                        "originator": safe_get(payload, "originator"),
                        "cli_version": safe_get(payload, "cli_version"),
                        "source": safe_get(payload, "source"),
                        "model_provider": safe_get(payload, "model_provider"),
                        "history_mode": safe_get(payload, "history_mode"),
                        "base_instructions": safe_get(payload, "base_instructions", "text"),
                    }

                elif etype == "turn_context":
                    record.turn_context = {
                        "cwd": safe_get(payload, "cwd"),
                        "current_date": safe_get(payload, "current_date"),
                        "timezone": safe_get(payload, "timezone"),
                        "approval_policy": safe_get(payload, "approval_policy"),
                        "sandbox_policy": safe_get(payload, "sandbox_policy"),
                        "permission_profile": safe_get(payload, "permission_profile"),
                        "model": safe_get(payload, "model"),
                        "effort": safe_get(payload, "effort"),
                    }

                elif etype == "event_msg":
                    msg_type = safe_get(payload, "type")
                    if msg_type == "token_count":
                        record.context_remaining_percent = safe_get(payload, "context_remaining_percent")
                        record.context_used = safe_get(payload, "used")
                        record.context_total = safe_get(payload, "total")
                    elif msg_type == "task_started":
                        when_val = when or now
                        timer_stack.append(when_val)
                        record.last_task_started = when_val
                    elif msg_type == "task_complete":
                        when_val = when or now
                        record.last_task_complete = {
                            "ts": when_val,
                            "model": safe_get(payload, "model"),
                            "last_agent_message": safe_get(payload, "last_agent_message"),
                            "duration_ms": safe_get(payload, "duration_ms"),
                        }
                        if timer_stack:
                            timer_stack.pop()
                    elif msg_type == "user_message":
                        text = safe_get(payload, "text") or safe_get(payload, "content")
                        if isinstance(text, str):
                            record.last_user = text[:400]
                            record.last_user_ts = when
                    elif msg_type == "assistant_message":
                        text = safe_get(payload, "text") or safe_get(payload, "content")
                        if isinstance(text, str):
                            record.last_assistant_tail = text[:600]
                            tag = safe_get(payload, "tags", default=[]) or []
                            if "final" in tag:
                                record.last_final_tail = text[:600]
                            elif "result" in tag and not record.last_final_tail:
                                record.last_final_tail = text[:600]
                        action = safe_get(payload, "subtype")
                        if action:
                            record.revision_events.append(f"assistant_subtype:{action}")
                    elif msg_type in {"agent_message", "final_answer"}:
                        text = safe_get(payload, "message") or safe_get(payload, "text") or safe_get(payload, "content")
                        if isinstance(text, str):
                            record.last_assistant_tail = text[:600]
                            record.last_final_tail = text[:600]
                    elif msg_type in {"task_revision", "revision", "session_revision"}:
                        action = safe_get(payload, "data") or safe_get(payload, "text")
                        if action:
                            s = str(action)
                            if len(s) > 250:
                                s = s[:247] + "..."
                            record.revision_events.append(s)

                elif etype == "response_item":
                    rtype = safe_get(payload, "type")
                    if rtype == "function_call":
                        name = safe_get(payload, "name", default="")
                        if name:
                            record.recent_tool_calls.append(name)
                        arguments = safe_get(payload, "arguments")
                        if isinstance(arguments, str) and arguments:
                            if len(arguments) > 180:
                                arguments = arguments[:177] + "..."
                            record.revision_events.append(f"tool_args::{name}::{arguments}")
                    elif rtype == "function_call_output":
                        call = safe_get(payload, "name")
                        if call:
                            record.recent_tool_calls.append(f"{call}:output")
                    elif rtype == "message":
                        role = safe_get(payload, "role", default="")
                        content = safe_get(payload, "content", default=[])
                        text_parts = []
                        if isinstance(content, list):
                            for part in content:
                                if not isinstance(part, dict):
                                    continue
                                if part.get("type") in {"output_text", "input_text"}:
                                    text_parts.append(str(part.get("text") or ""))
                        text = "\n".join([p for p in text_parts if p]).strip()
                        phase = safe_get(payload, "phase")
                        if text:
                            if role == "user":
                                record.last_user = text[:400]
                                record.last_user_ts = when
                            else:
                                record.last_assistant_tail = text[:600]
                                if phase in {"final", "final_answer"}:
                                    record.last_final_tail = text[:600]

                elif etype == "function_call":
                    name = safe_get(payload, "name")
                    if name:
                        record.recent_tool_calls.append(name)

                elif etype == "exec_command_end":
                    cmd = safe_get(payload, "cmd") or safe_get(payload, "command") or ""
                    cmd_short = str(cmd).strip().replace("\n", " ")
                    if len(cmd_short) > 220:
                        cmd_short = cmd_short[:217] + "..."
                    status = safe_get(payload, "status", default="ok")
                    code = safe_get(payload, "exit_code")
                    record.recent_execs.append(f"{status}:{code}:{cmd_short}")

                # timeline for latest decisions
                if etype in {"event_msg", "response_item", "session_meta", "turn_context"}:
                    timeline_payload = {
                        "ts": when or now,
                        "type": etype,
                        "kind": safe_get(payload, "type", default=""),
                        "text": safe_get(payload, "text", default="") or safe_get(payload, "name", default=""),
                    }
                    if (safe_get(payload, "type") == "item_completed" and
                            activity.last_tool and activity.last_tool.id == safe_get(payload, "item", "id")):
                        timeline_payload = {**timeline_payload, "text": (
                            f"{activity.last_tool.name} {activity.last_tool.status}: "
                            f"{activity.last_tool.command}"
                        ).strip()}
                    record.timeline_tail.append(timeline_payload)

                if etype == "session_meta" and safe_get(payload, "thread_name"):
                    record.title = safe_get(payload, "thread_name", default=record.title) or record.title
                    record.updated_at = ts_from_iso(safe_get(payload, "timestamp"))

    except Exception:
        pass

    record.line_count = line_count
    record = replace(record, updated_at=activity.updated_at or record.updated_at,
                     **activity_fields(activity))

    if record.updated_at is None:
        record.updated_at = record.last_user_ts or record.mtime

    if timer_stack:
        record.open_turns = len(timer_stack)
    if record.last_task_complete:
        started = record.last_task_started or 0
        if record.last_task_complete.get("ts", 0) >= started:
            record.open_turns = 0

    # infer status
    age = now - (record.mtime or 0)
    if activity.turn_status is not None:
        record.status = activity.turn_status
        record.open_turns = int(activity.turn_status == "active")
    elif record.open_turns > 0:
        record.status = "active"
    elif age < 120:
        record.status = "active"
    elif age < 1800:
        record.status = "warm"
    elif record.last_task_complete:
        record.status = "complete"
    else:
        record.status = "idle"

    record.archived = is_archived_transcript(path)
    if record.archived:
        record.status = "archived"

    return record


def collect_sessions(
    filter_text: Optional[str],
    limit: Optional[int],
    *,
    deep: bool = False,
    since: Optional[str] = None,
    days: Optional[int] = None,
) -> List[SessionRecord]:
    raw = load_index()
    terms = []
    if filter_text:
        terms = [x.strip().lower() for x in filter_text.split(" ") if x.strip()]

    min_ts = parse_since_date(since)
    if days is not None:
        min_ts = max(min_ts or 0, utcnow() - (days * 86400))

    raw_sorted = sorted(
        raw,
        key=lambda item: entry_timestamp(item)
        if entry_timestamp(item) is not None
        else 0.0,
        reverse=True,
    )

    path_cache: Dict[str, Path] = {}
    sessions: List[SessionRecord] = []
    for entry in raw_sorted:
        sid = str(entry.get("id") or "").strip()
        if not sid:
            continue

        updated = entry_timestamp(entry)
        if min_ts and (not updated or updated < min_ts):
            continue

        rec = shallow_record(entry)
        shallow_blob = " ".join(filter(None, [sid, rec.title or ""])).lower()
        shallow_match = not terms or match_filter(shallow_blob, terms)

        path: Optional[Path] = None
        if terms or deep:
            path = find_transcript_for_session(sid, path_cache, entry)

        if not deep and not (terms and path and not shallow_match):
            if not shallow_match:
                continue
            sessions.append(rec)
            continue

        if path:
            rec.path = path
            parsed = parse_transcript(path, sid)
            rec = parsed
            rec.sid = sid
            rec.title = rec.title or entry.get("thread_name", "")
            if rec.path is None:
                rec.path = path
        else:
            rec.title = entry.get("thread_name", "") or entry.get("title", "")
            rec.updated_at = ts_from_iso(entry.get("updated_at"))
            rec.mtime = rec.updated_at
        rec.path = rec.path or path
        rec.meta = rec.meta or {
            "id": sid,
            "cwd": entry.get("cwd"),
            "source": entry.get("source"),
            "originator": entry.get("originator"),
            "cli_version": entry.get("cli_version"),
            "base_instructions": None,
        }
        rec.line_count = rec.line_count or 0

        search_blob = record_search_blob(rec)
        if terms and not match_filter(search_blob, terms):
            continue

        sessions.append(rec)

    seen_paths = {s.path.resolve() for s in sessions if s.path}
    seen_sids = {s.sid for s in sessions if s.sid}
    if terms or deep:
        transcript_paths = build_transcript_paths()
        live_sids: set[str] = set()
    else:
        transcript_paths = list_rollouts(ARCHIVED_SESSIONS_ROOT)
        live_sids = {extract_sid_from_path(path) for path in list_rollouts(SESSIONS_ROOT)}
    for path in transcript_paths:
        try:
            mtime = path.stat().st_mtime
        except Exception:
            continue
        if min_ts and mtime < min_ts:
            continue
        try:
            resolved = path.resolve()
        except Exception:
            resolved = path
        if resolved in seen_paths:
            continue

        rec = (
            parse_transcript(path, extract_sid_from_path(path))
            if terms or deep
            else parse_transcript_header(path)
        )
        rec.path = path
        if isinstance(rec.meta.get("source"), dict):
            continue
        if rec.sid in seen_sids or rec.sid in live_sids:
            continue
        if terms and not match_filter(record_search_blob(rec), terms):
            continue

        sessions.append(rec)
        seen_paths.add(resolved)
        seen_sids.add(rec.sid)

    sessions.sort(
        key=lambda record: record.updated_at or record.mtime or 0.0,
        reverse=True,
    )
    return sessions[:limit] if limit else sessions


def collect_session_by_sid(sid: str) -> List[SessionRecord]:
    """Resolve one explicit session without walking every indexed task."""
    path = find_transcript_for_session(sid, {}, {})
    if not path:
        return []

    record = parse_transcript(path, extract_sid_from_path(path))
    record.path = path
    if not record.sid.startswith(sid):
        return []
    record.native_history = native_history(
        SESSIONS_ROOT.parent, record.sid, record.latest_turn_id, record.last_tool_event, record.status,
        rollout_path=path,
        history_mode=record.meta.get("history_mode"),
    )
    return [record]


def list_sessions(sessions: List[SessionRecord]) -> None:
    for s in sessions:
        updated = (
            datetime.fromtimestamp(s.updated_at, tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
            if s.updated_at
            else "n/a"
        )
        print(f"{s.status:8} | {s.sid[:8]} | {s.title[:40]:40} | {updated} | {s.path}")


def survey_json(sessions: List[SessionRecord]) -> None:
    print(json.dumps([s.to_summary(json_mode=True) for s in sessions], indent=2))


def survey_text(sid: Optional[str], sessions: List[SessionRecord]) -> None:
    if sid:
        sessions = [s for s in sessions if s.sid.startswith(sid)]
        if not sessions:
            print(json.dumps({"error": f"session {sid} not found"}, indent=2))
            return
    for s in sessions[:1] if sid else sessions:
        print(f"SID: {s.sid}")
        print(f"TITLE: {s.title}")
        print(f"STATUS: {s.status}")
        print(f"PATH: {s.path}")
        print(f"UPDATED: {s.updated_at}")
        if s.last_user:
            print(f"LAST USER: {s.last_user}")
        if s.last_assistant_tail:
            print(f"LAST ASSISTANT: {s.last_assistant_tail[:200]}")
        if s.last_final_tail:
            print(f"LAST FINAL: {s.last_final_tail[:200]}")
        if s.last_task_complete:
            print(f"LAST COMPLETE: {s.last_task_complete}")
        if s.timeline_tail:
            print("TIMELINE TAIL:")
            for item in s.timeline_tail[-8:]:
                ts = item.get("ts")
                label = item.get("kind") or item.get("type")
                print(f"- {ts}: {label}: {(item.get('text') or '')[:120]}")


def collect_git_commits_for(repo: str, sid: str) -> List[Dict[str, str]]:
    if not repo or not Path(repo).is_dir():
        return []
    try:
        out = subprocess.check_output(
            [
                "git", "-C", str(repo), "log", "--all",
                "--format=%H%x01%s%x01%ad",
                "--date=iso-strict",
                "--max-count=15",
                f"--grep=Session-Id: {sid}",
            ],
            text=True,
            stderr=subprocess.DEVNULL,
        )
    except Exception:
        return []
    entries: List[Dict[str, str]] = []
    for line in out.splitlines():
        parts = line.split("\x01")
        if len(parts) < 3:
            continue
        sha, subject, date = parts[0], parts[1], parts[2]
        entries.append({"sha": sha, "subject": subject, "date": date})
    return entries


def collect_git_commits(sid: str) -> List[Dict[str, str]]:
    return collect_git_commits_for(str(Path.cwd()), sid)


def get_prs_and_issues(sid: str, no_gh: bool) -> Dict[str, Any]:
    if no_gh:
        return {"prs": "disabled", "issues": "disabled"}
    try:
        prs = subprocess.check_output(
            ["gh", "pr", "list", "--search", sid, "--json", "number,title,state,updatedAt,url"],
            text=True,
            stderr=subprocess.DEVNULL,
        )
        issues = subprocess.check_output(
            ["gh", "issue", "list", "--search", sid, "--json", "number,title,state,updatedAt,url"],
            text=True,
            stderr=subprocess.DEVNULL,
        )
        return {
            "prs": json.loads(prs or "[]"),
            "issues": json.loads(issues or "[]"),
            "source": "github-cli",
        }
    except Exception as err:
        return {"prs": f"unavailable: {err}", "issues": f"unavailable: {err}", "source": "github-cli"}


def write_state_miners(sessions: List[SessionRecord], filter_text: Optional[str], no_gh: bool) -> Dict[str, Any]:
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    state_dir = resolve_state_dir()
    latest_sid = sessions[0].sid if sessions else ""
    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "filter": filter_text,
        "sessions": [s.to_summary(json_mode=True) for s in sessions],
        "top_session": sessions[0].sid if sessions else None,
        "top_session_title": sessions[0].title if sessions else None,
    }
    payload["next_actions"] = []
    payload["open_questions"] = []

    for s in sessions[:5]:
        if s.last_task_complete:
            payload["next_actions"].append(
                f"{s.sid}: review final outcome if action remains open"
            )
        if s.open_turns > 0:
            payload["open_questions"].append(
                f"{s.sid}: unresolved in-flight task started without completion"
            )

    cache_file = state_dir / f"state-miner-{ts}.json"
    survey_file = state_dir / f"survey-{ts}.json"
    state_file = state_dir / "last-state.json"
    cache_file.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    survey_file.write_text(json.dumps(payload["sessions"], indent=2), encoding="utf-8")

    # fill in git metadata for top session
    if latest_sid:
        payload["latest_commits"] = collect_git_commits(latest_sid)
        payload["latest_gh"] = get_prs_and_issues(latest_sid, no_gh=no_gh)

    state_file.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    prompt = [
        "# Codex Session State Miner",
        "",
        "Run this summary through an orchestration pass.",
        "",
        "## Active Lanes",
        "",
    ]
    active = [s for s in sessions if s.status == "active"]
    if active:
        for s in active:
            line = f"- {s.sid} | {s.title} | {s.status} | {s.last_user[:120] if s.last_user else 'no user tail'}"
            prompt.append(line)
    else:
        prompt.append("- No active lanes detected.")
    prompt += [
        "",
        "## Cross-Lane State",
        "",
        f"- sessions_scanned: {len(sessions)}",
        f"- filter: {filter_text or 'none'}",
        "- look for sequencing conflicts across sessions before changing shared files.",
        "",
        "## Latest Revisions",
        "",
    ]
    for s in sessions[:8]:
        summary = (
            f"- {s.sid} | {s.title} | {s.status} | "
            f"final='{(s.last_final_tail or '').strip()[:140]}'"
        )
        prompt.append(summary)

    prompt += [
        "",
        "## Next Moves",
        "",
        "1. Confirm one active session owner before claiming any shared-file changes.",
        "2. Surface unresolved session constraints and verify that latest revisions are reflected in branch state.",
        "3. Re-run mine before starting handoff so the state cache is current.",
        "",
        "## Cache JSON",
        "",
        "```json",
    ]
    prompt.append(json.dumps(payload, indent=2))
    prompt.append("```")
    prompt_file = state_dir / f"state-miner-{ts}.md"
    prompt_file.write_text("\n".join(prompt) + "\n", encoding="utf-8")

    return {
        "cache_file": str(cache_file),
        "survey_file": str(survey_file),
        "state_file": str(state_file),
        "prompt_file": str(prompt_file),
    }


def _codex_msg_text(payload: Dict[str, Any]) -> str:
    """Conversational text from an event_msg user/agent message OR a
    response_item message (whose content is a list of {type, text} parts)."""
    t = payload.get("text") or payload.get("message")
    if isinstance(t, str) and t.strip():
        return t
    content = payload.get("content")
    if isinstance(content, list):
        parts = [
            str(p.get("text") or "")
            for p in content
            if isinstance(p, dict) and p.get("type") in {"input_text", "output_text", "text"}
        ]
        return "\n".join(x for x in parts if x).strip()
    return ""


def _is_injected_user_frame(text: str) -> bool:
    """True for harness-injected 'user' frames that aren't real asks — Codex loads
    AGENTS.md, environment context, attachment manifests, and skill invocations as
    user-role messages. The claude extractor skips the equivalent `<...>` frames."""
    head = text.lstrip()
    if head.startswith("<"):  # <skill>, <environment_context>, <user_instructions>, tool results
        return True
    for marker in (
        "# AGENTS.md instructions",
        "# Files mentioned by the user",
        "# Environment",
        "<environment_context",
        "<user_instructions",
    ):
        if head.startswith(marker):
            return True
    return False


def _codex_tool_after(name: str, arguments: Any) -> str:
    """One-line codex-runtime tool summary matching the cross-runtime schema's
    codex examples (`exec: <cmd>`, `apply_patch: ...`, `mcp: <tool>`)."""
    args: Dict[str, Any] = {}
    if isinstance(arguments, str) and arguments:
        try:
            args = json.loads(arguments)
        except Exception:
            args = {}
    elif isinstance(arguments, dict):
        args = arguments
    if name in {"exec_command", "shell", "local_shell"}:
        cmd = args.get("cmd") or args.get("command") or ""
        if isinstance(cmd, list):
            cmd = " ".join(str(c) for c in cmd)
        cmd = " ".join(str(cmd).split())
        return f"exec: {cmd[:160]}"
    if name in {"apply_patch", "patch"}:
        return "apply_patch: (patch)"
    if name.startswith("mcp"):
        return f"mcp: {name}"
    return f"{name}: {json.dumps(args)[:120]}" if args else name


def find_rollout_for_sid(sid: str) -> Optional[Path]:
    cache: Dict[str, Path] = {}
    for entry in load_index():
        eid = str(entry.get("id") or "")
        if eid == sid or eid.startswith(sid):
            p = find_transcript_for_session(eid, cache, entry)
            if p:
                return p
    return find_transcript_for_session(sid, cache, {})


def extract_decisions(sid: str, output_path: Path) -> Path:
    """Deep-walk one Codex rollout and emit the cross-runtime structured-decisions
    JSON — the SAME schema claude-sessions.extract-decisions produces, so
    spec-review's design-decisions-extractor and improve-harness consume Codex and
    Claude sessions identically (runtime tag distinguishes them)."""
    path = find_rollout_for_sid(sid)
    if path is None or not path.exists():
        raise SystemExit(f"no Codex rollout found for sid {sid!r}")

    session_meta: Dict[str, Any] = {
        "cwd": None, "started_at": None,
        "model": None, "approval_policy": None, "sandbox_policy": None,
    }
    session_id_full = sid
    user_turns: List[Dict[str, Any]] = []
    assistant_summary: List[Dict[str, Any]] = []
    files_touched: set = set()
    tool_dist: Dict[str, int] = {}
    current: Optional[Dict[str, Any]] = None

    def flush(turn: Optional[Dict[str, Any]]) -> None:
        if turn is not None:
            user_turns.append(turn)

    with open_rollout(path) as fh:
        for raw in fh:
            raw = raw.strip()
            if not raw:
                continue
            try:
                obj = json.loads(raw)
            except Exception:
                continue
            etype = obj.get("type")
            payload = obj.get("payload", {}) or {}
            ts = obj.get("timestamp") or payload.get("timestamp")

            if etype == "session_meta":
                session_meta["cwd"] = session_meta["cwd"] or safe_get(payload, "cwd")
                session_meta["started_at"] = session_meta["started_at"] or safe_get(payload, "timestamp") or ts
                sid_val = safe_get(payload, "id") or safe_get(payload, "session_id")
                if sid_val:
                    session_id_full = str(sid_val)
                continue
            if etype == "turn_context":
                session_meta["cwd"] = safe_get(payload, "cwd") or session_meta["cwd"]
                session_meta["model"] = safe_get(payload, "model") or session_meta["model"]
                session_meta["approval_policy"] = safe_get(payload, "approval_policy") or session_meta["approval_policy"]
                if safe_get(payload, "sandbox_policy") is not None:
                    session_meta["sandbox_policy"] = safe_get(payload, "sandbox_policy")
                continue

            ptype = payload.get("type")

            # response_item.message frames are model-IO echoes of turns already
            # captured via event_msg — skip them so a turn isn't double-counted (which
            # splits its tool attribution across a real copy and an empty one).
            if etype == "response_item" and ptype == "message":
                continue

            if etype == "event_msg" and ptype == "user_message":
                text = _codex_msg_text(payload)
                if not text or _is_injected_user_frame(text):
                    continue
                flush(current)
                current = {"ts": ts, "content": text[:4000], "tools_after": [], "files_edited_after": []}
                continue

            if etype == "event_msg" and ptype in {"agent_message", "final_answer"}:
                text = _codex_msg_text(payload)
                if text and len(text.strip()) >= 40 and current is not None:
                    assistant_summary.append({"ts": ts, "text": text[:1200]})
                continue

            if etype == "response_item" and ptype == "function_call":
                name = safe_get(payload, "name") or "function_call"
                tool_dist[name] = tool_dist.get(name, 0) + 1
                if current is not None:
                    current["tools_after"].append(_codex_tool_after(name, safe_get(payload, "arguments")))
                continue
            if etype == "response_item" and ptype in {"custom_tool_call", "tool_search_call"}:
                name = safe_get(payload, "name") or ptype
                tool_dist[name] = tool_dist.get(name, 0) + 1
                if current is not None:
                    current["tools_after"].append(f"{ptype}: {name}")
                continue
            if etype == "event_msg" and ptype == "patch_apply_end":
                changes = safe_get(payload, "changes")
                files = list(changes.keys()) if isinstance(changes, dict) else []
                tool_dist["apply_patch"] = tool_dist.get("apply_patch", 0) + 1
                for f in files:
                    files_touched.add(str(f))
                    if current is not None:
                        current["files_edited_after"].append(str(f))
                if current is not None and files:
                    current["tools_after"].append(f"apply_patch: {', '.join(str(f) for f in files)[:160]}")
                continue
            if etype == "event_msg" and ptype == "mcp_tool_call_end":
                tool_dist["mcp"] = tool_dist.get("mcp", 0) + 1
                continue

    flush(current)

    cwd = session_meta.get("cwd") or ""
    commits = collect_git_commits_for(cwd, session_id_full) if cwd else []

    payload_out = {
        "session_id": session_id_full,
        "runtime": "codex",
        "session_meta": session_meta,
        "user_turns": user_turns,
        "assistant_summary": assistant_summary[-30:],
        "commits_during_session": [
            {"line": f"{c['sha'][:9]} {c['subject']} ({c['date']})"} for c in commits
        ],
        "files_touched": sorted(files_touched),
        "tool_call_distribution": dict(sorted(tool_dist.items(), key=lambda kv: -kv[1])),
    }
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(payload_out, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {len(user_turns)} user turns / {len(commits)} commits → {output_path}")
    return output_path


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Mine local Codex sessions")
    subparsers = parser.add_subparsers(dest="command", required=True)

    def add_common(p: argparse.ArgumentParser) -> None:
        p.add_argument("--filter", help="Filter text across sid/thread title; add --deep to include cwd/path", default=None)
        p.add_argument("--limit", type=int, default=None, help="Maximum sessions to return; use 0 for no cap")
        p.add_argument("--since", help="Only include sessions updated since YYYY-MM-DD or ISO timestamp", default=None)
        p.add_argument("--days", type=int, help="Only include sessions updated in the last N days", default=None)
        p.add_argument("--deep", action="store_true", help="Parse matching transcripts for cwd/path/final output details")

    list_parser = subparsers.add_parser("list", help="List codex sessions")
    add_common(list_parser)

    survey_parser = subparsers.add_parser("survey", help="Survey sessions in JSON")
    add_common(survey_parser)
    survey_parser.add_argument("--sid", help="Survey single session id prefix", default=None)
    survey_parser.add_argument("--json", action="store_true", help="Output JSON")

    mine_parser = subparsers.add_parser("mine", help="Mine sessions and write manager artifacts")
    add_common(mine_parser)
    mine_parser.add_argument("--no-gh", action="store_true")

    ed_parser = subparsers.add_parser(
        "extract-decisions",
        help="Deep-walk one Codex rollout into the cross-runtime design-decisions JSON (spec-review / improve-harness feed)",
    )
    ed_parser.add_argument("--sid", required=True, help="Codex session id (full or prefix)")
    ed_parser.add_argument("--output", help="Output JSON path (default /tmp/codex-decisions-<sid>.json)")

    return parser.parse_args()


def main() -> None:
    try:
        run(parse_args())
    finally:
        if UNREADABLE_ROLLOUTS:
            print(
                f"warning: {len(UNREADABLE_ROLLOUTS)} rollout file(s) unreadable "
                "(zstd missing or decompression failed); their sessions are missing from this output",
                file=sys.stderr,
            )
            UNREADABLE_ROLLOUTS.clear()


def run(args: argparse.Namespace) -> None:

    if args.command == "extract-decisions":
        out = Path(args.output) if args.output else Path(f"/tmp/codex-decisions-{args.sid[:8]}.json")
        extract_decisions(args.sid, out)
        return

    days = args.days
    if args.command == "mine" and args.since is None and days is None:
        days = 2
    limit = args.limit
    if args.command == "survey" and args.filter and limit is None:
        limit = 25
    if limit == 0:
        limit = None
    requested_sid = args.sid if args.command == "survey" else None
    effective_filter = args.filter or requested_sid
    if requested_sid:
        sessions = collect_session_by_sid(requested_sid)
        if args.filter:
            terms = [term.lower() for term in args.filter.split() if term]
            sessions = [
                session
                for session in sessions
                if match_filter(record_search_blob(session), terms)
            ]
    else:
        sessions = collect_sessions(
            effective_filter,
            limit,
            deep=args.deep or args.command == "mine",
            since=args.since,
            days=days,
        )

    if args.command == "list":
        list_sessions(sessions)
        return

    if args.command == "survey":
        if args.json:
            if args.sid:
                sessions = [s for s in sessions if s.sid.startswith(args.sid)]
            survey_json(sessions)
        else:
            survey_text(args.sid, sessions)
        return

    if args.command == "mine":
        for s in sessions:
            if not s.path:
                continue
            s.commits = collect_git_commits(s.sid)
        outputs = write_state_miners(sessions, args.filter, args.no_gh)
        print("wrote:")
        for _, path in outputs.items():
            print(f"- {path}")


if __name__ == "__main__":
    main()
