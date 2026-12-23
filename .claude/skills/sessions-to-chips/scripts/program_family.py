#!/usr/bin/env python3
"""One row per PROGRAM across ALL accounts: every manager instance it ever had. Read-only.

Why: programs hop between accounts and carry one manager id per hop (measured 2026-11-01: Release
had 3, Cynap 4), and a child's spawnedFrom parent often sits on the other account.

Identity, strongest first:
  1. A program manifest (~/.claude/orchestrator/programs/<slug>.json) whose `manager_session` or
     `orchestrator_session` names the row's session id, its CLI id, or any transcript of its chain
     (manifests often name an OLD transcript: Apps names edae2f58, which no store row carries).
  2. The title key: "[Manager] User Journey: map ..." and "[Manager] CRM (fork)" key as
     "user journey" and "crm".
A title group that matches a manifest takes the manifest's slug; `absorbed_by` is carried.

Usage: program_family.py [--since ISO] [--grep TITLE-SUBSTR] [--json]
"""
import argparse
import glob
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import transcript_chain as tc  # noqa: E402

STORE = os.environ.get("S2C_STORE") or os.path.expanduser("~/Library/Application Support/Claude/claude-code-sessions")
HOME = os.environ.get("S2C_CLAUDE_HOME") or os.path.expanduser("~/.claude")
# A session id as a holder field spells it: `local_<hex>`, or a bare cli uuid / hex prefix (with a digit, so a word
# such as `facade` is not an id).
_ID = r"((?:local_|(?=[a-f-]*[0-9]))[0-9a-f]{6,}(?:-[0-9a-f]+)*)(?![0-9a-z_-])"
HOLDER_RXS = (re.compile(rf"\s*(?:cli\s+)?{_ID}(?:\s*\(cli\s+{_ID}\))?"),
              re.compile(rf"\s*[\w.-]+\s*\(local session; CLAUDE_SESSION_ID\s+{_ID}\)"))


def holder_ids(value):
    """THE reader of a manifest's `manager_session` / `orchestrator_session` text (one owner): the HOLDER's own
    ids as written, a `local_` id keeping its prefix. Only the leading id, the `(cli <id>)` right after it, and the
    `<worktree> (local session; CLAUDE_SESSION_ID <id>)` form name the holder. Any other id in the text is
    provenance prose ("started by local_...") and never matches."""
    for rx in HOLDER_RXS:
        m = rx.match(str(value or ""))
        if m:
            return tuple(i for i in m.groups() if i)
    return ()


def is_manager(row):
    return (row.get("title") or "").startswith("[Manager]")


def program_key(title):
    t = re.sub(r"^\[Manager\]\s*[-:]?\s*", "", title or "")
    t = re.sub(r"\((fork|copy)\)", "", t, flags=re.I).split(":")[0]
    return re.sub(r"[^a-z0-9]+", " ", t.lower()).strip()[:40]


def load_store(store=None):
    """-> (rows {sessionId: row+_acct/_org/_file}, unreadable [(file, reason)], accounts summary).

    Parses every file whole (measured 2026-12-23: 2,135 files, 875 MB, 14 s). Only a caller that needs a field
    the index lacks, on every row, may pay for it; identity, lineage and liveness come from session_index."""
    store = store or STORE
    rows, bad, accounts = {}, [], {}
    for acct in sorted(os.listdir(store)) if os.path.isdir(store) else []:
        adir = os.path.join(store, acct)
        if not os.path.isdir(adir):
            continue
        a = accounts.setdefault(acct, {"orgs": {}, "sessions": 0, "managers": 0, "unreadable": 0})
        for org in sorted(os.listdir(adir)):
            files = glob.glob(os.path.join(adir, org, "local_*.json"))
            a["orgs"][org] = len(files)
            for f in files:
                try:
                    with open(f) as fh:
                        d = json.load(fh)
                    _index_row(d, acct, org, f)  # the one test of what a session record is
                except (OSError, ValueError, AttributeError, TypeError) as e:
                    bad.append((f, f"{type(e).__name__}: {e}"[:120]))
                    a["unreadable"] += 1
                    continue
                d["_acct"], d["_org"], d["_file"] = acct, org, f
                d.setdefault("sessionId", os.path.basename(f)[:-5])
                rows[d["sessionId"]] = d
                a["sessions"] += 1
                a["managers"] += is_manager(d)
    return rows, bad, accounts


# ---------- session index: the guard path never parses the whole store ----------
# Per local_*.json: (mtime_ns, size) and the fields liveness, lineage and identity read. A refresh
# stats every file and re-parses only the changed ones (measured 2026-11-03: a full parse of the
# 1,707-row / 615 MB store takes 4.7-6.3 s; a stat pass takes tens of ms).
INDEX = os.environ.get("S2C_SESSION_INDEX") or os.path.join(HOME, "state/work-state/session-index.json")
INDEX_VERSION = 1
TURN_ENDED = frozenset({"completed", "blocked", "review_ready"})


def _index_row(d, acct, org, f):
    """Raises AttributeError or TypeError on a document that is not a session record."""
    for key, kind in (("sessionId", str), ("title", str), ("spawnedFrom", dict)):
        if not isinstance(d.get(key), (kind, type(None))):
            raise TypeError(f"{key} is not a {kind.__name__}")
    summary = d.get("postTurnSummary") if isinstance(d.get("postTurnSummary"), dict) else {}
    return {"sessionId": d.get("sessionId") or os.path.basename(f)[:-5], "cliSessionId": d.get("cliSessionId"),
            "title": d.get("title") or "", "spawnedFrom": d.get("spawnedFrom"), "isArchived": bool(d.get("isArchived")),
            "lastActivityAt": d.get("lastActivityAt"), "lastAssistantUuid": d.get("lastAssistantUuid"),
            "postTurnSummaryFor": d.get("postTurnSummaryFor"), "status_category": summary.get("status_category"),
            "lastTurnReport": d.get("lastTurnReport") if isinstance(d.get("lastTurnReport"), str) else None,
            "writtenBranches": d.get("writtenBranches") or [], "prs": [
                {k: p.get(k) for k in ("prNumber", "repo", "branch", "state")} for p in d.get("prs") or []
                if isinstance(p, dict)],
            "cwd": d.get("cwd"), "worktreePath": d.get("worktreePath"),
            "_acct": acct, "_org": org, "_file": f}


def _read_index(index_path):
    """-> {store file: {"key", "row"}}; {} when the index is missing, unreadable, or another version or shape."""
    try:
        with open(index_path) as fh:
            old = json.load(fh)
        if old.get("version") != INDEX_VERSION:
            return {}
        return {f: v for f, v in (old.get("files") or {}).items() if v.get("key") and "sessionId" in v["row"]}
    except (OSError, ValueError, AttributeError, TypeError, KeyError):
        return {}


def index_files(store=None, index_path=None, write=True):
    """-> {store file: row}. Incremental over the store; rewrites the index atomically when anything
    changed (write=None: only when there was no usable index; False: never). Never raises on one unreadable
    or wrong-shaped file (that row keeps its previous parse, or is skipped)."""
    store, index_path = store or STORE, index_path or INDEX
    prev, files, changed = _read_index(index_path), {}, False
    write = not prev if write is None else write
    for acct in sorted(os.listdir(store)) if os.path.isdir(store) else []:
        adir = os.path.join(store, acct)
        if not os.path.isdir(adir):
            continue
        for org in sorted(os.listdir(adir)):
            odir = os.path.join(adir, org)
            try:
                names = os.listdir(odir)
            except OSError:
                continue
            for n in names:
                if not (n.startswith("local_") and n.endswith(".json")):
                    continue
                f = os.path.join(odir, n)
                try:
                    st = os.stat(f)
                except OSError:
                    continue
                key = [st.st_mtime_ns, st.st_size]
                p = prev.get(f)
                if p and p.get("key") == key:
                    files[f] = p
                    continue
                try:
                    with open(f) as fh:
                        row = _index_row(json.load(fh), acct, org, f)
                except (OSError, ValueError, AttributeError, TypeError):
                    if p:
                        files[f] = p
                    continue
                files[f] = {"key": key, "row": row}
                changed = True
    if set(files) != set(prev):
        changed = True
    if changed and write:
        try:
            os.makedirs(os.path.dirname(index_path), exist_ok=True)
            tmp = f"{index_path}.{os.getpid()}.tmp"
            with open(tmp, "w") as fh:
                fh.write(json.dumps({"version": INDEX_VERSION, "files": files}))  # dump would use the slower Python encoder
            os.replace(tmp, index_path)
        except OSError:
            pass
    return {f: v["row"] for f, v in files.items()}


def session_index(store=None, index_path=None, write=True):
    """-> {sessionId: row} of index_files. A session copied to a second account keeps one row."""
    return {row["sessionId"]: row for row in index_files(store, index_path, write).values()}


def fresh_category(row):
    """The post-turn status_category, only when it describes the CURRENT last turn."""
    summary = row.get("postTurnSummary") if isinstance(row.get("postTurnSummary"), dict) else {}
    cat = row.get("status_category") or summary.get("status_category")  # index row | raw store row
    if cat and row.get("postTurnSummaryFor") and row.get("postTurnSummaryFor") == row.get("lastAssistantUuid"):
        return cat
    return None


def session_live(row, now, lease_s):
    """THE session-liveness predicate (one owner): not archived, and either a fresh non-terminal
    status_category, or no fresh category and lastActivityAt within lease_s."""
    if not row or row.get("isArchived"):
        return False
    cat = fresh_category(row)
    if cat:
        return cat not in TURN_ENDED
    return now - tc.parse_ts(row.get("lastActivityAt")) <= lease_s


def parse_last(row):
    return tc.parse_ts((row or {}).get("lastActivityAt"))


def awaiting_manager(row):
    """A turn that ended (completed / blocked / review_ready) and waits on its manager."""
    return bool(row) and not row.get("isArchived") and fresh_category(row) in TURN_ENDED


def session_present(row, now, window_s):
    """Live over the window, or its turn ended inside the window and it awaits its manager. Built on
    session_live (the one predicate): a manager that just ended a turn is present, not live."""
    return session_live(row, now, window_s) or (awaiting_manager(row) and now - parse_last(row) <= window_s)


def resolve_program(row, manifests, chain_stems=()):
    """The ONE program-identity resolver: the newest manifest whose manager_session (or legacy
    orchestrator_session) names this manager instance exactly: its local id, CLI id, or any
    transcript stem of its continuation chain. No title matching. -> manifest or None."""
    return manifest_for(instance_ids(row, chain_stems), manifests) if row else None


def load_manifests(programs_dir=None):
    """Rows of every program manifest. A JSON file that is not one is skipped."""
    out = []
    for f in glob.glob(os.path.join(programs_dir or os.path.join(HOME, "orchestrator/programs"), "*.json")):
        if "." in os.path.basename(f)[:-5]:
            continue  # variant snapshots (<slug>.interrupted-wip.json and the like)
        try:
            with open(f) as fh:
                d = json.load(fh)
        except (OSError, ValueError):
            continue
        if not isinstance(d, dict) or not d.get("program"):
            continue
        ids = {i.removeprefix("local_") for k in ("manager_session", "orchestrator_session")
               for i in holder_ids(d.get(k))}
        out.append({"slug": d["program"], "ids": ids, "absorbed_by": d.get("absorbed_by"),
                    "fold": d.get("fold"), "map": d.get("map"), "updated_at": d.get("updated_at"),
                    "manifest": f, "mtime": os.path.getmtime(f)})
    return out


# ---------- the fold resolver: the one owner of "who owns a folded program" ----------
# `absorbed_by` on the absorbed manifest is the only record of a fold; an owner's absorbed set, its open
# missions and its folded bindings are derived here by inverting it. `absorbs` is a write-only mirror for
# code from before the fold record, and nothing here reads it.

def _graph(manifests):
    """{slug: manifest} from load_manifests rows (`slug`) or full manifests (`program`)."""
    if isinstance(manifests, dict):
        return manifests
    return {m.get("slug") or m.get("program"): m for m in manifests or [] if m.get("slug") or m.get("program")}


def fold_chain(slug, manifests):
    """-> ([slug, its absorber, ..., terminal owner], note | None). The note is `fold_cycle:<slugs>` or
    `fold_target_missing:<slug>`; with a note there is no owner."""
    g, chain = _graph(manifests), [slug]
    while True:
        m = g.get(chain[-1])
        if m is None:
            return chain, f"fold_target_missing:{chain[-1]}"
        nxt = m.get("absorbed_by")
        if not nxt:
            return chain, None
        if nxt in chain:
            return chain, "fold_cycle:" + ",".join(chain[chain.index(nxt):])
        chain.append(nxt)


def terminal_owner(slug, manifests):
    """Follow `absorbed_by` to a manifest with none. An unfolded program owns itself; a cycle or a missing
    target has no owner (None)."""
    chain, note = fold_chain(slug, manifests)
    return None if note else chain[-1]


def fold_family(slug, manifests):
    """Every other manifest whose terminal owner is `slug`, sorted."""
    g = _graph(manifests)
    return sorted(s for s, m in g.items() if s != slug and m.get("absorbed_by") and terminal_owner(s, g) == slug)


def fold_note(m):
    """None for a valid fold record; else `fold_record_missing:<slug>` (an `absorbed_by` with no `fold`, the
    pre-spec hand edit) or `fold_malformed:<slug>`. Read path: never raises."""
    slug = m.get("slug") or m.get("program")
    if not m.get("absorbed_by"):
        return None
    if "fold" not in m or m.get("fold") is None:
        return f"fold_record_missing:{slug}"
    import work_state_store as st  # the one FOLD_KEYS owner; imported here so this module stays light
    try:
        st.validate_fold(m["fold"])
    except st.SchemaError:
        return f"fold_malformed:{slug}"
    return None


def mission_open(m):
    """A folded program's mission is open unless its valid fold record holds `closed`."""
    return fold_note(m) is not None or m["fold"].get("closed") is None


def open_missions(slug, manifests):
    """Members of fold_family(slug) whose mission is open (closed null, missing or malformed)."""
    g = _graph(manifests)
    return [s for s in fold_family(slug, g) if mission_open(g[s])]


# ---------- the state-file resolver: the one owner of "which <x>.state.md is this program's" ----------
# `<slug>.state.md` is only the default name. A renamed program leaves a `Moved: see <new>.state.md` stub
# under its old name, and a not-yet-renamed file declares the program in its header instead
# (`# Program <name> (alias: a, b; manifest <slug>.json)`). A program with no file gets None, never a
# made-up path: a reader handed a path assumes it exists.

MOVED_RX = re.compile(r"^Moved: see (\S+\.state\.md)\s*$")
PROGRAM_RX = re.compile(r"^# Program (\S+)(.*)$")


def _state_header(path, lines=8):
    try:
        with open(path, errors="replace") as fh:
            return [ln.rstrip("\n") for _, ln in zip(range(lines), fh)]
    except OSError:
        return []


def _declared_names(path):
    """The program names a state file's header declares: its `# Program <name>`, every `alias:` entry and
    the `manifest <slug>.json` it names."""
    for ln in _state_header(path):
        m = PROGRAM_RX.match(ln)
        if not m:
            continue
        names = {m.group(1)}
        for a in re.findall(r"alias(?:es)?:\s*([^;)]+)", m.group(2)):
            names |= {s.strip() for s in a.split(",") if s.strip()}
        names |= set(re.findall(r"manifest (\S+)\.json", m.group(2)))
        return names
    return set()


def state_file(slug, programs_dir):
    """-> (path | None, note | None). `<slug>.state.md` when it exists, following `Moved:` stubs; else the
    one state file whose header declares `slug`. Note: `state_moved:<old>-><new>`, `state_declared:<file>`,
    `state_missing:<slug>`, `state_ambiguous:<files>` or `state_moved_broken:<chain>` (the last three
    carry no path: fail closed rather than guess)."""
    path, chain = os.path.join(programs_dir, f"{slug}.state.md"), []
    while os.path.isfile(path):
        chain.append(os.path.basename(path))
        head = next((ln for ln in _state_header(path, 3) if ln.strip()), "")
        m = MOVED_RX.match(head)
        if not m:
            return path, (f"state_moved:{chain[0]}->{chain[-1]}" if len(chain) > 1 else None)
        path = os.path.join(programs_dir, os.path.basename(m.group(1)))
        if os.path.basename(path) in chain:
            return None, "state_moved_broken:" + "->".join(chain + [os.path.basename(path)])
    if chain:
        return None, "state_moved_broken:" + "->".join(chain + [os.path.basename(path)])
    hits = sorted(f for f in glob.glob(os.path.join(programs_dir, "*.state.md")) if slug in _declared_names(f))
    if len(hits) == 1:
        return hits[0], f"state_declared:{os.path.basename(hits[0])}"
    if hits:
        return None, "state_ambiguous:" + ",".join(os.path.basename(h) for h in hits)
    return None, f"state_missing:{slug}"


def display_title(title):
    """A manager's session title as people read it: "[Manager] Acme cutover (Access v2)" -> "Acme cutover (Access v2)"."""
    t = re.sub(r"^\[Manager\]\s*[-:]?\s*", "", title or "")
    return re.sub(r"\s*\((?:fork|copy)\)\s*$", "", t, flags=re.I).strip()


def program_titles(programs_dir=None, rows=None):
    """-> {slug: display title} from each program's newest manager session, resolved by exact id (resolve_program),
    never by title. A program whose manager session is not in the index has no entry."""
    rows = session_index(write=False) if rows is None else rows
    manifests = load_manifests(programs_dir)
    best = {}
    for row in rows.values():
        if not is_manager(row) or not display_title(row.get("title")):
            continue
        m = resolve_program(row, manifests)
        if not m:
            continue
        last = parse_last(row)
        if m["slug"] not in best or last > best[m["slug"]][0]:
            best[m["slug"]] = (last, display_title(row["title"]))
    return {slug: title for slug, (_, title) in best.items()}


def program_slug(title):
    """THE program slug (one owner): ledger file names and plan slugs. "Release features: phase 2"
    -> "release-features"."""
    return program_key(title).replace(" ", "-")


def candidate_slug(row):
    """A candidate program's slug: the title slug plus the session's 8-hex suffix, so it never
    collides with a real program."""
    return f"{program_slug(row.get('title')) or 'session'}-{row['sessionId'].replace('local_', '')[:8]}"


ROUTES = ("absorb", "promote", "leave")


def routes_path(home=None):
    return os.path.join(home or HOME, "sessions-to-chips", "candidate-routes.jsonl")


def load_routes(path=None):
    """-> {sessionId: {"route", "program", "at", "by"}} from the append-only routes file. The first
    line for a session wins (a route is permanent); malformed lines are skipped."""
    out = {}
    try:
        with open(path or routes_path()) as fh:
            lines = fh.read().splitlines()
    except OSError:
        return out
    for ln in lines:
        try:
            d = json.loads(ln)
        except ValueError:
            continue
        if isinstance(d, dict) and d.get("session") and d.get("route") in ROUTES:
            out.setdefault(d["session"], d)
    return out


def program_candidates(rows, since_ms, routes, self_cli=None, manifests=()):
    """-> {sid: facts} for every session that ran as a program without a [Manager] title.

    rows is the FULL store (never windowed: the root test needs every parent). A candidate is not a
    [Manager] row nor a manifest's manager instance, is itself active since since_ms, is a root (its
    spawnedFrom parent is absent or not in the store), is not the session running the caller
    (self_cli), is not routed `leave`, and has at least one child active since since_ms or at least
    two PRs in its own prs[]."""
    kids = {}
    for sid, r in rows.items():
        parent = (r.get("spawnedFrom") or {}).get("sessionId")
        if parent and parse_last(r) * 1000 >= since_ms:
            kids.setdefault(parent, []).append(sid)
    out = {}
    for sid, r in rows.items():
        if is_manager(r) or parse_last(r) * 1000 < since_ms:
            continue
        if (r.get("spawnedFrom") or {}).get("sessionId") in rows:
            continue
        if self_cli and r.get("cliSessionId") == self_cli:
            continue
        route = (routes.get(sid) or {}).get("route")
        if route == "leave":
            continue
        if manifests and manifest_for(instance_ids(r), manifests):
            continue
        children = sorted(kids.get(sid, []))
        prs = [p for p in r.get("prs") or [] if isinstance(p, dict)]
        if not children and len(prs) < 2:
            continue
        out[sid] = {"title": r.get("title") or "", "acct": r.get("_acct"), "route": route,
                    "program": (routes.get(sid) or {}).get("program"), "slug": candidate_slug(r),
                    "children": children, "prs": len(prs)}
    return out


def load_roots(path):
    """--roots <work>/candidates.json -> {sid: owner_sid}. A missing path means no candidates
    (today's behaviour). A candidate with no owner (routed leave) is not a root."""
    if not path:
        return {}
    with open(path) as fh:
        data = json.load(fh)
    return {sid: c["owner"] for sid, c in data.items() if c.get("owner")}


def root_manager(sid, rows, roots=None):
    """The program root owning sid: the first session up the spawnedFrom chain, starting at sid
    itself, that has a [Manager] title (returned as is) or is in roots (returns roots[sid], its
    owner: itself, or an absorber's manager)."""
    roots = roots or {}
    cur, seen = sid, set()
    while cur in rows and cur not in seen:
        seen.add(cur)
        if cur in roots:
            return roots[cur]
        if is_manager(rows[cur]):
            return cur
        cur = (rows[cur].get("spawnedFrom") or {}).get("sessionId")
    return None


def instance_ids(row, chain_stems=()):
    return {row["sessionId"].replace("local_", ""), row.get("cliSessionId") or ""} | set(chain_stems)


def manifest_for(ids, manifests):
    """The newest manifest naming one of `ids`, with every absorbed hit replaced by its terminal owner: an
    absorbed manifest still naming a live session (its manager moved on to the absorber) never captures it.
    A hit whose fold is broken (cycle, missing target) is dropped."""
    g = _graph(manifests)
    hits = []
    for m in manifests:
        if not any(i and any(i.startswith(p) for p in m["ids"]) for i in ids):
            continue
        owner = terminal_owner(m["slug"], g) if m.get("absorbed_by") else m["slug"]
        if owner and g.get(owner) is not None:
            hits.append(g[owner])
    return max(hits, key=lambda m: m["mtime"]) if hits else None


def families(rows, manifests, chains=None, roots=None):
    """-> {slug: {"key", "managers": [sid], "lineage": [sid], "manifest": m|None, "conflict": [...]}}.
    chains: {sessionId: [transcript stems]} widens manifest matching to every chain segment.
    roots: {candidate sid: owner}; an absorbed candidate's lineage rides its absorber's family."""
    chains = chains or {}
    groups = {}
    for sid, d in rows.items():
        if is_manager(d):
            groups.setdefault(program_key(d["title"]), []).append(sid)
    out = {}
    for key, sids in groups.items():
        found = [m for m in (manifest_for(instance_ids(rows[s], chains.get(s, ())), manifests) for s in sids) if m]
        man = max(found, key=lambda m: m["mtime"]) if found else None
        slug = man["slug"] if man else program_slug(rows[sids[0]]["title"])
        fam = out.setdefault(slug, {"key": key, "managers": [], "lineage": [], "manifest": man, "conflict": []})
        fam["managers"] += sids
        fam["conflict"] = sorted(set(fam["conflict"]) | ({m["slug"] for m in found} - {slug}))
    by_mgr = {s: slug for slug, f in out.items() for s in f["managers"]}
    for sid in rows:
        m = root_manager(sid, rows, roots)
        if m and m != sid and m in by_mgr:
            out[by_mgr[m]]["lineage"].append(sid)
    return out


def turn_verdict(row, files):
    """-> (verdict, last turn ts). ok | NON-TURN-ACTIVITY (store moved on focus or artifact rows
    only; lastAssistantUuid is in the transcript) | MISSING-TURNS | NO-TRANSCRIPT."""
    if not files:
        return "NO-TRANSCRIPT", 0.0
    last = max(tc.tail_facts(f)["last_turn_ts"] for f in files)
    want = row.get("lastAssistantUuid")
    if want and not any(tc.contains(f, want) for f in files):
        return "MISSING-TURNS", last
    gap = tc.parse_ts(row.get("lastActivityAt")) - last
    return ("NON-TURN-ACTIVITY" if gap > 1800 else "ok"), last


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--since", default="2026-01-01T00:00")
    ap.add_argument("--grep", default="")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    since = tc.parse_ts(a.since)
    rows = session_index(write=False)
    out = []
    for slug, f in families(rows, load_manifests()).items():
        mgrs = sorted((rows[s] for s in f["managers"]), key=lambda d: -(d.get("lastActivityAt") or 0))
        if a.grep.lower() not in " ".join(m["title"].lower() for m in mgrs):
            continue
        newest = max(tc.parse_ts(rows[s].get("lastActivityAt")) for s in f["managers"] + f["lineage"])
        if newest < since:
            continue
        per = []
        for m in mgrs:
            verdict, last = turn_verdict(m, tc.files_named(m.get("cliSessionId")))
            per.append({"acct": m["_acct"][:8], "session": m["sessionId"][6:14], "cli": (m.get("cliSessionId") or "")[:8],
                        "archived": bool(m.get("isArchived")), "store_last": tc.iso(tc.parse_ts(m.get("lastActivityAt"))),
                        "last_turn": tc.iso(last), "verdict": verdict})
        out.append({"program": slug, "absorbed_by": (f["manifest"] or {}).get("absorbed_by"),
                    "managers": per, "lineage_last": tc.iso(newest), "children": len(f["lineage"])})
    out.sort(key=lambda r: r["lineage_last"], reverse=True)
    if a.json:
        print(json.dumps(out, indent=2))
        return
    for r in out:
        ab = f"  absorbed_by {r['absorbed_by']}" if r["absorbed_by"] else ""
        print(f"\n{r['program']}{ab}  lineage-last {r['lineage_last']}  children {r['children']}")
        for m in r["managers"]:
            print(f"   {m['acct'][:8]}:{m['session']} cli {m['cli']}{' arch' if m['archived'] else ''}  "
                  f"store {m['store_last']}  last turn {m['last_turn']}  {m['verdict']}")


if __name__ == "__main__":
    main()
