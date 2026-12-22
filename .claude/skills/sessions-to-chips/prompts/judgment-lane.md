# Judgment lane: bounded `opus` escalation

A fresh native `opus` lane for **judgment**: architecture, security, hard RCA, grilling, adversarial
falsification, final adjudication, "is this reasoning actually sound?". It does not earn its cost on
synthesis, summarizing, mining, or execution; those stay on Sonnet or Haiku.

## The shape that makes it affordable

**One question · fresh context · one document · stop.**

A judgment lane is a *lane*, never a root. `model-routing.md` rule 7 says this; the cost formula says why.
Cost is `turns × context_size × model_weight`. A root maximizes the first two terms, so putting the
heaviest model on one multiplies the worst case, while a fresh bounded lane pays the weight exactly
once, on the turn where judgment happens. Roots are few but heavy: measured 2026-08-21, one session
spawned 30 subagent threads and another produced 81 rollout files, against a median root of 1.

So the rule is not "use Opus sparingly." It is **use it freely in this shape, never in the other
one.**

## When Opus, when a cheaper tier

| The ask | Tier | Why |
|---|---|---|
| "Is this design sound? Attack it." | **Opus** | adversarial judgment is the frontier's edge |
| "Grill this plan / find what I'm missing" | **Opus** | the value is in what a weaker model fails to notice |
| "Investigate why X — competing hypotheses" | **Opus** | hypothesis discrimination, not retrieval |
| "Falsify this finding" | **Opus** | the falsifier wave is the canonical judgment use |
| "Security / irreversible-architecture judgment" | **Opus** | irreversible or a trust boundary; never a cheaper fallback |
| "Summarize these N documents" | Sonnet | synthesis, not judgment |
| "Research how library X's API works" | Sonnet | retrieval; the answer is in the docs |
| "Census / locate / extract / existence check" | Haiku | mechanical |
| "Run this command group" | Haiku | procedural worker |

The split inside *research* is the one that gets missed: **research-as-retrieval is Sonnet;
research-as-judgment is Opus.** "What does the vendor document?" is Sonnet. "Which of these
three readings is right, and what would falsify each?" is Opus.

## Mission contract

Paste this whole block. It is self-contained by construction — the lane starts cold, so the
evidence it needs goes in the mission.

```text
You are a leaf agent: do NOT spawn sub-agents or Workflows; do the work inline and return.
READ-ONLY unless this mission names exact writable paths.

QUESTION: <the ONE question this lane exists to answer, stated so a wrong answer is detectable>
CONTEXT: <the smallest evidence slice that makes the question answerable — paths, SHAs, exact
          error text, the claim under test. Never the accumulated conversation.>
DELIVERABLE: <one document at an absolute path, or one structured verdict>
STOP CONDITION: <what "done" is — and that residue is listed, not pursued>

Ground every load-bearing claim in something you can print: a command and its output, a file:line
anchor, a quoted source line. An ABSENCE claim ("there is no X", "nothing else calls this") must
print the enumeration that grounds it — a zero-hit grep on a guessed identifier is indistinguishable
from a real absence.

Default to disagreeing. You are graded on what you found wrong, not on agreement. If the premise of
the question is itself false, say so and stop — that is a successful lane, not a failed one.

Return the deliverable and nothing else. Do not summarize your process.
```

Dispatch it as an `Agent` with `model: "opus"` and the fixed tail of `dispatch-tail.md`, never as a
fork: a fork inherits the whole conversation. Its completion notification is the response; grade the
artifact.

## Grading

**Grade by the artifact.** A lane can finish cleanly having answered a different question, or die at a
usage limit. Before counting a judgment lane done: the outfile exists,
it answers the QUESTION as written, and its load-bearing claims carry printed probes. A lane whose
verdict has no probe beside it is UNSUPPORTED, not confirmed — the polarity matters most here,
because a frontier model's wrong answer is the most persuasive kind.
