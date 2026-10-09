# PRODUCT.md — Catalyst Spine

> **What this file is:** the product vision and roadmap, in product language.
> **What it is not:** the engineering plan. That's [ROADMAP.md](ROADMAP.md), which has phases and
> acceptance gates and the adult supervision. This file is about *what a human can do*, *why anyone
> should give a shit*, and *what we refuse to build*.

---

## 0. The thesis, stolen from a better book

James C. Scott wrote *Seeing Like a State* about how governments make society **legible** — cadastral
surveys, surnames, standardized weights, the metric system, street addresses. Not because any of
that is nice, but because **you cannot tax, conscript, or police what you cannot see.** Legibility
is the precondition for power. The state builds a simplified map of you, and then governs the map.

Two hundred years later the citizen-facing map runs in the opposite direction and it is *dogshit*.

The federal government knows your address, your income to the dollar, your employer, your travel,
your biometrics at the airport, and — via a data broker who paid less for it than you spend on
coffee — your location history. You know your representative's name, probably, and that there is a
"Committee on Oversight and Government Reform" which oversees and reforms approximately nothing.

**This product is Scott's legibility project, pointed the other way.** Make the state legible to the
people it governs, at the same resolution the state enjoys over them. Not vibes. Not a dashboard
with a gradient. A **map of who holds power, what it says they may do, and what the receipt is.**

That's it. That's the pitch. Everything below is logistics.

---

## 1. Why every project that tried this died

There is a civic-tech graveyard and it is *packed*. Let's do the autopsies, because the failure modes
are the product requirements.

**Cause of death #1 — it guessed.**
The site said "Rep. Smith sits on Judiciary." Smith left Judiciary in March. The site scraped in
January and never checked. Nobody noticed for eighteen months. One reporter cited it. The correction
never caught up. The site is now a *liability* dressed as a public good, and the fix — being right
less often but honest about it — is the one thing no PM ever ships, because a page that says "I
don't know" tests worse than a page that lies confidently.

**Cause of death #2 — it had no denominator.**
"Explore 1,063 federal officials!" Cool. Out of how many? Nobody knows. So a 4% sample reads as
**the** map, and every conclusion drawn from it is garbage with a nice font. This is the single most
common sin in the genre and it is *entirely* unforced.

**Cause of death #3 — it was a scraper with a trenchcoat.**
One Python file, one cron, one HTML layout change, dead. The maintainer got a job. The domain
lapsed. The data was never anywhere but that one box.

**Cause of death #4 — it tried to be Twitter.**
Engagement! Outrage metrics! A feed! Congratulations, you built a partisan slop machine and the
underlying data was an afterthought. Everyone's already got six of those and they're free.

**Cause of death #5 — "AI-powered."**
An LLM read a press release and emitted a confident sentence with no source. That's not a knowledge
graph, that's a **plausibility generator** with a database attached. The hallucination doesn't even
look wrong. That's the whole problem.

> **So the product requirement is the inverse of all five.** Never guess. Always publish the
> denominator. Durable storage with provenance. Boring on purpose. And the model is allowed to
> *propose*, never to *assert*.

---

## 2. The one rule that is actually load-bearing

**Absence may only ever withhold, never grant.**

A missing record is never evidence that something is empty, finished, vacant, or didn't happen.

This sounds like a philosophy-seminar aside and it is in fact the entire product moat, because
**it's the rule nobody else can retrofit.** It has to be in the schema from day one or it's gone.
Concretely, in the thing running right now:

| The tempting thing | What we actually do |
|---|---|
| Seat with no occupant → "Vacant" | **`unknown`, with a closed reason.** Vacancy needs a *sourced vacancy statement*. Nobody knowing who holds an office is not the same as the office being empty, and the API has no field that can conflate them. |
| Member missing from this week's roster → "they left" | **Nothing.** A roster that doesn't mention someone is a roster that doesn't mention someone. Could be a departure, could be a trimmed file, could be *our fetch 403'd*. |
| Committee in a dataset → "active committee" | **`NOT established`, with the reason written out.** A public dataset naming a body is not the statute that created it. All 49 committees currently say so on screen. |
| Didn't check exclusivity → ship it | **`not_evaluated`, and the schema *forces* a note explaining why.** "Published and silently unchecked" must never be byte-identical to "published and verified." |
| Fetch failed → empty list | **HTTP 503.** An empty page claims we looked. We didn't. |

And the one that'll bite everyone building the "congressional scorecard" everyone wants:

**"Missed 40% of votes" has no honest denominator.** Days nobody called a quorum aren't absences,
they're *silence*. The Senate publishes no per-member attendance at all — zero quorum questions
across 659 roll calls. The House records presence only in quorum calls, which are irregular and
cluster around procedural crises. So we will cheerfully serve *"recorded as Not Voting on these 14
specific roll calls, here are the roll calls"* and we will **never** serve a participation rate,
because the rate would be a number we made up about a named person. That's not scrupulousness,
that's not wanting to get sued and *deserving* it.

---

## 3. Who this is for

Ranked by how much they'll actually use it, not by how good they look on a slide.

**1. The reporter on deadline.** Needs "who chairs this subcommittee, as of when, says who" in under
sixty seconds with a citable source. Currently achieves this by texting a staffer. This is the
entire wedge. If we nail *one* user it's this one.

**2. The obsessive.** Has a spreadsheet. Has had the spreadsheet for four years. Knows more about
one agency's org chart than that agency does. Will find every bug we have and file them *with repro
steps*. Treat these people like gold, they are unpaid QA with a vendetta.

**3. The researcher.** Wants the whole graph, a stable identifier scheme, and bitemporal history so
their regression isn't built on a map that silently changed under them. Will cite us. Citations are
how this becomes infrastructure instead of a side project.

**4. The staffer.** Will use it and never admit it. Fine. Their org chart is also a mess.

**5. Everyone else, eventually.** Via someone in 1–4. Nobody wakes up wanting a knowledge graph of
federal office. They want to know who to yell at, and right now finding that out is a part-time job.

**Explicitly NOT the user:** the person who wants their priors confirmed with a shareable graphic.
We're not building that. The data will be free, go nuts, but the product doesn't optimize for you.

---

## 4. The political science, since you asked

This is not decoration. The research literature tells you exactly where the leverage is, and
pretending otherwise is how civic tech keeps building search boxes for problems that aren't search
problems.

**Principal–agent, with a broken monitor.** You're the principal. They're the agent. Agency theory
says the whole game is *monitoring cost*. When monitoring costs more than the expected benefit, the
rational principal stops monitoring — and the agent, knowing this, shirks exactly as much as they
can get away with. We are not in the persuasion business. **We are in the monitoring-cost-reduction
business.** Every hour we shave off "who is responsible for this" moves the equilibrium. That's the
whole theory of change and it's refreshingly unsentimental.

**Olson's collective action problem, in its natural habitat.** Concentrated benefits, diffuse costs.
A $400M carve-out is worth a lobbyist's entire career to one firm and worth about $1.20 to you. Of
*course* they show up and you don't — you're being rational. The asymmetry isn't apathy, it's
arithmetic. The only lever a tool can pull is the cost side: make noticing nearly free, and the
arithmetic changes for a lot of people at once.

**Fenno's paradox, still undefeated.** Congress polls around 20%. Incumbents win ~95% of the time.
People hate Congress and love *their* congressman, because they know a face and a form-letter and
nothing else. Specificity is the solvent. "Congress is corrupt" is a mood. "This person chairs the
subcommittee that oversees the industry that employed their last two chiefs of staff" is a *fact*
with a citation, and facts travel differently.

**Mayhew's electoral connection.** Assume members are single-minded seekers of reelection. Not
cynical — *predictive*. It tells you they respond to things that are legible to voters and ignore
things that aren't. So legibility is not the byproduct of accountability. It's the *input*.

**Stigler's capture, and the revolving door.** Regulatory capture isn't a conspiracy, it's a
gradient: the regulated industry is the only party with the sustained attention and technical depth
to staff the thing. You cannot detect capture by reading one appointment. You detect it by having
**the whole graph over time** — who moved where, who nominated whom, which seat was vacant for 400
days while an acting official from the industry ran it. Capture is a *shape*, and you need the map
to see shapes.

**Tsebelis on veto players.** Policy stability is a function of how many actors can say no and how
far apart they are. Which means "who holds this office right now" isn't trivia — **the veto player
set *is* the predictive model.** Every vacancy, every acting official, every unconfirmed nominee
changes it. Nobody maintains that set in public. That's a genuinely open seat.

**Kingdon's policy windows.** Problems, policies, and politics streams converge, briefly, and
somebody who was *ready* shoves something through. You cannot schedule a window. You can be the
thing that's ready when one opens — and "ready" means the receipts already exist and are already
correct, not that you start scraping when the news breaks.

**Scott, inverted, one more time.** The state made you legible so it could govern you. Turnabout is
fair fucking play.

---

## 5. What you can actually do, by stage

Product stages, not engineering phases. Each one is "a human can now do X."

### Stage 1 — *"Who is on this committee, and says who?"* ← **we are here**

Working right now: 49 congressional committees, 531 people, 1,340 sourced membership observations,
clickable rosters, every committee honestly marked **not established** because a roster isn't a
statute.

What makes it non-trivial: every one of those is a *dated observation carried verbatim from a
retrieved snapshot with a verified digest*, not a scrape. Re-running writes nothing. Nothing was
inferred. The source file published 2,787 dated terms and **we asserted none of them as tenures**,
because the source can't establish an appointment date, and we'd rather show you less than show you
a guess.

Honest gaps: the evidence column currently reads `0` on a fact with 1,340 evidence links behind it,
because the join path isn't built. Being fixed. Until then that column is a lie and we're not
demoing it.

### Stage 2 — *"Who holds this office, since when, and who put them there?"*

The actual product. Requires seats to exist as sourced entities, which requires organic-statute
evidence, which is slow and unglamorous and is the real work. **`OCCUPIES` with a start date and an
open end** is the fact everything else hangs off.

User-visible: a person page. One screen. Offices held, when each started, the appointing authority,
the confirmation if there was one, the evidence for each line. The thing that currently takes a
reporter forty minutes and a phone call.

### Stage 3 — *"What did they do, going forward?"*

Current activity — roll-call votes, as they happen. Scope was explicitly widened for this
(ADR-0018 §0, corrected). **Going forward only. No reconstructing a thirty-year voting record**,
because that's archaeology and other people do it better.

The vocabulary already landed: positions normalize two-level, because a Speaker election puts
*candidate surnames* in the vote field and no flat enum survives contact with that. Per-member
positions are stored as assertions and deliberately emit **no** domain event — ~300k rows a year
that change no published state is a feed nobody wants.

### Stage 4 — *"Show me the shape."*

Where it stops being a lookup tool and starts being an instrument. The graph over time. Appointment
chains. The revolving door as a *query* rather than an investigation. Veto-player sets by policy
area. Coverage as a published, sourced, per-circle number so nobody mistakes our map for the
territory.

### Stage 5 — *"Expand the circles."*

Seven concentric circles outward from the federal core, plus the military as a cross-cut (a rank is
not a billet — conflating them is how you end up claiming a colonel runs a command they left in
2019). Each circle gated on the previous one's coverage being *measured*, not vibed.

Far horizon, stated so it's on the record: state and local. This is where the actual corruption
lives, where there's no press corps left, and where a county commissioner rezones their brother-in-
law's land on a Tuesday with nobody watching. It is also *brutally* hard — fifty schema dialects and
some of it is genuinely a PDF of a fax. Later. But it's the point.

---

## 6. The anti-roadmap

Two lists, because they are different kinds of claim. **Operator direction, 2026-10-08**, has moved
three items off the first list and onto the second — recorded here rather than argued in a meeting.

### 7a. Never — these are correctness floors, not taste

- ❌ **An LLM that asserts.** It may *propose*. A human or a declared policy accepts. **A submitter
  cannot accept its own claim** — enforced in the schema, not in a code review.
- ❌ **Merging people by name similarity.** Two Donald Ts are two Donald Ts. The sibling repo did
  this and `identifiers.py` cites it *by name* as the thing it was written to prevent.
- ❌ **A number we cannot source.** Unknown denominators publish as **unknown**, never as a figure
  somebody remembers being roughly right.
- ❌ **Historical reconstruction.** History accrues forward from first capture (ADR-0018 §0).

Those four are not preferences. Break any one and the product's only differentiator is gone, because
the single thing it sells is that you can check it.

### 7b. Yes, later — and the condition that makes each one survivable

> **OPERATOR DIRECTION:** *"we want a feed, we want to memeify this, we want hate to drive open
> disclosure"* and, on predictions, *"we can add that shit when we have the data, it's not MVP."*

Taken, and it's a better read than the blanket refusal it replaces. **Distribution and epistemics are
separable, and the original list conflated them.** Fenno's paradox is already in §4: "Congress is
corrupt" is a mood, "this person chairs the subcommittee that oversees the industry that employed
their last two chiefs of staff" is a fact that *travels*. Outrage is the attention mechanism that
makes anyone pay the monitoring cost at all. Refusing to be shareable is refusing to work.

So the question was never *whether* to be loud. It is **what the loud thing is allowed to say.**

| Wanted | The one condition |
|---|---|
| **A feed. Memeified. Shareable.** | It may only emit **facts already published with resolvable evidence**. The feed is a *view over the spine*, never a second write path — so the worst case is boring, not wrong. A shareable card carries its citation or it does not render. |
| **Scores and rankings.** | Only over a **sourced denominator**. "Missed 14 of 20 recorded votes, here they are" is a fact and ships. "Integrity: B−" is a composite nobody can check and never ships. The line is not score-vs-no-score, it is *derived-and-checkable* vs *invented*. |
| **Predictions.** | Post-MVP, as directed. Needs the data first, and a stated model with a public error rate — a prediction without one is a vibe with a percentage attached. |

**The asymmetry that makes this safe:** being loud about a *true* thing costs nothing if the claim
is checkable, because the argument lands on the government's own records rather than on us. Being
loud about a *wrong* thing is the end of the project. That is why 7a stays rigid while 7b is open —
the first list is what earns the right to do the second.

And the thing that actually goes viral here is not a score. It is **a receipt.**

## 7. Where it actually is, no spin

| | |
|---|---|
| ✅ Works | Ingest with verified digests · idempotent replay · review decisions · publication · read API · UI with real committees and rosters |
| ✅ Works | ~955 offline tests, ~212 integration, 9 import contracts, mutation-tested guards |
| 🚧 Broken | Evidence chain joins through an unwritten derivation ledger → every fact reports 0 evidence |
| 🚧 Missing | No seats → no tenures → `/v1/officials` is correctly, permanently empty |
| 🚧 Missing | Acquisition fetches nothing. The hourly schedule has **never once executed** |
| 🚧 Missing | A second source keyed on the same ID would silently mint a duplicate person |
| 🚧 Missing | Can't express **sourced negation** — "X is *not* a member, asserted" has no home |

If that list reads as damning, good — it's the same list we'd want from anyone else, and the fact
that we can *produce* it is the actual signal. Most projects in this space can't tell you what
they're wrong about, which is why they're wrong about so much.

---

## 8. How it dies

Pre-mortem, because the failure modes are more informative than the plan.

1. **Scope creep into vibes.** Someone adds a score. The score gets screenshotted. The screenshot is
   wrong. Reputation is one bad number away.
2. **The honesty gets sanded off.** Someone decides "unknown" tests badly, swaps a null for a
   default, and the whole epistemic claim quietly dies. *This is the most likely death* — it's one
   PR and it looks like a UX improvement. Hence the schema-level constraints: make the lie
   expensive, not just discouraged.
3. **Maintenance reality.** Upstream formats change. Someone has to care at 11pm on a Sunday.
4. **Nobody uses it.** Being right is not a growth strategy. The reporter wedge has to actually land.
5. **It works.** Which is the fun one. A system that makes power legible is irritating to the
   powerful in direct proportion to how well it works. Which means: no single point of failure, no
   single maintainer, data mirrored and reproducible from public sources, and every claim traceable
   to a government document so the argument is with the government's own records rather than with
   us. **Reproducibility isn't only a scientific virtue here. It's armor.**

    
6. - AUTOMATED FOIFA REQUESTS AND KEYWORD HARVESTING TO PROPERLY TARGET THOSE REQUESTS as the government hides behind the unknown here, you have to be very good at asking for waht you want.
6. - automatic email local congress/senate people
6. - eventualy show suspicious deaths, people related to high power figures who seem to die alot tbh.  liek right now its 20 epstein whistle blower,s howard fucking lutnik...
---

## 9. One paragraph, no jokes

Representative government assumes an informed public, and the information cost has gotten high
enough that the assumption is doing a *lot* of unearned work. Not because anyone banned the
documents — they're public, technically, in the sense that a landfill is public — but because
assembling them into an answer takes more hours than any normal person has. That gap is where
unaccountable power lives, and it is a **logistics problem**, not an ideological one. Logistics
problems have engineering solutions. This is one.

---

*Related: [ROADMAP.md](ROADMAP.md) for engineering phases · [docs/adr/](docs/adr/) for the decisions
and, more usefully, the ones that got withdrawn · [README.md](README.md) to run it.*
