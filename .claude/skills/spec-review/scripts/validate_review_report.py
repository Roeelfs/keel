#!/usr/bin/env python3
"""SR1/SR4: validate a spec-review `.review.md` report against the pipeline's
hard rules (report-template.md + SKILL.md Step 5c), including the follow-on
dispositions, unknowns and founder-decisions tables.

Usage:
    python3 validate_review_report.py [--final] <review-report.md>

Exit 0 on pass, 1 on any failure. Prints one line per failure plus a
per-lane verdict-count summary.
"""
import re
import sys

VERDICT_WORDS = ("REFUTED", "SURVIVES", "DOWNGRADED", "UNFALSIFIED")
VERDICT_RE = re.compile(r"\b(?:" + "|".join(VERDICT_WORDS) + r")\b", re.IGNORECASE)

# The ONE canonical falsifier-wave line format (report-template.md + SKILL.md Step 5c):
#   ### Falsifier wave: <N> dispatched over <M> CRITICAL/MAJOR — <R> REFUTED, <S> SURVIVES.
# Tolerates optional `#`/`**` wrapping and a short parenthetical aside before
# the dash (e.g. "(+2 factual splits)"), and either an em-dash or a hyphen.
FALSIFIER_LINE_RE = re.compile(
    r"falsifier wave:\**\s*"
    r"(?P<n>\d+)\s+dispatched\s+over\s+"
    r"(?P<m>\d+)\s+critical/major"
    r"(?:\s*\([^)\n]{0,80}\))?"
    r"\s*[—-]\s*"
    r"(?P<r>\d+)\s+refuted,\s*"
    r"(?P<s>\d+)\s+survives\b",
    re.IGNORECASE,
)

# Family ID tables: `| EC-3 | ... | CRITICAL | ... |` (any column order/count;
# severity is whatever cell is an exact CRITICAL/MAJOR/MINOR token).
TABLE_ROW_ID_RE = re.compile(r"\b(EC|Sec|Obs|LE)-(\d+)\b")
# F-N numbered-list style: "1. [F-3] [CRITICAL] <issue>"
F_ID_LIST_RE = re.compile(r"\[F-(\d+)\]\s*\[(CRITICAL|MAJOR|MINOR)\]", re.IGNORECASE)

SEVERITY_CELL_RE = re.compile(r"^(CRITICAL|MAJOR|MINOR)$", re.IGNORECASE)


def find_critical_major_ids(text):
    """Return {family_id_string: severity} for every EC-/Sec-/Obs-/LE-/F- row
    that carries an exact CRITICAL or MAJOR severity somewhere in its row. A Changes Applied row is no
    finding: it pairs an earlier round's severity with this round's ids."""
    out = {}
    changes = section_block(text, "Changes Applied")

    for line in (text.replace(changes, "\n", 1) if changes else text).splitlines():
        if not line.strip().startswith("|"):
            continue
        ids_in_row = TABLE_ROW_ID_RE.findall(line)
        if not ids_in_row:
            continue
        cells = [c.strip().strip("*").strip("`") for c in line.strip().strip("|").split("|")]
        severities = [c.upper() for c in cells if SEVERITY_CELL_RE.match(c)]
        if not severities:
            continue
        # A row may report more than one severity token only in the template
        # placeholder ("CRITICAL / MAJOR / MINOR"); a real filled row has one.
        sev = severities[0]
        if sev not in ("CRITICAL", "MAJOR"):
            continue
        for family, num in ids_in_row:
            out[f"{family}-{num}"] = sev

    for m in F_ID_LIST_RE.finditer(text):
        sev = m.group(2).upper()
        if sev in ("CRITICAL", "MAJOR"):
            out[f"F-{m.group(1)}"] = sev

    return out


def id_has_verdict_elsewhere(report_id, text):
    """True if `report_id` co-occurs with a verdict word on some line."""
    escaped = re.escape(report_id)
    id_re = re.compile(r"\b" + escaped + r"\b")
    for line in text.splitlines():
        if id_re.search(line) and VERDICT_RE.search(line):
            return True
    return False


CARRIED_ID_RE = re.compile(r"\b(?:EC|Sec|Obs|LE|F)-\d+\b")
EMPTY_CELLS = ("", "-", "—", "tbd", "todo", "none", "n/a", "na", "owed", "proof owed", "?")
DATE_RE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
DRIVE, BAKE = "PRE-MERGE DRIVE", "POST-DEPLOY BAKE"


def section_block(text, title):
    """The body of the '#… <title>' section, or None."""
    m = re.search(r"^#+\s*" + re.escape(title) + r"\s*$", text, re.MULTILINE | re.IGNORECASE)
    if not m:
        return None
    start = m.end()
    next_heading = re.search(r"^#+\s+\S", text[start:], re.MULTILINE)
    return text[start : start + next_heading.start()] if next_heading else text[start:]


LEGAL_TITLE = "Legal items for the founder"
LEGAL_ID_RE = re.compile(r"\bLEG-\w+")


def words_row(row):
    """A carried row for a legal WORDS finding (.claude/agents/legal-auditor.md): owed, outside the must-fix cap."""
    return len(row) > 1 and row[1].startswith("WORDS:") and LEGAL_ID_RE.search(" | ".join(row)) is not None


def row_ids(row):
    text = " | ".join(row)
    return CARRIED_ID_RE.findall(text) + LEGAL_ID_RE.findall(text)


def carried_block(text):
    """The body of the '## Carried obligations' section, or None."""
    return section_block(text, "Carried obligations")


def carried_rows(body):
    """(header cells, data rows as cell lists) of the first table in a section body."""
    lines = [l.strip() for l in body.splitlines() if l.strip().startswith("|")]
    cells = [[c.strip().strip("*`").strip() for c in l.strip("|").split("|")] for l in lines]
    rows = [c for c in cells if not all(re.fullmatch(r":?-{3,}:?", x) for x in c if x)]
    return (rows[0], rows[1:]) if rows else ([], [])


def carried_errors(text, surviving_ids, noted_ids):
    """P1/P3: every surviving CRITICAL/MAJOR id sits in a carried row with a named proof; a drive, bake or
    owed proof names an owner and a close-by date; a critical-tier report carries both boundary rows.
    S1: at standard/critical each row is Scope NOW; a NOW finding row needs a Repro; a NOW proof never defers.
    D7 (founder 2026-12-20): at most MUST_FIX_CAP DISTINCT finding ids across the must-fix rows at every tier
    (a WORDS row is owed but is no must-fix); a 6th+ passes only with a `Founder override: <reason>` line, which the committed verdict carries."""
    critical = re.search(r"\(tier critical\)", text, re.IGNORECASE) is not None
    rt = re.search(r"\(tier standard\)[^\n]*?runtime path:\s*([^\n;—]+)", text, re.IGNORECASE)
    standard_runtime = rt is not None and rt.group(1).strip().strip("`<>").lower() not in ("", "none", "n/a")
    if not surviving_ids and not critical and not standard_runtime and carried_block(text) is None:
        return []
    body = carried_block(text)
    if body is None:
        what = f"SURVIVING CRITICAL/MAJOR finding(s) present ({', '.join(surviving_ids)})" if surviving_ids else "tier critical or a standard-tier runtime path"
        return [f"{what} but no '## Carried obligations' section exists."]
    header, rows = carried_rows(body)
    col = {name: next((i for i, h in enumerate(header) if name in h.lower()), None) for name in ("proof", "owner", "close-by", "scope", "repro")}
    if col["proof"] is None:
        return ["'## Carried obligations' needs a table with a Proof column (| ID | Obligation | Scope | Proof | Repro | Owner | Close-by |)."]
    cell = lambda r, k: r[col[k]] if col[k] is not None and col[k] < len(r) else ""
    errors = []
    scoped = col["scope"] is not None
    if full_tier(text) and rows and (not scoped or col["repro"] is None):
        errors.append("tier standard/critical: '## Carried obligations' needs Scope (NOW) and Repro columns "
                      "(| ID | Obligation | Scope | Proof | Repro | Owner | Close-by |)")
    listed, must_fix = set(), set()
    for r in rows:
        if scoped:
            errors += scope_errors(r, cell)
        row_text = " | ".join(r)
        listed |= set(CARRIED_ID_RE.findall(row_text))
        must_fix |= set() if words_row(r) else set(CARRIED_ID_RE.findall(row_text))
        proof = cell(r, "proof")
        if proof.lower() in EMPTY_CELLS:
            errors.append(f"carried row '{r[0]}' has no named proof (test, probe, drive or bake): {proof!r}")
        if proof.lower().startswith("follow-up"):
            errors.append(f"carried row '{r[0]}' uses follow-up proof; cite proof of the spec fix or move the item to Noted, not owed")
        boundary = DRIVE in row_text.upper() or BAKE in row_text.upper() or "owed" in proof.lower()
        if boundary and (cell(r, "owner").lower() in EMPTY_CELLS or not DATE_RE.search(cell(r, "close-by"))):
            errors.append(f"carried row '{r[0]}' is a drive, bake or owed proof without an owner and a close-by date (YYYY-MM-DD)")
    if len(must_fix) > MUST_FIX_CAP and not FOUNDER_OVERRIDE_RE.search(text):
        errors.append(f"'## Carried obligations' carries {len(must_fix)} distinct must-fix finding ids, over the cap of {MUST_FIX_CAP}: "
                      "keep only items that block the acceptance path or break a one-way-door rule (the rest go to Noted, not owed), "
                      "or add a 'Founder override: <reason>' line")
    if overlap := sorted(listed & noted_ids):
        errors.append("Noted, not owed items cannot be carried obligations: " + ", ".join(overlap))
    missing = [i for i in surviving_ids if i not in listed]
    if missing:
        errors.append("'## Carried obligations' is missing: " + ", ".join(missing) + " (each owed CRITICAL/MAJOR id needs a table row).")
    if critical:
        for need in (DRIVE, BAKE):
            if not any(need in " | ".join(r).upper() for r in rows):
                errors.append(f"tier critical: '## Carried obligations' needs a '{need}' row with owner and close-by date")
    if standard_runtime and not any(DRIVE in " | ".join(r).upper() for r in rows):
        errors.append(f"tier standard with a runtime path: '## Carried obligations' needs a '{DRIVE}' row with owner and close-by date")
    return errors


TIER_RE = re.compile(r"\(tier (critical|standard|light|hotfix)\)", re.IGNORECASE)
MUST_FIX_CAP = 5
FOUNDER_OVERRIDE_RE = re.compile(r"^[ \t>*_-]*Founder override:\**[ \t]*\S.*$", re.MULTILINE)
ANCHOR_RE = re.compile(r"(?:[\w.-]+/)*[\w.-]+\.\w+:\d+")
REPRO_ACTION_RE = re.compile(r"`[^`]+`|\b(?:test|probe)\b", re.IGNORECASE)
DEFERRAL_RE = re.compile(r"at bake|during bake|post-deploy will confirm|verify in prod|confirm live", re.IGNORECASE)


def tier_of(text):
    m = TIER_RE.search(text)
    return m.group(1).lower() if m else None


def full_tier(text):
    """Standard and critical reports carry the done scenario and the Scope/Repro columns."""
    return tier_of(text) in ("standard", "critical")


def scope_errors(r, cell):
    """S1/S5: one carried row's Scope, Repro and deferral rules."""
    row_text = " | ".join(r)
    if DRIVE in row_text.upper() or BAKE in row_text.upper():
        return []
    scope = cell(r, "scope").strip().upper()
    ids = CARRIED_ID_RE.findall(row_text)
    if scope != "NOW":
        return [f"carried row '{r[0]}' needs Scope NOW, got {cell(r, 'scope')!r}"]
    errors = []
    repro = cell(r, "repro")
    rule = re.match(r"^in-force rule:\s*\S", repro, re.IGNORECASE)
    if ids and not words_row(r) and not (ANCHOR_RE.search(repro) and (rule or REPRO_ACTION_RE.search(repro))):
        errors.append(f"carried row '{r[0]}' is NOW with no Repro: cite a file:line plus a failing acceptance "
                      f"probe/test or an in-force rule and its conflict; got {repro!r}")
    for name in ("proof", "repro"):
        hit = DEFERRAL_RE.search(cell(r, name))
        if hit:
            errors.append(f"carried row '{r[0]}' defers its {name} ({hit.group(0)!r}): probe it before build "
                          "(an Unknowns row), never at the bake")
    return errors


DONE_RE = re.compile(r"^#+\s*Done scenario:\s*(\S.*)$", re.MULTILINE | re.IGNORECASE)
CUT_LINE_RE = re.compile(r"^[-*]\s+(?P<item>.+?)\s*(?:->|→)\s*(?P<target>\S.*)$")
TRACKER_ID_RE = re.compile(r"\b[A-Z][A-Z0-9]*-\d+\b")


def done_errors(text):
    """S2: a standard/critical report carries its done scenario verbatim from the Why block."""
    if full_tier(text) and not DONE_RE.search(text):
        return ["tier standard/critical: the header needs '### Done scenario: <command or test path> on <env/fixture> -> <terminal state>'"]
    return []


CUT_TITLE = "Cut from this spec"


def cut_errors(text):
    """D3: every report proposes scope to remove from the spec, and where each cut item goes."""
    body = section_block(text, CUT_TITLE)
    if body is None:
        return [f"no '### {CUT_TITLE}' section (mandatory at every tier: scope this spec should remove)"]
    lines = [l.strip() for l in body.splitlines() if re.match(r"^\s*[-*]\s+\S", l)]
    if not lines:
        return [f"'### {CUT_TITLE}' has no lines: write '- <item to cut> -> <tracker id | dropped>'"]
    errors = []
    for line in lines:
        m = CUT_LINE_RE.match(line)
        target = m.group("target").strip().strip("`*") if m else ""
        if not (TRACKER_ID_RE.search(target) or target.lower().startswith("dropped")):
            errors.append(f"cut line {line!r} needs '-> <tracker id | dropped>'")
    return errors


ROUND_RE = re.compile(r"^#+\s*Review round:\s*(\d+)", re.MULTILINE | re.IGNORECASE)
DELTA_RE = re.compile(r"^#+\s*Spec delta:\s*\+(?P<a>\d+)\s*/\s*-(?P<d>\d+)\s+lines?,\s*(?P<n>\d+)\s+NOW items?\s+added(?P<rest>.*)$",
                      re.MULTILINE | re.IGNORECASE)


def delta_errors(text):
    """S4: a re-review states how the spec moved; growth with no NOW item is scope-growth, a founder decision."""
    m = ROUND_RE.search(text)
    if not m or int(m.group(1)) < 2:
        return []
    d = DELTA_RE.search(text)
    if not d:
        return [f"review round {m.group(1)}: the header needs '### Spec delta: +A/-D lines, N NOW items added'"]
    a, dl, n = int(d.group("a")), int(d.group("d")), int(d.group("n"))
    if a > 2 * dl and n == 0:
        errors = [] if "scope-growth" in d.group("rest").lower() else [
            f"spec delta +{a}/-{dl} with no NOW item added: the line must say 'scope-growth'"]
        owed = section_block(text, "Founder decisions owed") or ""
        if "scope-growth" not in owed.lower():
            errors.append("scope-growth: list it as a '### Founder decisions owed' row (keep or cut the growth)")
        return errors
    return []


PRIMITIVE_LANE_RE = re.compile(r"^\|\s*primitive-reuse-auditor\s*\|\s*(?:run|carried forward)", re.MULTILINE | re.IGNORECASE)
PRIMITIVE_VERDICTS = ("REUSE", "EXTEND", "NEW")


def primitive_map_errors(text):
    """S7: where the primitive-reuse lane ran, the report carries its map; NEW needs a reason, REUSE/EXTEND an anchor."""
    if not PRIMITIVE_LANE_RE.search(text):
        return []
    body = section_block(text, "Primitive map")
    if body is None:
        return ["primitive-reuse-auditor ran but no '### Primitive map' section exists"]
    rows, col = table(body, "capability", "primitive", "verdict", "reason")
    if col["verdict"] is None or col["primitive"] is None:
        return ["'### Primitive map' needs | Capability | Existing primitive (file:line) | Verdict | Reason if NEW |"]
    if not rows:
        return ["'### Primitive map' has no rows"]
    errors = []
    for r in rows:
        verdict = cell_of(r, col, "verdict").strip().upper()
        if verdict not in PRIMITIVE_VERDICTS:
            errors.append(f"primitive map row '{r[0]}' needs a verdict of REUSE/EXTEND/NEW, got {verdict!r}")
        elif verdict == "NEW" and cell_of(r, col, "reason").lower() in EMPTY_CELLS:
            errors.append(f"primitive map row '{r[0]}' is NEW with no reason no existing primitive can express it")
        elif verdict != "NEW" and not ANCHOR_RE.search(cell_of(r, col, "primitive")):
            errors.append(f"primitive map row '{r[0]}' is {verdict} with no file:line for the existing primitive")
    return errors


DISPOSITIONS = ("IN", "PROBE", "NOTED")
NO_CANDIDATES_RE = re.compile(r"\bno candidates\b", re.IGNORECASE)


def table(body, *names):
    """(rows, column index per name or None) of the first table in a section body."""
    header, rows = carried_rows(body)
    return rows, {n: next((i for i, h in enumerate(header) if n in h.lower()), None) for n in names}


def cell_of(row, col, name):
    i = col[name]
    return row[i] if i is not None and i < len(row) else ""


def follow_on_required(text):
    """F1: completeness-reviewer runs (and owns the census) at standard and critical, and at light with a
    runtime path, so those reports carry the dispositions table."""
    if re.search(r"\(tier (?:standard|critical)\)", text, re.IGNORECASE):
        return True
    rt = re.search(r"\(tier light\)[^\n]*?runtime path:\s*([^\n;—]+)", text, re.IGNORECASE)
    return rt is not None and rt.group(1).strip().strip("`<>").lower() not in ("", "none", "n/a")


def follow_on_errors(text, final=False):
    """Check that each candidate has evidence and a disposition; PROBE requires a named Unknowns row."""
    body = section_block(text, "Follow-on dispositions")
    if body is None:
        return (["tier runs the follow-on census but no '### Follow-on dispositions' section exists."]
                if follow_on_required(text) else []), False
    rows, col = table(body, "candidate", "evidence", "disposition")
    if col["disposition"] is None:
        return ["'### Follow-on dispositions' needs a table with a Disposition column "
                "(| # | Candidate | Class | Evidence | Disposition |)."], False
    if not rows and not NO_CANDIDATES_RE.search(body):
        return ["'### Follow-on dispositions' has no rows; write 'no candidates: <classes checked>' as the receipt."], False
    errors, has_probe = [], False
    for r in rows:
        name = cell_of(r, col, "candidate") or r[0]
        lead = re.match(r"[A-Za-z-]+", cell_of(r, col, "disposition").strip())
        disp = lead.group(0).upper() if lead else ""
        if disp not in DISPOSITIONS:
            errors.append(f"follow-on row '{name}' needs one disposition of {'/'.join(DISPOSITIONS)}, got {cell_of(r, col, 'disposition')!r}")
            continue
        has_probe |= disp == "PROBE"
        if cell_of(r, col, "evidence").lower() in EMPTY_CELLS:
            errors.append(f"follow-on row '{name}' cites no evidence (spec line, file:line, PR or ledger row); drop it or cite one")
    return errors, has_probe


PROBE_CAP = 3
PROBE_CAP_OVERRIDE_RE = re.compile(r"probe cap override:\s*\S", re.IGNORECASE)


def unknowns_errors(text, has_probe):
    """F3: each unknown names a runnable probe (command, target, expected), a time-box and what ship it blocks;
    at most PROBE_CAP probes per spec unless the section states `probe cap override: <reason>`."""
    body = section_block(text, "Unknowns")
    if body is None:
        return ["a follow-on row is PROBE but no '### Unknowns' section exists."] if has_probe else []
    rows, col = table(body, "claim", "probe", "time-box", "blocks")
    missing = [n for n in ("claim", "probe", "time-box", "blocks") if col[n] is None]
    if missing:
        return ["'### Unknowns' needs columns | U-ID | Claim | Why unproven | Probe | Time-box | Blocks ship | (missing: "
                + ", ".join(missing) + ")."]
    if has_probe and not rows:
        return ["a follow-on row is PROBE but '### Unknowns' has no rows."]
    errors = []
    if len(rows) > PROBE_CAP and not PROBE_CAP_OVERRIDE_RE.search(body):
        errors.append(f"'### Unknowns' has {len(rows)} probes, over the cap of {PROBE_CAP}: merge probes on one seam, "
                      "or state 'probe cap override: <reason>' under the table")
    for r in rows:
        for n in ("probe", "time-box", "blocks"):
            if cell_of(r, col, n).lower() in EMPTY_CELLS:
                errors.append(f"unknown '{r[0]}' has an empty {n} cell")
    return errors


ABOUT_TITLE = "What this spec is about"
ABOUT_LINES = ("What it is", "Who it is for", "What changes when built")


def plain_error(value):
    """Why `value` does not explain anything to a reader who has never seen the spec, or None (founder 2026-12-22)."""
    value = value.strip().strip("*").strip()
    if value.lower() in EMPTY_CELLS or re.fullmatch(r"<[^>]*>", value):
        return "is empty"
    names = [m.group(0) for rx in (CARRIED_ID_RE, TRACKER_ID_RE, ANCHOR_RE, re.compile(r"`[^`]+`")) for m in rx.finditer(value)]
    return f"names {', '.join(dict.fromkeys(names))}: say it without ids, paths or code names" if names else None


def about_errors(text):
    """The report opens by explaining the spec in plain language: what it is, for whom, what changes when built."""
    body = section_block(text, ABOUT_TITLE)
    if body is None:
        return [f"no '### {ABOUT_TITLE}' section (mandatory at every tier, first in the report)"]
    errors = []
    headings = [h.strip() for h in re.findall(r"^#+[ \t]*(\S.*)$", text, re.MULTILINE)]
    if headings[0].lower().startswith("spec review"):
        headings = headings[1:]
    if headings[0].lower() != ABOUT_TITLE.lower():
        errors.append(f"the report must open with '### {ABOUT_TITLE}', not '{headings[0]}'")
    for label in ABOUT_LINES:
        m = re.search(r"^[-* \t]*" + re.escape(label) + r":\**[ \t]*(.*)$", body, re.MULTILINE | re.IGNORECASE)
        why = plain_error(m.group(1)) if m else "is missing"
        if why:
            errors.append(f"'### {ABOUT_TITLE}': the '- {label}: ' line {why}")
    return errors


def decisions_errors(text):
    """F7: every founder decision owed is explained in plain words and carries a recommended answer, so one
    grill round settles it without the founder reading the spec."""
    body = section_block(text, "Founder decisions owed")
    if body is None:
        return []
    rows, col = table(body, "decision", "in plain words", "recommended")
    if col["recommended"] is None or col["in plain words"] is None:
        return ["'### Founder decisions owed' needs 'In plain words' and 'Recommended answer' columns "
                "(| D-ID | Decision | In plain words | Recommended answer | Blocks |)."]
    errors = [f"founder decision '{r[0]}' has no recommended answer" for r in rows
              if cell_of(r, col, "recommended").lower() in EMPTY_CELLS]
    whys = [(r[0], plain_error(cell_of(r, col, "in plain words"))) for r in rows]
    return errors + [f"founder decision '{rid}': the In plain words cell {why}" for rid, why in whys if why]


VERDICT_TARGET_BYTES = 2048
VERDICT_HEADERS = re.compile(r"^###\s*(?:Spec|Done scenario|Review round|Spec delta|Profile|Falsifier wave|Frontier Verdict):.*$",
                             re.MULTILINE | re.IGNORECASE)
VERDICT_SECTIONS = ("Carried obligations", LEGAL_TITLE, "Noted, not owed", CUT_TITLE, "Founder decisions owed", "Unknowns", "Follow-on dispositions")


def verdict(text, full_report):
    """D3: the short verdict committed beside the spec (target <= VERDICT_TARGET_BYTES). The full lane output
    stays in the archived run dir, named by `full_report`."""
    overrides = [l.strip() for l in FOUNDER_OVERRIDE_RE.findall(text)]
    about = (section_block(text, ABOUT_TITLE) or "").strip()
    out = ["## Spec Review — Verdict", "", f"### {ABOUT_TITLE}", about, ""] + VERDICT_HEADERS.findall(text) + overrides + [f"### Full report: {full_report}", ""]
    for title in VERDICT_SECTIONS:
        body = section_block(text, title)
        if body is not None and body.strip():
            out += [f"### {title}", body.strip(), ""]
    return "\n".join(out) + "\n"


def validate(text, final=False):
    """Return (ok: bool, failures: list[str], summary_lines: list[str])."""
    failures = []
    summary = []

    m = FALSIFIER_LINE_RE.search(text)
    if not m:
        failures.append(
            "Missing/malformed canonical falsifier-wave line: expected "
            "'### Falsifier wave: <N> dispatched over <M> CRITICAL/MAJOR — "
            "<R> REFUTED, <S> SURVIVES.'"
        )
        n = m_val = None
    else:
        n, m_val = int(m.group("n")), int(m.group("m"))
        # A falsifier cap of 0, or a wave that owed no unit, is declared on the line itself; check-report verifies
        # it against the plan and the merged units.
        if n == 0 and m_val > 0 and not any(aside in m.group(0) for aside in ("(falsifiers_max 0)", "(0 owed)")):
            failures.append(
                f"Falsifier wave dispatched N=0 while M={m_val} CRITICAL/MAJOR "
                "findings exist -- the wave was skipped (the synthesize stage "
                "must run it before the report is written)."
            )

    ids = find_critical_major_ids(text)
    by_family = {}
    for rid, sev in ids.items():
        family = rid.split("-", 1)[0]
        by_family.setdefault(family, []).append((rid, sev))

    missing_verdict = []
    for rid in sorted(ids):
        if not id_has_verdict_elsewhere(rid, text):
            missing_verdict.append(rid)
    if missing_verdict:
        failures.append(
            "CRITICAL/MAJOR finding(s) with no verdict (REFUTED/SURVIVES/DOWNGRADED/UNFALSIFIED) "
            "anywhere in the report: " + ", ".join(missing_verdict)
        )

    noted = section_block(text, "Noted, not owed") or ""
    noted_ids = set(CARRIED_ID_RE.findall(noted))
    surviving_ids = sorted(
        rid
        for rid in ids
        if rid not in noted_ids and id_has_verdict_elsewhere(rid, text)
        and not _id_verdict_is(rid, text, ("REFUTED",))
    )
    failures += carried_errors(text, surviving_ids, noted_ids)
    failures += about_errors(text) + done_errors(text) + cut_errors(text) + delta_errors(text) + primitive_map_errors(text)

    # F1/F3/F7: follow-on dispositions, unknowns with probes, founder decisions with a recommended answer.
    fo_errors, has_probe = follow_on_errors(text, final)
    failures += fo_errors + unknowns_errors(text, has_probe) + decisions_errors(text)

    for family in ("EC", "Sec", "Obs", "LE", "F"):
        rows = by_family.get(family, [])
        total = len(rows)
        with_verdict = sum(1 for rid, _ in rows if rid not in missing_verdict)
        summary.append(f"  {family}-N: {total} CRITICAL/MAJOR, {with_verdict} with a verdict")

    return (len(failures) == 0), failures, summary


def _id_verdict_is(report_id, text, words):
    escaped = re.escape(report_id)
    id_re = re.compile(r"\b" + escaped + r"\b")
    words_re = re.compile(r"\b(?:" + "|".join(words) + r")\b", re.IGNORECASE)
    for line in text.splitlines():
        if id_re.search(line) and words_re.search(line):
            return True
    return False


def main(argv):
    final = "--final" in argv[1:]
    args = [a for a in argv[1:] if a != "--final"]
    if len(args) != 1:
        print("usage: validate_review_report.py [--final] <review-report.md>", file=sys.stderr)
        return 1
    path = args[0]
    try:
        text = open(path, encoding="utf-8").read()
    except OSError as e:
        print(f"FAIL: cannot read {path}: {e}")
        return 1

    ok, failures, summary = validate(text, final)
    if final and len(text.encode()) > VERDICT_TARGET_BYTES:
        print(f"WARN: {len(text.encode())} bytes, over the {VERDICT_TARGET_BYTES}-byte verdict target: cut prose, keep the full report in the run dir")

    print(f"Report: {path}")
    print("Per-lane verdict counts:")
    print("\n".join(summary))
    if ok:
        print("PASS")
        return 0
    print("FAIL")
    for f in failures:
        print(f"  - {f}")
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
