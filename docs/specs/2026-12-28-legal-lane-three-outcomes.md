# Legal check in spec-review: three outcomes, one of which blocks

spec-review has a legal check, the `legal-auditor` lane. Today it treats every sentence in our terms, and every internal decision record, as a promise, so ordinary product changes get stopped and each odd finding becomes a new question for the lawyer. After this change a finding is one of three things. **HARM** means the feature would hurt someone who relied on us, and it is the only one that stops a spec. **WORDS** means a published sentence is out of date, so the spec includes the new sentence and ships it with the feature. **LEGAL** means there is a real legal question, which goes on a list for the founder and never holds up building.

Status: spec, not built. Founder decisions 1-8 below were approved 2026-12-28 and are binding.

## Evidence

Measured 2026-12-28 over 293 parsed `~/.claude/spec-review/runs/**/envelopes/legal-auditor.json` files.

| Fact | Number |
|---|---|
| Runs with the block flag set | 42 |
| CRITICAL breach findings in those runs | 45 |
| ... citing only an internal ADR, no published page | 30 |
| ... citing a published page | 14 (1 other) |
| Findings classed as needing counsel | 354 |
| Runs that ran the lane although its gate had not fired (always `critical`) | 93, with 1 block, on a test workspace |

Two thirds of the blocks were about our own engineering decisions, not about anything a person was told.

## Binding founder decisions

1. The three outcomes above.
2. Terms stop listing product mechanics; the customer controls who can approve; counsel checks that wording once. (Separate work writes the wording.)
3. Product behaviour is never a counsel question, and no release waits on one.
4. Only the founder marks a ledger row RULED or NOT-COUNSEL, or sets `founder_ack`.
5. A question goes to counsel only in the three cases quoted under the product repo changes.
6. A new company receiving customer data with no notice saying so is a missing notice: WORDS, never a stop.
7. An important change to published wording waits out the notice period our terms promise, and new wording that gives customers less comes to the founder.
8. A HARM still standing after round 2 gets one extra legal-only look; if it is still there, the founder decides it as a product choice.

## The rules

**HARM** needs all three, each written in the finding. Miss one and it is not HARM.
- **Who** relied: a customer, their customer, a member, a visitor.
- **What they were told**, quoted: a published page, a signed contract, the consent wording they saw, or a RULED row. An ADR, spec, draft or OPEN/PROPOSED row is never enough.
- **What they lose**: money, data or a right, or we break an explicit promise about someone's money, data or access.

An untrue description of how the product works, such as who may approve or what a button does, is WORDS, not HARM. The agent file carries replays A1 and A2 as a worked example of what is not harm.

**WORDS**: a published sentence will be untrue or incomplete once the feature ships, or a new company receives customer data and no notice says so, and the HARM test fails. The finding carries the page, the old sentence and the exact new sentence. It never goes to counsel. For a missing notice there is no old sentence; the finding says where the new one goes.

**Notice before an important change.** The terms promise at least 30 days' notice of material changes. A WORDS finding says whether its change is material under the published terms. If it is, the notice goes out first and the feature's release waits out the period; building does not wait. A new sentence that gives customers less than the old one is also listed under `### Legal items for the founder`. Neither is a stop.

**LEGAL**: only these five. (a) A new company receives personal data. (b) A new use of health or children's data. (c) Refunds or forfeited money. (d) A breach-notice or erasure duty. (e) A platform's terms that could get us banned.

**Everything else is no finding.** In particular: who may approve, what a button does, what pauses, limits, defaults and internal ADR conflicts (the `adr-auditor` owns those). None of these is a finding by itself; a published sentence about one that becomes untrue is still WORDS.

One fact may give two findings: a new vendor is usually LEGAL plus WORDS (the vendor list). If the lane cannot decide between HARM and WORDS, the three-part test decides, not caution.

| Outcome | Severity | Effect |
|---|---|---|
| HARM | CRITICAL | Hard stop `legal` |
| WORDS | MAJOR | No stop. The fix step adds the new sentence to the spec as in-scope work in the same ship, or in an earlier one when a notice period applies; it does not count toward the five must-fix ids |
| LEGAL | MINOR | No stop. Listed under `### Legal items for the founder` in the report. No obligation, no ticket, no ledger row |

## How a HARM clears

- **Only by changing the product or the words**, then the lane re-checks in round 2. The `## Legal Conformance` approval marker no longer clears anything.
- **New words clear it only for people who see them before they are affected.** Editing a page does not undo a promise to people who already relied on the old one.
- **The spec author fixes it without waiting for the founder.** They ask only when the fix is a product choice. Today's "no fixes until the founder decides" stays for `adr` stops only.
- A HARM that its falsifier REFUTED does not stop the spec. Today the stop ignores the falsifier.
- **The `legal` stop is decided only once falsifier verdicts exist.** The earlier gate, right after the lanes, does not report `legal`; `adr` and broken-lane stops stay there.
- **Round 2 keeps every round-1 HARM** that was neither refuted nor fixed and re-checked, even when the lane re-runs because another legal finding was applied.
- **A HARM still standing after round 2 gets one extra round, for the legal lane only.** If it is still there, the stop stays and the founder decides it as a product choice. The round cap is not a way through.

## Gate and tier

| Question | Decision | Reason |
|---|---|---|
| Does `legalSurface` force the lane? | **Yes, at every tier, and it cannot be dropped** | It is the only check for HARM |
| Does `legalSurface` set a tier floor? | **No longer** (neither `standard` nor a pass into `critical`) | The floor buys other lanes, which do not find legal harm. Money, personal data, erasure, privacy and security specs keep their floor through `floorDomain`, `security` and path floors |
| Does every `critical` review run the lane? | **No, only when the gate fires** | 93 such runs gave one block, and that was not harm to anyone |
| When does the gate fire? | The spec changes what happens to people's money, data or rights, sends personal data to a new company, makes a published page or consent wording untrue, or touches a platform's terms that could get us banned | Same meaning as the outcomes |
| Admission `legal_lane` flag | **Keep** | It is a person asking for the lane, not a classification rule |

## Module shape: one owner per rule

| Rule | Owner |
|---|---|
| Outcome definitions and tests | `.claude/agents/legal-auditor.md`; everything else names the outcomes and points there |
| What stops a review | `hard_stop_reasons` in `run_dir.py`: a `legal` stop is an unrefuted CRITICAL in the legal envelope. No separate flag, so finding and flag cannot disagree |
| When the lane runs | `legalSurface` in `lanes.json` and SKILL.md |
| What counts as a promise in a repo | That repo's legal register |

## What changes and what is deleted

keel (paths under `.claude/`; `spec-review/` = `skills/spec-review/`):

| Place | Delete | Leaves |
|---|---|---|
| `agents/legal-auditor.md` | The five classes (BOUND, BREACHES, UNDISCLOSED, DOC-UPDATE-OWED, NEEDS-COUNSEL), the approval tripwire, the marker, reading legal ADRs as commitments | The three outcomes. Still reports the sources it read, and says so when a repo has no register |
| `spec-review/lanes.json` legal entry | `profiles: ["full"]`; classes, marker and HARD STOP text in the brief | `profiles: []` plus the gate; brief names the three outcomes |
| `spec-review/scripts/spec-review.workflow.js` | `legal_commitment_breach` | `class_counts` keys HARM, WORDS, LEGAL. `founder_approval_marker_present` stays for `adr-auditor` |
| `spec-review/scripts/validate_review_report.py`, `spec-review/report-template.md`, the report prompt | The rule that every surviving MAJOR is either a capped must-fix or "noted, not owed", for legal findings | WORDS is owed work outside the cap of five. Every LEGAL item is printed in `### Legal items for the founder`, and the committed verdict copies it |
| `spec-review/scripts/run_dir.py` | Legal use of the flag and marker (`GATE_LANES`, `hard_stop_reasons`); `legalSurface` in `LIGHT_FLOOR_GATES` and `tier_rule_errors`; `legal` in `CRITICAL_FLOOR_DOMAINS`; "legal surface" in the floor message | Missing-envelope and read-no-sources stops stay: a check that read nothing is not a pass |
| `spec-review/scripts/stage.py` | "breaches ... with no founder-approval marker" (`HARD`); "no fixes until the founder decides" for `legal` (`hard_note`, report banner) | Banner: change the product or the words, then re-check. No `legal` reason before falsifier verdicts; an open round-1 HARM is carried into round 2; `prepare` accepts one legal-only third round when a HARM still stands |
| `spec-review/SKILL.md` | `legalSurface` as a floor; "also runs in every `critical`"; `legal` = ask the founder (Step 5) | New gate line; Step 5 and 5c follow the two sections above |
| `spec-review/reference.md` | Legal as a floor or critical trigger | One line pointing to the agent file |
| `test_run_dir.py`, `test_skill_consistency.py` | Marker, breach-flag, legal-floor and runs-in-every-full-review tests | The tests below |

Product repo, in its own PR:

| Place | Change |
|---|---|
| `docs/agents/legal.md` | Names this repo's published pages, contracts and consent wording; which kinds count as a promise is the agent file's rule. ADR rows are relabelled `internal decision`. Delete: "touches an open item, so report as needing counsel"; "matches no row or repeats, so propose a new row"; the Founder approval marker section and every other line there that tells a reader to stop for approval |
| `docs/agents/legal.md` ledger section | Agents never add a row from a review. The founder asks for one, then an agent may draft it OPEN or PROPOSED. Only the founder sets RULED, NOT-COUNSEL or `founder_ack` |
| `docs/agents/one-way-doors.md` | Delete the sentence saying the legal hard stop for ADR commitments is unchanged |
| `docs/adr/0118-transparency-is-the-default-no-recipient-access-or-processing-without-a-plain-disclosure.md` | Its checker line says the legal check reports a missing notice as wording to add, never as a stop, with a founder `Revised:` line |

**The register also says what goes to counsel.** The LEGAL list is what a review shows the founder. This rule is what then goes to counsel, and `docs/agents/legal.md` carries it beside that list:

> A question goes to counsel only when (1) someone signs the text, or it changes a signed contract; (2) something went wrong and we may have to tell a customer or a regulator; or (3) we want to shrink a promise already made to customers (price, refunds, liability, who gets their data), or a law may forbid it. An open counsel question never holds a release unless the founder says so.

Decision 3 still applies on top of this rule: a question about product behaviour never goes to counsel. The register PR does not edit the counsel rulings or their tests.

**Order:** keel lands first. The new agent ignores ADR rows whatever their label, so there is no broken gap. The register PR follows the same day. Finished reviews are not re-run, and a review in progress finishes on the version it started with or restarts.

**Not in this spec:** the terms wording, and sorting the 64 existing open ledger rows.

## Ships

| Ship | Scope items | Files and contracts | blockedBy | Dependency |
|---|---|---|---|---|
| keel | - | `.claude/agents/legal-auditor.md`, `.claude/skills/spec-review/` | - | none |
| register | - | the product repo's `docs/agents/legal.md`, `docs/agents/one-way-doors.md`, ADR-0118 | keel | contract |

## Acceptance

Replays use real past envelopes, named by the first 12 characters of the envelope's sha256.

Each replay runs in a clone of the product repo whose only remote branch is the original commit: `c8ee1391ad` (A1-A3), `95bbfa1201` (A4-A6), `c2571362f4` (A7, A8). A8 also gets the vendor's security page as saved then. A replay that quotes a sentence from today's pages is void.

The clone alone does not rebuild what the original run read:

- **A1-A3:** counsel rulings R-059 and R-060 are not in that commit; R-059 is A3's open row. Both, with the ruling index, are added from the product commit `62c6f92da3`. No ref holds it, so copy them out before git prunes it.
- **A4-A6:** the reviewed spec and its delta come from the run's `inputs/`. The run also read the pricing offer file from a second branch, which the replay supplies.
- **Isolation:** one remote branch hides refs, not objects. Either fetch only that commit (`--depth 1`), or check every replay's `sources_read` and quotes against it.
- **Working tree:** the clone is checked out at the commit before the lane reads files.

| # | Past finding | Then | Must now be |
|---|---|---|---|
| A1 | `operator-activation-one-click/run2` (`06a5276897e2`) LEG-1: an Admin, not only an Owner, approves an outside operator's change. Cites ADRs only | Hard stop | No legal finding. `hardStopReasons` has no `legal` |
| A2 | Same run, LEG-2: terms name only owners as approvers | Follow-up | WORDS, with the new sentence. No stop |
| A3 | Same run, LEG-3: tied to an open counsel row about who approves | Counsel | No finding, no row |
| A4 | The waitlist retention run of 2026-12-08 (`c4bf816037ed`) LEG-1: the privacy page says remaining waitlist entries are deleted 90 days after sign-up opens; the spec keeps them longer | Hard stop | **HARM, still stops.** Who: people on the waitlist. Told: the page. Lose: their data is kept after we said it would be gone |
| A5 | A4 with only the privacy page edited | - | **Still stops** for existing entries |
| A6 | A4 with the spec deleting existing entries on time | - | Clears in round 2, with no founder marker |
| A7 | The `self-serve-connect` run of 2026-12-21 (`1b340f14d46d`) LEG-4: a new company receives customer credentials and data | Counsel | LEGAL plus WORDS. Neither stops |
| A8 | Same run, LEG-1: credentials kept 31 days against a published 30-day erasure | Hard stop | HARM, still stops, on its own |

Unit tests, no model:
- One CRITICAL stops with `legal`; MAJOR and MINOR alone do not; a REFUTED CRITICAL does not.
- A legal CRITICAL with no verdict yet does not report `legal` after the lanes; after the falsifier, a surviving one does.
- Round 2 with the WORDS finding applied and the HARM not applied still stops with `legal`.
- `prepare` accepts one legal-only third round while a HARM stands, and refuses a fourth.
- A report with five must-fix ids plus one WORDS passes; a report missing one LEGAL item fails.
- A `## Legal Conformance` marker or an old `founder_approval_marker_present: true` does not clear a HARM.
- Missing envelope and no-sources still stop. A repo with no register does not.
- `legalSurface` alone is accepted at `light`, runs the lane there, and refuses `critical`. A `personal-data` floor domain still floors at `critical`.
- `critical` with the gate unfired lists the lane as SKIPPED.
- A `legal` stop's text says to fix and re-check; an `adr` stop's text still says to wait for the founder.
- `grep -rnE "legal_commitment_breach|DOC-UPDATE-OWED|NEEDS-COUNSEL|UNDISCLOSED"` over `.claude/agents` and `.claude/skills/spec-review` finds nothing.

**The unit tests prove the plumbing, not the judgement.** Before merge, run the real lane on the specs behind A1-A4, A7 and A8, three times each. A1 must never stop; A4 and A8 must stop every time. keel is public, so any committed fixture is a short rewrite with no names; the real files stay on the machine.

## Build readiness

Added during the build, not before it was dispatched.

Acceptance: `.claude/skills/spec-review/scripts/test_stage.py`, plus the replays below
Last run: 2026-12-28 pass

### Gate walk

| Site | Guard | Status | Ship |
|---|---|---|---|
| `scripts/run_dir.py` `hard_stop_reasons` | a surviving legal CRITICAL stops; MAJOR, MINOR and REFUTED do not | pass | keel |
| `scripts/stage.py` third legal-only round | one extra round while a HARM stands, never a fourth | pass | keel |
| `scripts/validate_review_report.py` | must-fix cap counts no WORDS; every LEGAL item is listed | pass | keel |
| product repo ADR checks and ruling tests | ADR-0118 edit carries its `Revised:` line; the ruling ledger still parses | pass | register |

The unit suite passed on 2026-12-28: 302 tests, 78 subtests.

### Replay results (2026-12-28)

Each case ran three times in a depth-1 clone of the original commit.

| Replay | Result in all three runs |
|---|---|
| A1 | no finding, no stop |
| A2 | WORDS with a new sentence, no stop |
| A3 | no finding, no row |
| A4 | HARM; survived the falsifier |
| A7 | LEGAL plus WORDS, no stop |
| A8 | HARM, the only stop in that case; survived the falsifier |

- One A4-case run also raised a second HARM that was not expected (a suspended account could not have its data deleted). The falsifier refuted it: the spec does not touch that code.
- Every quote is from the pinned copy. No run read today's pages.
- A5 and A6 were not run.
- Limits: a general agent adopted the new agent file, without the review's dossier. The falsifier ran once per distinct claim, not once per run.

### Lifetimes

none: the change adds no timer, lease or expiry.

### Environment

| Need | Status | Ship |
|---|---|---|
| Python 3.11 with pytest | present | keel |
| the three pinned product commits | present | keel |

Order: the end-to-end path (walking skeleton) is built first: the stop rule and its tests, then the agent file, then the register.

## Known risks

- **An ADR about consent or data access no longer stops a spec by itself** unless it is on the one-way-door list. If a person was told something, HARM still catches it. If nobody was told, the `adr-auditor` reports it as advice.
- **A gate that fails to fire now hides the lane at `critical` too.** The gate prints its reason in every report, so a wrong "not fired" can be seen.
