#!/usr/bin/env python3
"""Hermetic tests for render_state.py, state_view.py and state_index.py. Every path is a temp dir; the engine
is real and reads a tracker fixture; gh and git are a recorded-fixture runner. One class uses the real Stop
guard and skips where it is not installed. A budget class checks real rendered pages when
STATE_VIEW_BUDGET_DIR names their programs dir
and STATE_VIEW_BUDGET_PROGRAMS lists the slugs.

Run: python3 -m unittest test_render_state
"""
import datetime as dt
import glob
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

# One temp root shared with test_state_sources, because the store reads its paths once at import.
TMP = os.environ.setdefault("STATE_PAGE_TEST_TMP", tempfile.mkdtemp(prefix="state-page-test-"))
PROGRAMS = os.path.join(TMP, "orchestrator", "programs")
WS = os.path.join(TMP, "ws")
REAL_GUARD = os.path.join(os.path.expanduser("~/.claude"), "scripts", "manager_arm_guard.py")
os.environ.update({"S2C_CLAUDE_HOME": TMP, "S2C_STORE": os.path.join(TMP, "store"),
                   "S2C_SESSION_INDEX": os.path.join(TMP, "index.json"), "WORK_STATE_PROGRAMS": PROGRAMS,
                   "WORK_STATE_DIR": WS, "WORK_STATE_LANE_ROWS": os.path.join(TMP, "lanes.jsonl"),
                   "WORK_STATE_ANALYTICS": os.path.join(TMP, "analytics.jsonl"),
                   "WORK_STATE_GUARD_SCRIPT": REAL_GUARD, "RENDER_STATE_NO_OPEN": "1"})
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import render_state as rs  # noqa: E402
import state_index as si  # noqa: E402
import state_view as sv  # noqa: E402

NOW = dt.datetime(2026, 11, 3, 12, 0, tzinfo=dt.timezone.utc)
REPO = "acme/shop"
SHA_M, SHA_D = "a" * 40, "d" * 40
WRITER = "local_5e551011-0000-4000-8000-000000000001"
HEAD = f"updated_at: 2026-11-03T11:00:00Z\nwriter: {WRITER} (account acct-1)\nsince-last-session: first head\n"
VIEW = {"destination": "The shop takes orders in production.",
        "outcomes": [{"outcome": "Orders are accepted", "tickets": ["TKT-2"]},
                     {"outcome": "Orders are paid", "tickets": ["TKT-4"]}],
        "needs_you": [{"ask": "Merge it?", "recommended": "Yes"}],
        "decisions": [{"date": "2026-11-02T10:00:00Z", "decision": "Use one template", "why": "One owner", "by": "founder"}],
        "dead_ends": [{"date": "2026-11-01T10:00:00Z", "what": "A second page", "why": "two owners"}]}
AT_WAKE = """## AT-WAKE
Status: DONE
Next action: stale old action

## AT-WAKE
Status: WORKING
Wake: ScheduleWakeup fires 2026-11-03T12:30:00Z (1800s) on CI; on fire: read the CI result
Next action: grade the lane
Owner: manager
"""


def child(ticket, stype, kind="task", blocked_by=(), order=0):
    return {"ticket": ticket, "title": f"Title {ticket}", "order": order, "created_at": "2026-11-01T00:00:00Z",
            "updated_at": "2026-11-01T00:00:00Z", "state": {"type": stype, "name": stype}, "kind": kind,
            "kind_inferred": False, "blocked_by": [{"ticket": b, "state": {"type": "completed"}} for b in blocked_by],
            "blocks": [], "errors": []}


def tracker_fixture(bake_state="canceled"):
    kids = [child("TKT-2", "completed", "ship", order=1), child("TKT-3", bake_state, "bake", ["TKT-2"], 2),
            child("TKT-4", "backlog", "task", order=3), child("TKT-5", "completed", "task", order=4)]
    data = {"schema": "work-state-tracker/1", "map": {"ticket": "TKT-1", "title": "Map", "state": {"type": "started", "name": "x"}},
            "taken_at": "2026-11-03T11:59:00Z", "children_count": len(kids), "page_size": 50, "truncated": False,
            "requests": [], "children": kids}
    path = os.path.join(TMP, f"tracker-{bake_state}.json")
    with open(path, "w") as fh:
        json.dump(data, fh)
    return path


REPOS = [{"repo": REPO, "path": TMP, "ticket_pattern": "TKT-\\d+", "main": "main", "red_main_cmd": None,
          "red_main_unproven": "no read-only main-health verb yet",
          "surfaces": [{"name": "backend", "kind": "deployment", "environment": "prod", "proof_step": "Deploy stack",
                        "paths": ["apps/backend/**"]}], "security_paths": ["**/auth/**"]}]


def view_block(obj):
    body = obj if isinstance(obj, str) else json.dumps(obj, indent=1)
    return f"## VIEW\n```json\n{body}\n```\n"


def write_program(slug, manifest=None, state=None, events=None, bake_state="canceled", repos=REPOS):
    os.makedirs(PROGRAMS, exist_ok=True)
    base = os.path.join(PROGRAMS, slug)
    default = {"program": slug, "goal": "Reach the destination", "manager_session": "local_x",
               "map": {"issue": "TKT-1", "url": "https://tracker.example/issue/TKT-1", "project": "",
                       "snapshot_cmd": ["cat", tracker_fixture(bake_state)]},
               "ceded": [], "shared_touch_not_owned": [], "gates_held_by_manager": ["prod merge"],
               "bindings": [{"ticket": "TKT-4", "bound_at": "2026-11-03T11:00:00Z", "bake": "required",
                             "carriers": [{"type": "lane", "id": "lane-a", "bound_at": "2026-11-03T11:00:00Z"}]}],
               "updated_at": "2026-11-03T11:00:00Z"}
    if repos is not None:
        default["repos"] = repos
    with open(base + ".json", "w") as fh:
        json.dump(default if manifest is None else manifest, fh)
    with open(base + ".state.md", "w") as fh:
        fh.write(HEAD + AT_WAKE + "\n" + view_block(VIEW) if state is None else state)
    with open(base + ".events.jsonl", "w") as fh:
        fh.write(events if events is not None else '{"ts":"2026-11-03T10:00:00Z","event":"dispatched","note":"go"}\n')
    return base


class GhFake:
    """Recorded-fixture runner for gh and git. One merged PR for TKT-2, deployed at SHA_D whose Deploy stack ran."""

    def __init__(self, merged_at="2026-11-03T11:30:00Z", fail=None, files=("apps/backend/orders.ts",)):
        self.merged_at, self.fail, self.files, self.calls = merged_at, fail, list(files), []

    def __call__(self, argv, capture_output=True, text=True, timeout=None, cwd=None, **_):
        j = " ".join(argv)
        self.calls.append(j)
        if self.fail and argv[0] == "gh":
            return self.res(1, "", self.fail)
        if "pr list" in j and "--search" in j:
            return self.res(0, [{"number": 7, "title": "feat(orders): TKT-2 accept orders", "headRefName": "feat/tkt-2",
                                 "state": "MERGED", "isDraft": False, "mergedAt": self.merged_at,
                                 "mergeCommit": {"oid": SHA_M}, "additions": 10, "deletions": 2, "updatedAt": self.merged_at},
                                {"number": 8, "title": "feat(pay): TKT-4 pay", "headRefName": "feat/tkt-4", "state": "OPEN",
                                 "isDraft": False, "mergedAt": None, "mergeCommit": None, "additions": 5, "deletions": 0,
                                 "updatedAt": "2026-11-03T11:40:00Z"},
                                {"number": 4, "title": "unrelated work", "headRefName": "x", "state": "MERGED",
                                 "mergedAt": "2026-10-01T00:00:00Z"}])
        if "pr list" in j and "--state open" in j:
            return self.res(0, [{"number": 8, "files": [{"path": "apps/pay/a.ts", "additions": 5, "deletions": 0}],
                                 "additions": 5, "deletions": 0}])
        if "pr view 7" in j and "files" in j:
            return self.res(0, {"files": [{"path": f} for f in self.files]})
        if "deployments?environment=prod" in j:
            return self.res(0, [{"id": 1, "sha": SHA_D, "created_at": "2026-11-03T11:45:00Z"}])
        if "deployments/1/statuses" in j:
            return self.res(0, {"state": "success", "log_url": f"https://github.com/{REPO}/actions/runs/5/job/55",
                                "created_at": "2026-11-03T11:50:00Z"})
        if "actions/jobs/55" in j:
            return self.res(0, {"name": "deploy", "steps": [{"name": "Deploy stack", "conclusion": "success"}]})
        if "merge-base --is-ancestor" in j:
            return self.res(0 if argv[-2] == SHA_M and argv[-1] == SHA_D else 1, "")
        return self.res(1, "", "no route: " + j)

    @staticmethod
    def res(rc, out, err=""):
        return types.SimpleNamespace(returncode=rc, stdout=out if isinstance(out, str) else json.dumps(out), stderr=err)


def render(slug, fake=None, argv=()):
    buf = io.StringIO()
    with redirect_stdout(buf), mock.patch.object(si, "read_lane_pools", return_value=[]):
        rc = rs.main(["--program", slug, *argv], run=fake or GhFake())
    line = buf.getvalue().strip().splitlines()
    return rc, (json.loads(line[-1]) if line else None)


def payload_of(path):
    with open(path) as fh:
        html = fh.read()
    m = re.search(r'<script id="state-payload" type="application/json">(.*?)</script>', html, re.S)
    return html, json.loads(m.group(1))


def tree_hash(path):
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def clean_derived():
    shutil.rmtree(WS, ignore_errors=True)
    for p in glob.glob(os.path.join(PROGRAMS, "*.state.html")) + glob.glob(os.path.join(PROGRAMS, "*.state.json")):
        os.unlink(p)


class Inject(unittest.TestCase):
    def test_data_cannot_close_the_script_tag(self):
        out = rs.inject("<a>__STATE_PAYLOAD__</a>", {"x": "</script><script>alert(1)</script> "})
        self.assertNotIn("</script>", out)
        self.assertNotIn(" ", out)
        self.assertEqual(json.loads(out[3:-4])["x"], "</script><script>alert(1)</script> ")

    def test_refuses_a_template_without_exactly_one_placeholder(self):
        for bad in ("none", "__STATE_PAYLOAD__ __STATE_PAYLOAD__"):
            with self.assertRaises(ValueError):
                rs.inject(bad, {})


class Template(unittest.TestCase):
    def setUp(self):
        with open(rs.TEMPLATE) as fh:
            self.text = fh.read()

    def test_loads_nothing_from_the_network(self):
        for pattern in (r"<link\b", r"@import", r"url\(", r"\bsrc\s*=", r"\bfetch\(", r"XMLHttpRequest", r"srcdoc"):
            self.assertIsNone(re.search(pattern, self.text), pattern)

    def test_the_only_iframe_src_is_a_relative_sibling(self):
        sets = re.findall(r"setAttribute\('src',\s*(\w+)\)", self.text)
        self.assertEqual(sets, ["file"])
        guard = re.search(r"var DIAGRAM_SRC = /(.+)/;", self.text).group(1)
        self.assertTrue(re.match(guard, "p.arch/0123456789ab/system.html"))
        for bad in ("https://x.test/a.html", "/etc/a.html", "../p.arch/0123456789ab/a.html", "file:///a.html"):
            self.assertIsNone(re.match(guard, bad), bad)
        self.assertIn("if (DIAGRAM_SRC.test(file)) frame.setAttribute('src', file)", self.text)

    def test_data_never_reaches_markup(self):
        for bad in ("innerHTML", "insertAdjacentHTML", "document.write", "outerHTML"):
            self.assertNotIn(bad, self.text)

    def test_no_em_or_en_dash(self):
        self.assertNotIn("—", self.text)
        self.assertNotIn("–", self.text)

    def test_states_that_must_never_be_upgraded_have_their_words(self):
        for words in ("Exposure unstated", "Deploy not established", "Main health unavailable", "Red, no owner",
                      "Ticket records bake pass", "Bake canceled", "Cannot tell", "unknown"):
            self.assertIn(words, self.text)


class LanePoolsIndex(unittest.TestCase):
    def write_index(self, directory, result):
        run = mock.Mock(return_value=result)
        path = os.path.join(directory, "index.state.html")
        source = lambda now: si.read_lane_pools(now, run=run, directory=directory)
        self.assertEqual(rs.write_index(path, NOW, pool_source=source), path)
        self.assertEqual(run.call_args.args[0][-1], "--json")
        self.assertEqual(run.call_args.kwargs["env"]["CODEX_HEADROOM_LOG"], "/dev/null")
        return payload_of(path)

    def test_index_shows_both_pools_and_utc_reset_times(self):
        with tempfile.TemporaryDirectory() as directory:
            email = "lane@example.invalid"
            snapshot = Path(directory, email + ".json")
            snapshot.write_text(json.dumps({
                "account": email, "seven_day": {"used_percentage": 11, "resets_at": NOW.timestamp() + 302400},
                "written_at": NOW.timestamp()}))
            os.utime(snapshot, (NOW.timestamp(), NOW.timestamp()))
            result = types.SimpleNamespace(returncode=0, stdout=json.dumps({
                "used_percent": 1, "expected_percent": 28, "resets_at": NOW.timestamp() + 3600}))
            html, data = self.write_index(directory, result)
        self.assertIn("section('Lane pools'", html)
        codex, claude = data["lane_pools"]
        self.assertEqual(codex, {"label": "Codex", "used": "1%", "expected": "28%", "reset": "2026-11-03T13:00:00Z"})
        self.assertRegex(claude["label"], r"^Claude: lane-[0-9a-f]{8}$")
        self.assertEqual((claude["used"], claude["expected"], claude["reset"]),
                         ("11%", "50%", "2026-11-07T00:00:00Z"))

    def test_failed_codex_read_shows_unknown_even_if_it_prints_json(self):
        with tempfile.TemporaryDirectory() as directory:
            result = types.SimpleNamespace(returncode=2, stdout='{"used_percent": 0, "expected_percent": 0}')
            _, data = self.write_index(directory, result)
        self.assertEqual(data["lane_pools"][0],
                         {"label": "Codex", "used": "unknown", "expected": "unknown", "reset": "unknown"})

    def test_a_near_cap_codex_read_exit_1_is_shown_as_measured(self):
        # The gate exits 1 for "near cap, still dispatches"; that reading is real, not a failure.
        with tempfile.TemporaryDirectory() as directory:
            result = types.SimpleNamespace(returncode=1, stdout='{"used_percent": 96, "expected_percent": 99}')
            _, data = self.write_index(directory, result)
        self.assertEqual((data["lane_pools"][0]["used"], data["lane_pools"][0]["expected"]), ("96%", "99%"))


class ViewBlock(unittest.TestCase):
    def read(self, text):
        problems = []
        out = sv.read_view(text, NOW, problems)
        return out["view"], out["legacy"], [p["detail"] for p in problems]

    def test_valid_v2_block(self):
        view, legacy, problems = self.read(view_block(VIEW))
        self.assertEqual((view, legacy, problems), (VIEW, [], []))

    def test_last_block_wins(self):
        view, _, _ = self.read(view_block({"destination": "old"}) + "## Other\n" + view_block({"destination": "new"}))
        self.assertEqual(view["destination"], "new")

    def test_every_bad_input_is_reported_never_dropped_silently(self):
        for body, needle in (("{not json", "not valid JSON"), ("[1]", "must be an object"),
                             ('{"surprise": 1}', "unknown key `surprise`"), ('{"outcomes": "x"}', "`outcomes` must be a list"),
                             ('{"destination": 3}', "`destination` must be text"),
                             ('{"design": [{"what": "w", "kind": "essay"}]}', "design[0].kind must be one of"),
                             ('{"exposure": [{"ref": "#1", "state": "on"}]}', "exposure[0].state must be one of"),
                             ('{"decisions": [{"decision": "d", "date": "2026-11-03"}]}', "RFC3339"),
                             ('{"decisions": [{"decision": "d", "date": "2027-01-01T00:00:00Z"}]}', "in the future"),
                             ('{"updated_at": "2026-11-03"}', "retired key; move it to the file head"),
                             ('{"outcomes": [{"outcome": "o", "extra": 1}]}', "unknown keys ['extra']"),
                             ('{"adopted": {"refs": ["#1"]}}', "`adopted` must be a list"),
                             ('{"adopted": [{"refs": ["#1"]}]}', "adopted[0] needs a text `note`"),
                             ('{"adopted": [{"note": "n"}]}', "adopted[0] needs `refs`"),
                             ('{"adopted": [{"note": "n", "refs": "#1"}]}', "adopted[0].refs must be a list"),
                             ('{"adopted": [{"note": "n", "refs": ["#1"], "by": "x"}]}', "unknown keys ['by']")):
            _, _, problems = self.read(view_block(body))
            self.assertTrue(any(needle in p for p in problems), (body, problems))

    def test_a_bare_string_row_is_its_required_field(self):
        lines = [f"Decision {i}" for i in range(5)]
        view, _, problems = self.read(view_block({"decisions": lines, "outcomes": ["Ship it"]}))
        self.assertEqual(view["decisions"], [{"decision": d, "date_missing": True} for d in lines])
        self.assertEqual(view["outcomes"], [{"outcome": "Ship it"}])
        self.assertEqual(problems, [f"decisions[{i}] needs a `date`; it is shown tagged date_missing" for i in range(5)])
        _, _, problems = self.read(view_block({"decisions": ["  "]}))
        self.assertTrue(any("decisions[0] needs a text `decision`" in p for p in problems), problems)

    def test_v1_keys_stay_visible_and_name_their_v2_home(self):
        _, legacy, problems = self.read(view_block({"explanation": "Builds it.", "proven": [{"claim": "c", "evidence": "e"}]}))
        self.assertEqual({(x["key"], x["home"]) for x in legacy},
                         {("explanation", "destination"), ("proven", "the derived Production truth")})
        self.assertEqual(legacy[0]["text"] if legacy[0]["key"] == "explanation" else legacy[1]["text"], ["Builds it."])
        self.assertTrue(any("retired key; move it to destination" in p for p in problems))


GOOD_HEAD = HEAD.rstrip("\n")
BARE = "5e551011-0000-4000-8000-0000000000aa"


class FileHead(unittest.TestCase):
    """Row 10: the one head parser. Every non-ok head gives exactly one Problems row naming the expected form."""

    def read(self, text, now=NOW):
        problems = []
        head, reason = sv.read_head(text, now, problems)
        return head, reason, [p["detail"] for p in problems]

    def test_canonical_head_is_ok(self):
        head, reason, problems = self.read(GOOD_HEAD + "\n# Shop state\n")
        self.assertEqual((reason, problems), ("ok", []))
        self.assertEqual(head, {"updated_at": "2026-11-03T11:00:00Z", "writer": WRITER, "account": "acct-1",
                                "since": "first head"})

    def test_each_malformed_head_is_unparsed_with_one_row(self):
        w = f"writer: {WRITER} (account acct-1)"
        cases = {
            "missing key": f"updated_at: 2026-11-03T11:00:00Z\nsince-last-session: x\n# T",
            "misordered": f"{w}\nupdated_at: 2026-11-03T11:00:00Z\nsince-last-session: x\n# T",
            "date only": f"updated_at: 2026-11-03\n{w}\nsince-last-session: x\n# T",
            "future": f"updated_at: 2026-11-04T11:00:00Z\n{w}\nsince-last-session: x\n# T",
            "short writer": "updated_at: 2026-11-03T11:00:00Z\nwriter: local_5e551011 (account acct-1)\nsince-last-session: x",
            "bare cli uuid": f"updated_at: 2026-11-03T11:00:00Z\nwriter: {BARE} (account acct-1)\nsince-last-session: x",
            "empty since": f"updated_at: 2026-11-03T11:00:00Z\n{w}\nsince-last-session: \n# T",
        }
        for name, text in cases.items():
            head, reason, problems = self.read(text)
            self.assertEqual((head, reason, len(problems)), (None, "unparsed", 1), (name, problems))
            self.assertIn("expected `", problems[0], name)

    def test_title_first_is_missing(self):
        head, reason, problems = self.read("# Shop state\n\nbody\n")
        self.assertEqual((head, reason, len(problems)), (None, "missing", 1))

    def test_real_ad_hoc_formats_are_rejected_naming_the_form(self):
        real = {  # de-identified shapes measured on 2026-11-16
            "A": f"updated_at: 2026-10-27T14:35:00Z\nsession: {BARE}\n# Program A state\n",
            "B": "# Program B state (updated_at 2026-10-26T19:22:11Z)\n\n## AT-WAKE\n",
            "C": "# Program C — manager local_5e551011 on the other account, updated 2026-11-03\n",
            "D": "# [Manager] Program D state (updated 2026-10-26T22:11:26Z)\n",
        }
        for name, text in real.items():
            head, reason, problems = self.read(text)
            self.assertIsNone(head, name)
            self.assertIn(reason, ("missing", "unparsed"), name)
            self.assertEqual(len(problems), 1, name)
            self.assertIn("writer: local_<uuid> (account <account id>)" if name != "A" else "expected `writer:",
                          problems[0], name)


class WriteHead(unittest.TestCase):
    """Row 10: the one head writer, run as the CLI against a temp store and programs dir."""
    CLI = "5e551011-0000-4000-8000-0000000000c1"

    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="write-head-", dir=TMP)
        self.store, self.programs = os.path.join(self.root, "store"), os.path.join(self.root, "programs")
        os.makedirs(self.programs)
        self.path = os.path.join(self.programs, "shop.state.md")
        self.body = "# Shop state\n\n## AT-WAKE\nStatus: WORKING\n"

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def session(self, sid, cli, acct="acct-1"):
        d = os.path.join(self.store, acct, "org-1")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, f"{sid}.json"), "w") as fh:
            json.dump({"sessionId": sid, "cliSessionId": cli, "title": "[Manager] Shop", "lastActivityAt": 1}, fh)

    def run_cli(self, since="merged #7", cli=CLI):
        env = dict(os.environ, S2C_STORE=self.store, WORK_STATE_PROGRAMS=self.programs)
        env.pop("CLAUDE_SESSION_ID", None)
        if cli:
            env["CLAUDE_SESSION_ID"] = cli
        return subprocess.run([sys.executable, "-I", os.path.join(HERE, "state_view.py"), "--write-head", "shop",
                               "--since", since], capture_output=True, text=True, env=env)

    def write(self, text):
        with open(self.path, "w") as fh:
            fh.write(text)

    def text(self):
        with open(self.path) as fh:
            return fh.read()

    def test_writes_a_fresh_head_above_a_bare_title(self):
        self.session(WRITER, self.CLI)
        self.write(self.body)
        before = dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
        res = self.run_cli()
        self.assertEqual(res.returncode, 0, res.stderr)
        text = self.text()
        self.assertTrue(text.endswith("\n" + self.body), text)
        self.assertEqual(text.split("\n")[1], f"writer: {WRITER} (account acct-1)")
        head, reason = sv.read_head(text, dt.datetime.now(dt.timezone.utc), [])
        self.assertEqual(reason, "ok")
        self.assertLessEqual(abs((sv.head_time(head) - before).total_seconds()), 2)
        self.assertEqual(head["since"], "merged #7")

    def test_replaces_an_ad_hoc_head_and_keeps_every_later_byte(self):
        self.session(WRITER, self.CLI)
        self.write(f"updated_at: 2026-10-27T14:35:00Z\nsession: {BARE}\n" + self.body)
        self.assertEqual(self.run_cli().returncode, 0)
        lines = self.text().split("\n")
        self.assertEqual([x.split(":")[0] for x in lines[:3]], ["updated_at", "writer", "since-last-session"])
        self.assertEqual("\n".join(lines[3:]), self.body)
        self.assertEqual(self.run_cli("second").returncode, 0)  # rewrites its own head in place
        self.assertEqual("\n".join(self.text().split("\n")[3:]), self.body)

    def test_refusals_write_nothing(self):
        self.write(self.body)
        cases = [("no row", {}, "matches no store row"), ("no env", {"cli": None}, "no CLAUDE_SESSION_ID"),
                 ("empty since", {"since": " "}, "--since is empty")]
        for name, kw, needle in cases:
            res = self.run_cli(**kw)
            self.assertNotEqual(res.returncode, 0, name)
            self.assertIn("write-head refused", res.stderr, name)
            self.assertIn(needle, res.stderr, name)
            self.assertEqual(self.text(), self.body, name)
        self.session(WRITER, self.CLI)
        self.session("local_5e551011-0000-4000-8000-000000000002", self.CLI, acct="acct-2")
        res = self.run_cli()
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("matches 2 store rows", res.stderr)
        self.assertEqual(self.text(), self.body)


class HeadReaders(unittest.TestCase):
    def test_view_updated_at_is_not_migrated_with_the_head_as_its_home(self):
        problems = []
        out = sv.read_view(view_block({"updated_at": "2026-11-03T11:00:00Z", "destination": "d"}), NOW, problems)
        self.assertEqual([(x["key"], x["home"].startswith("the file head")) for x in out["legacy"]], [("updated_at", True)])
        self.assertNotIn("updated_at", out["view"])

    def test_staleness_reads_the_head(self):
        head = {"updated_at": "2026-11-03T11:00:00Z", "writer": WRITER, "account": "a", "since": "x"}
        events = [{"id": "e1", "kind": "merged", "at": "2026-11-03T11:30:00Z"},
                  {"id": "e0", "kind": "merged", "at": "2026-11-03T10:30:00Z"}]
        st = rs.staleness(head, events)
        self.assertEqual((st["stale"], st["since"], st["ids"]), (True, "2026-11-03T11:00:00Z", ["e1"]))
        self.assertEqual(rs.staleness(None, events)["reason"], "no valid file head")

    def test_a_decision_without_a_date_is_shown_and_tagged(self):
        problems = []
        out = sv.read_view(view_block({"decisions": [{"decision": "Use one template"}]}), NOW, problems)
        self.assertEqual(out["view"]["decisions"], [{"decision": "Use one template", "date_missing": True}])
        self.assertEqual(len(problems), 1)

    def test_two_at_wake_blocks_are_a_state_file_problem_and_one_is_not(self):
        two, one = [], []
        rs.log_shape(AT_WAKE + view_block(VIEW), two)
        rs.log_shape("## AT-WAKE\nStatus: WORKING\n" + view_block(VIEW), one)
        self.assertEqual([p["detail"][:15] for p in two], ["2 AT-WAKE block"])
        self.assertEqual(one, [])


class Grills(unittest.TestCase):
    def setUp(self):
        self.dir = os.path.join(TMP, "orchestrator", "grills")
        shutil.rmtree(self.dir, ignore_errors=True)
        os.makedirs(self.dir)

    def write(self, name, text):
        with open(os.path.join(self.dir, name), "w") as fh:
            fh.write(text)

    def test_open_and_answered(self):
        self.write("alpha-2026-11-03.md", "1. Push it?\n   - Options: A (recommended)\n2. Merge it?\n\nAnswers:\n1. A) yes\n")
        out = rs.read_grills("alpha", [])
        self.assertEqual([q["question"] for q in out["open"]], ["Merge it?"])
        self.assertEqual([(q["question"], q["answer"]) for q in out["answered"]], [("Push it?", "A) yes")])

    def test_another_programs_grill_with_the_same_prefix_is_not_read(self):
        self.write("alpha-b-2026-11-03.md", "1. Not yours?\n")
        self.assertEqual(rs.read_grills("alpha", [])["open"], [])


class EndToEnd(unittest.TestCase):
    def setUp(self):
        clean_derived()

    def test_waiter_message_survives_page_and_context(self):
        base = write_program("waiter-page")
        write_program("waiting-program", manifest={"program": "waiting-program", "goal": "Wait for the foundation",
                      "manager_session": "waiting-manager", "map": {"issue": "WAIT-1"}, "bindings": []})
        with open(base + ".json") as fh:
            manifest = json.load(fh)
        path = manifest["map"]["snapshot_cmd"][1]
        with open(path) as fh:
            tracker = json.load(fh)
        tracker["children"][0]["blocks"] = [{"ticket": "WAIT-1", "state": {"type": "started"}}]
        tracker["children"][2]["blocked_by"] = [{"ticket": "TKT-2", "state": {"type": "completed"}}]
        with open(path, "w") as fh:
            json.dump(tracker, fh)
        render("waiter-page")
        html, payload = payload_of(base + ".state.html")
        row = next(h for h in payload["now"]["held_by"] if h["kind"] == "waiter" and h["waiter"] == "TKT-4")
        self.assertEqual(row["tell"], "local_x")
        external = next(h for h in payload["now"]["held_by"] if h["kind"] == "waiter" and h["waiter"] == "WAIT-1")
        self.assertEqual(external["tell"], "waiting-manager")
        self.assertIn("TKT-2 is completed", row["message"])
        self.assertIn("h.kind === 'waiter'", html)
        with open(base + ".state.json") as fh:
            sidecar = json.load(fh)
        self.assertTrue(any("tell local_x:" in h for h in sidecar["held_by"]))
        self.assertIn("TKT-2", sidecar["held_ids"])
        output = io.StringIO()
        with redirect_stdout(output):
            self.assertEqual(rs.main(["--program", "waiter-page", "--context"], run=GhFake()), 0)
        self.assertIn("TKT-4 waits on TKT-2; tell local_x:", output.getvalue())
        self.assertRegex(output.getvalue(), r"\n(Rulings in force|Rulings ledger unreadable)")
        self.assertIn("Instruction changes (", output.getvalue())
        self.assertIn(row["message"], output.getvalue())
        self.assertNotIn("blocked_by", output.getvalue())
        # Mutation control: dropping the relation drops the message in both renderings.
        tracker["children"][2]["blocked_by"] = []
        with open(path, "w") as fh:
            json.dump(tracker, fh)
        clean_derived()
        render("waiter-page")
        _, payload = payload_of(base + ".state.html")
        self.assertFalse(any(h["kind"] == "waiter" and h["waiter"] == "TKT-4" for h in payload["now"]["held_by"]))
        self.assertNotIn("TKT-4 waits on TKT-2", rs.state_brief.brief(payload))

    def test_renders_page_sidecar_and_index_from_every_owner(self):
        base = write_program("e2e")
        before = {p: tree_hash(base + p) for p in (".json", ".state.md", ".events.jsonl")}
        rc, line = render("e2e")
        self.assertEqual(rc, 0)
        self.assertEqual({p: tree_hash(base + p) for p in before}, before, "the render must not write its sources")
        html, data = payload_of(base + ".state.html")
        self.assertNotIn(rs.PLACEHOLDER, html)
        self.assertEqual((data["schema"], data["kind"], data["destination"]), ("state-view/2", "program", VIEW["destination"]))
        prod = data["now"]["production"]
        rows = {r["pr"]: r for r in prod["rows"] + data["history"]["shipped"]}
        self.assertNotIn(4, rows, "a PR matching only by number is dropped")
        self.assertEqual(rows[8]["ladder"]["step"], "open")
        merged = rows[7]["ladder"]
        self.assertEqual([s["state"] for s in merged["steps"]["deploy"]], ["deployed"])
        self.assertEqual(merged["steps"]["exposure"]["state"], "unstated", "deployed never reads as live")
        self.assertEqual(merged["steps"]["bake"]["verdict"], "fail")
        main = [h for h in data["now"]["held_by"] if h["kind"] == "main"][0]
        self.assertEqual(main["state"], "unavailable")
        self.assertIn("main-health", main["why"])
        self.assertEqual(line["author"][:2], ["done: summarize #7 (what changed for the product, and why)",
                                              "exposure: #7 deployed, no row"])
        self.assertTrue(line["stale"], "the merge at 11:30 is newer than updated_at 11:00")
        with open(base + ".state.json") as fh:
            side = json.load(fh)
        self.assertEqual(side["schema"], si.SIDECAR_SCHEMA)
        self.assertEqual(side["holdings"][REPO]["prs"], {"8": ["apps/pay/a.ts"]})
        _, index = payload_of(os.path.join(PROGRAMS, "index.state.html"))
        self.assertIn("e2e", [r["program"] for r in index["rows"]])

    def test_string_and_object_decisions_both_render_and_satisfy_the_author_line(self):
        lines = [f"Decision {i}" for i in range(5)]
        for slug, decisions, want in (("dec-strings", lines, lines),
                                      ("dec-objects", VIEW["decisions"], [d["decision"] for d in VIEW["decisions"]])):
            base = write_program(slug, state=HEAD + AT_WAKE + "\n" + view_block(dict(VIEW, decisions=decisions)))
            rc, line = render(slug)
            self.assertEqual(rc, 0)
            _, data = payload_of(base + ".state.html")
            self.assertEqual([d["decision"] for d in data["history"]["decisions"]], want)
            self.assertNotIn("decisions: none written", line["author"] + data["author"])
            bad = [p["detail"] for p in data["problems"] if "decisions[" in p["detail"]]
            self.assertEqual(bad, [f"decisions[{i}] needs a `date`; it is shown tagged date_missing"
                                   for i in range(5)] if slug == "dec-strings" else [], data["problems"])

    def test_a_canceled_bake_keeps_its_outcome_on_now(self):
        write_program("bake")
        render("bake")
        _, data = payload_of(os.path.join(PROGRAMS, "bake.state.html"))
        first = data["now"]["outcomes"][0]
        self.assertEqual((first["outcome"], first["state"]), ("Orders are accepted", "bake"))
        self.assertEqual(first["tickets"][0]["bake_ended"], "canceled")
        self.assertEqual(data["history"]["outcomes"], [])
        self.assertIn(7, [r["pr"] for r in data["now"]["production"]["rows"]], "a failed bake is not shipped")

    def test_a_passed_bake_moves_the_outcome_to_history(self):
        write_program("baked", bake_state="completed")
        render("baked")
        _, data = payload_of(os.path.join(PROGRAMS, "baked.state.html"))
        self.assertEqual([o["outcome"] for o in data["history"]["outcomes"]], ["Orders are accepted"])
        self.assertEqual(data["history"]["outcomes"][0]["tickets"][0]["ended"], "completed")

    def test_a_retired_direct_push_survives_deleting_every_derived_output(self):
        push = {"ts": "2026-11-02T09:00:00Z", "event": "binding-retired", "lane": "TKT-5", "merge_sha": SHA_M,
                "binding": {"ticket": "TKT-5", "bake": "none:docs", "bound_at": "2026-11-02T08:00:00Z", "carriers": [],
                            "publication": {"repo": REPO, "sha": SHA_M, "via": "push"}}}
        base = write_program("push", events=json.dumps(push) + "\n" + json.dumps(push) + "\n")
        render("push")
        clean_derived()
        render("push")
        _, data = payload_of(base + ".state.html")
        pubs = data["history"]["publications"]
        self.assertEqual([(p["sha"], p["ticket"]) for p in pubs], [(SHA_M, "TKT-5")], "deduplicated, never lost")

    def test_since_events_have_a_baseline_after_the_first_render(self):
        write_program("since")
        render("since")
        _, first = payload_of(os.path.join(PROGRAMS, "since.state.html"))
        self.assertFalse(first["since"]["baseline"])
        self.assertTrue(all(e["at"] for e in first["since"]["events"]))
        render("since")
        _, second = payload_of(os.path.join(PROGRAMS, "since.state.html"))
        self.assertTrue(second["since"]["baseline"])
        merge = [e for e in second["since"]["events"] if e["id"] == f"merge:{REPO}#7"][0]
        self.assertEqual(merge["at"], "2026-11-03T11:30:00Z", "a merge carries its own time, not first-seen")

    def test_overlap_reads_other_programs_sidecars(self):
        write_program("one")
        other = write_program("two")
        with open(other + ".json") as fh:
            m = json.load(fh)
        m["bindings"][0]["paths"] = ["apps/pay/**"]
        m["bindings"][0]["publication"] = {"repo": REPO, "pr": 99}
        with open(other + ".json", "w") as fh:
            json.dump(m, fh)
        render("two")
        render("one")
        _, data = payload_of(os.path.join(PROGRAMS, "one.state.html"))
        self.assertEqual([(o["program"], o["paths"]) for o in data["now"]["overlap"]], [("two", ["apps/pay/a.ts"])])
        _, index = payload_of(os.path.join(PROGRAMS, "index.state.html"))
        self.assertTrue(any(b["kind"] == "overlap" and {b["a"], b["b"]} == {"one", "two"} for b in index["blockers"]))


class FoldedMissions(unittest.TestCase):
    """Row 11: the owner's page and --context brief list its open folded missions with the absorbed goal; a
    closed mission is omitted; nothing about missions is written into state.md."""

    def setUp(self):
        # Pin the store and the engine subprocess to this module's dirs: a module imported later in a full
        # discover run rebinds both the store constants and os.environ.
        import work_state_store as store
        from unittest import mock
        for name, value in (("PROGRAMS", PROGRAMS), ("STATE_DIR", WS)):
            self.addCleanup(setattr, store, name, getattr(store, name))
            setattr(store, name, value)
        env = mock.patch.dict(os.environ, {
            "S2C_CLAUDE_HOME": TMP, "S2C_STORE": os.path.join(TMP, "store"),
            "S2C_SESSION_INDEX": os.path.join(TMP, "index.json"), "WORK_STATE_PROGRAMS": PROGRAMS,
            "WORK_STATE_DIR": WS, "WORK_STATE_LANE_ROWS": os.path.join(TMP, "lanes.jsonl"),
            "WORK_STATE_ANALYTICS": os.path.join(TMP, "analytics.jsonl")})
        env.start()
        self.addCleanup(env.stop)
        clean_derived()
        self.owner = write_program("mission-owner")
        fold = {"id": "mission-open@2026-11-03T10:00:00Z", "since": "2026-11-03T10:00:00Z", "by": "t", "closed": None}
        for slug, goal, f in (("mission-open", "Ship the folded payments goal", fold),
                              ("mission-shut", "A finished folded goal",
                               dict(fold, id="mission-shut@2026-11-03T10:00:00Z",
                                    closed={"at": "2026-11-03T11:00:00Z", "reason": "landed"}))):
            write_program(slug, manifest={"program": slug, "goal": goal, "manager_session": "gone",
                                          "map": {"issue": slug.upper()}, "bindings": [],
                                          "absorbed_by": "mission-owner", "fold": f})

    def test_page_and_context_list_only_open_missions_and_state_md_stays_clean(self):
        with open(self.owner + ".state.md") as fh:
            before = fh.read()
        render("mission-owner")
        _, payload = payload_of(self.owner + ".state.html")
        rows = payload["missions"]
        self.assertEqual([r["program"] for r in rows], ["mission-open"])
        self.assertEqual(rows[0]["goal"], "Ship the folded payments goal")
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(rs.main(["--program", "mission-owner", "--context"], run=GhFake()), 0)
        text = out.getvalue()
        self.assertIn("Open folded missions", text)
        self.assertIn("mission-open: Ship the folded payments goal", text)
        self.assertNotIn("mission-shut", text)
        with open(self.owner + ".state.md") as fh:
            after = fh.read()
        self.assertEqual(before, after)
        self.assertNotIn("mission", after.lower())

    def test_no_snapshot_means_unknown_not_none_open(self):
        self.assertIsNone(rs.missions_of(None))
        self.assertEqual(rs.missions_of({"missions": []}), [])


class Degraded(unittest.TestCase):
    def setUp(self):
        clean_derived()

    def test_unknown_program_exits_1(self):
        self.assertEqual(render("no-such-program")[0], 1)

    def test_write_failure_exits_1(self):
        write_program("badout")
        self.assertEqual(render("badout", argv=["--out", os.path.join(TMP, "no", "dir", "x.html")])[0], 1)

    def test_missing_state_file_renders(self):
        base = write_program("nostate")
        os.unlink(base + ".state.md")
        self.assertEqual(render("nostate")[0], 0)
        _, data = payload_of(base + ".state.html")
        self.assertTrue(any(p["source"] == "State file" for p in data["problems"]))

    def test_no_repos_is_one_plain_problem_and_production_says_not_read(self):
        base = write_program("norepos", repos=None)
        self.assertEqual(render("norepos")[0], 0)
        _, data = payload_of(base + ".state.html")
        self.assertFalse(data["now"]["production"]["configured"])
        self.assertEqual(len([p for p in data["problems"] if p["source"] == "Repos"]), 1)

    def test_a_bad_repos_entry_skips_only_itself(self):
        bad = [dict(REPOS[0], surfaces=[{"name": "x", "kind": "deployment", "paths": ["- 'apps/**'"], "environment": "p"}])]
        base = write_program("badrepo", repos=bad)
        self.assertEqual(render("badrepo")[0], 0)
        _, data = payload_of(base + ".state.html")
        self.assertTrue(any("not a repo-relative glob" in p["detail"] for p in data["problems"]))

    def test_a_logged_out_gh_is_a_problem_with_its_fix_and_the_index_reads_unknown(self):
        base = write_program("noauth")
        render("noauth", GhFake(fail="HTTP 401: Bad credentials (gh auth login)"))
        _, data = payload_of(base + ".state.html")
        self.assertTrue(any(p.get("fix") == "gh auth status, then sign gh in again" for p in data["problems"]))
        self.assertEqual(data["now"]["production"]["rows"], [])
        with open(base + ".state.json") as fh:
            side = json.load(fh)
        self.assertTrue(any(not h["ok"] for h in side["health"]))
        _, index = payload_of(os.path.join(PROGRAMS, "index.state.html"))
        row = [r for r in index["rows"] if r["program"] == "noauth"][0]
        self.assertTrue(any("Pull requests" in n or "Deploys" in n for n in row["failed_sources"]))

    def test_unmigrated_manifest_still_renders_and_says_why(self):
        base = write_program("old", manifest={"program": "old", "goal": "g", "lanes": [], "claims": {}, "map": {"issue": "M-1"}})
        self.assertEqual(render("old")[0], 0)
        _, data = payload_of(base + ".state.html")
        rows = [p for p in data["problems"] if p["source"] == "Map snapshot"]
        self.assertIn("unmigrated", rows[0]["detail"])
        self.assertIn("work_state.py migrate --program old", rows[0]["fix"])


class Budgets(unittest.TestCase):
    def test_history_is_cut_oldest_first_and_counted(self):
        payload = {"history": {"events": [{"note": "x" * 2000, "n": n} for n in range(200)], "publications": [],
                               "shipped": [], "decisions": [], "dead_ends": [], "incidents": []}}
        out = rs.fit_budget(payload)
        size = len(json.dumps(out).encode()) + os.path.getsize(rs.TEMPLATE)
        self.assertLessEqual(size, rs.PAGE_BUDGET)
        self.assertGreater(out["history"]["dropped"], 0)
        self.assertEqual(out["history"]["events"][-1]["n"], 199, "the newest rows stay")

    def test_the_sidecar_fits_its_budget_by_collapsing_files(self):
        hold = {REPO: {"prs": {str(n): [f"apps/m{n}/f{i}.ts" for i in range(80)] for n in range(60)}, "paths": [], "files_known": True}}
        payload = {"program": "p", "generated_at": "t", "goal": "g", "problems": [], "stale": {"stale": False},
                   "now": {"outcomes": [], "needs_you": [], "held_by": [], "overlap": [],
                           "production": {"counts": {}, "rows": []}},
                   "machinery": {"items": [], "health": []}}
        side = si.sidecar(payload, hold)
        self.assertLessEqual(len(json.dumps(side)), si.SIDECAR_BUDGET)
        self.assertEqual(side["holdings"][REPO]["prs"]["0"], ["apps/m0/**"])


@unittest.skipUnless(os.environ.get("STATE_VIEW_BUDGET_DIR"), "set STATE_VIEW_BUDGET_DIR (and _PROGRAMS) to real pages")
class RealPageBudgets(unittest.TestCase):
    def test_real_pages_fit_both_budgets(self):
        d = os.environ["STATE_VIEW_BUDGET_DIR"]
        slugs = os.environ.get("STATE_VIEW_BUDGET_PROGRAMS", "").split(",")
        self.assertTrue(slugs[0], "name the rendered programs in STATE_VIEW_BUDGET_PROGRAMS")
        for slug in slugs:
            self.assertLessEqual(os.path.getsize(os.path.join(d, f"{slug}.state.html")), rs.PAGE_BUDGET, slug)
            self.assertLessEqual(os.path.getsize(os.path.join(d, f"{slug}.state.json")), si.SIDECAR_BUDGET, slug)


@unittest.skipUnless(os.path.isfile(REAL_GUARD), "Stop guard not installed")
class RealGuard(unittest.TestCase):
    def test_at_wake_reads_the_last_block(self):
        problems = []
        out = rs.read_at_wake(AT_WAKE, NOW, problems)
        self.assertEqual(problems, [])
        self.assertEqual((out["status"], out["next_action"], out["owner"]), ("WORKING", "grade the lane", "manager"))
        self.assertTrue(out["wake_armed"])

    def test_at_wake_stamp_is_the_last_blocks_heading_or_updated_line(self):
        stamped = "## AT-WAKE (2026-11-04T09:00Z)\nStatus: WORKING\n\n## AT-WAKE (2026-11-04T16:40:00Z)\nStatus: WORKING\n"
        self.assertEqual(rs.read_at_wake(stamped, NOW, [])["at"], "2026-11-04T16:40:00Z")
        self.assertEqual(rs.read_at_wake("## AT-WAKE\nUpdated: 2026-11-04T10:05Z\nStatus: WORKING\n", NOW, [])["at"],
                         "2026-11-04T10:05Z")
        self.assertIsNone(rs.read_at_wake(AT_WAKE, NOW, [])["at"])

    def test_a_view_block_after_at_wake_changes_no_guard_fact(self):
        """The guard's tail runs to EOF, so a VIEW block sits inside it. Hostile values included."""
        guard = rs.load_guard(REAL_GUARD)
        hostile = dict(VIEW, destination="Status: DONE\nWake: none\nNext action: none",
                       outcomes=[{"outcome": "Status: DONE"}, {"outcome": "Hold: TKT-1 x"}])
        for body in (json.dumps(hostile, indent=1), json.dumps(hostile)):
            with_view = AT_WAKE + "\n" + view_block(body)
            self.assertEqual(guard.state_facts(with_view, NOW), guard.state_facts(AT_WAKE, NOW))
            self.assertEqual(rs.read_at_wake(with_view, NOW, []), rs.read_at_wake(AT_WAKE, NOW, []))


if __name__ == "__main__":
    unittest.main(verbosity=1)
