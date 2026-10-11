# PRODUCT.md — Catalyst Spine

> **What this file is:** the design brief, in the owner's language.
> **What it is not:** a pitch deck, and it has stopped pretending to be one. The owner, verbatim:
> *"i dont care about product targeting im making this for myself, and eventually want to give
> politicians and the bureaucracy a headache."* So: no user wedges, no time-to-value, no market
> sizing. This is a **personal instrument built to be annoying to power** — and a tool is annoying
> to power only if its claims survive hostile scrutiny, because every sloppy claim is free
> ammunition for dismissal. That is the standard this file holds the product to, and — as of this
> revision — itself. The engineering plan with phases and acceptance gates is
> [ROADMAP.md](ROADMAP.md).

---

## 0. The thesis, stolen from a better book

James C. Scott wrote *Seeing Like a State* about how governments make society **legible** — cadastral
surveys, surnames, standardized weights, the metric system, street addresses. Not because any of
that is nice, but because **you cannot tax, conscript, or police what you cannot see.** Legibility
is the precondition for power. The state builds a simplified map of you, and then governs the map.

Two hundred years later the citizen-facing map runs in the opposite direction and it is *dogshit*.

The federal government knows your address, your income to the dollar, your employer, your travel,
your biometrics at the airport, and — via data brokers — your location history. You know your
representative's name, probably, and that there is a "Committee on Oversight and Government Reform"
which oversees and reforms approximately nothing.

**This product is Scott's legibility project, pointed the other way.** Make the state legible to the
people it governs, at the same resolution the state enjoys over them. Not vibes. Not a dashboard
with a gradient. A **map of who holds power, what instrument says they may hold it, and what the
receipt is.**

And one warning from the same book, pinned here on purpose: every disaster in it is a map-maker
governing the map. A system inspired by *Seeing Like a State* should be the last one on earth to
confuse its model with the territory. Our spine is also a simplification — it sees instruments and
rosters, not loyalty, competence, or fear, which is most of how power actually moves. That is why
coverage ships as a number, why "unknown" appears in this product more than in any product you have
ever used, and why §3 exists at all.

That's the pitch. Everything below is logistics.

---

## 1. The failure modes are the requirements

An earlier version of this section was titled "why every project that tried this died" and opened
with a graveyard. That was a trivially falsifiable flourish, which is the one kind this project
cannot afford: **LittleSis is live** and has been mapping power relationships for years. **OPM's
PLUM reporting publishes federal appointee data.** **MuckRock files and tracks public-records
requests at scale, today.** The genre is not dead, and claiming it is hands any critic a free shot.

What *is* true: the genre has five recurring failure modes, they show up in dead projects and
living ones alike — including, see §3, in this document — and each one is a product requirement
here, stated as its inverse.

**Failure mode #1 — guessing.**
The site says "Rep. Smith sits on Judiciary." Smith left Judiciary in March. The site scraped in
January and never checked. One reporter cites it, the correction never catches up, and the site is
now a *liability* dressed as a public good. The fix — being right less often but honest about it —
is the one thing nobody ships, because a page that says "I don't know" tests worse than a page that
lies confidently.

**Failure mode #2 — no denominator.**
"Explore 1,063 federal officials!" Out of how many? Nobody says. So a 4% sample reads as **the**
map, and every conclusion drawn from it is garbage with a nice font. The single most common sin in
the genre, and entirely unforced.

**Failure mode #3 — a scraper in a trenchcoat.**
One Python file, one cron, one HTML layout change, dead. The maintainer got a job. The domain
lapsed. The data was never anywhere but that one box.

**Failure mode #4 — trying to be Twitter.**
Engagement! Outrage metrics! A feed! Congratulations, you built a partisan slop machine and the
underlying data was an afterthought. Everyone's already got six of those and they're free.

**Failure mode #5 — "AI-powered."**
An LLM reads a press release and emits a confident sentence with no source. That's not a knowledge
graph, that's a **plausibility generator** with a database attached. The hallucination doesn't even
look wrong. That's the whole problem.

> **The requirements are the inverse of all five.** Never guess. Always publish the denominator.
> Durable storage with provenance. Boring on purpose. The model may *propose*, never *assert*.

---

## 2. The one rule that is actually load-bearing

**Absence may only ever withhold, never grant.**

Stated precisely, because the slogan alone has already failed us once (§3, Correction 3):

> **Missing data alone can never establish a negative claim. Any inference from absence requires an
> explicit completeness contract** — a statement of what the source promises to contain, against
> which an absence becomes meaningful. No contract, no inference.

And the inverse discipline, which the first draft missed: **absence should not produce silence
either.** A successful fetch in which someone who used to be listed is no longer listed may never
mint a departure — but it can legitimately produce a source-change observation, a freshness
downgrade, or a review task. Throwing the signal away is its own small lie.

This sounds like a philosophy-seminar aside and it is in fact the entire moat, because **it's the
rule nobody can retrofit.** It has to be in the schema from day one or it's gone. Concretely, in
the thing running right now:

| The tempting thing | What we actually do |
|---|---|
| Seat with no occupant → "Vacant" | **`unknown`, with a closed reason.** Vacancy needs a *sourced vacancy statement*. Nobody knowing who holds an office is not the same as the office being empty, and the API has no field that can conflate them. |
| Member missing from this week's roster → "they left" | **No negative claim — and no silence.** Could be a departure, could be a trimmed file, could be *our fetch 403'd*. What absence may produce: a source-change observation, a freshness warning, a review task. What it may never produce: an end date. (Today it produces nothing at all, which discards signal — filed, see §9.) |
| Committee in a dataset → "active committee" | **"No establishing instrument retrieved," with the reason written out.** A public dataset naming a body is not the instrument that created it. Mind the label: it describes *our evidence state*. An earlier version shipped the words "NOT established," which is a claim about the committee — our own cardinal error, §3, Correction 2. |
| Didn't check exclusivity → ship it | **`not_evaluated`, and the schema *forces* a note explaining why.** "Published and silently unchecked" must never be byte-identical to "published and verified." |
| Fetch failed → empty list | **HTTP 503.** An empty page claims we looked. We didn't. |

And the one that'll bite everyone building the "congressional scorecard" everyone wants:

**A participation count is only as honest as its denominator.** An earlier version of this file
banned participation rates absolutely in this section and then permitted "Not Voting on these 14
roll calls" four sections later — a contradiction a hostile reader would have enjoyed. The
resolvable version: a count over a **declared, reconcilable inventory** — *"of the N roll calls the
chamber itself numbered in this window, here is the full list; member M is recorded Not Voting on
these k; check us against the chamber's own numbering"* — is a fact, and it ships. A rate over
*whatever we happened to fetch* is a number we made up about a named person. And even the
defensible number measures exactly one thing: a **recorded voting pattern**. Not presence — a
member can be in the building and Not Voting, pairing, or presiding. Not diligence. Not motive.
The product says what the number is and refuses the words "attendance" and "absenteeism" entirely.

---

## 3. Corrections — the errors this file has already made

A file that demands receipts owes you its own. These were real errors, in this document, surfaced
by hostile external review — which is to say, the process worked and we are publishing the output.
Each one is a §1 or §2 failure mode, performed by us. They stay visible because the error *class*
is the lesson.

**Correction 1 — congressional committees are established by chamber rules, not statutes.**
Earlier versions said a committee roster "isn't a statute," implying the missing establishing
instrument was statutory. Wrong instrument. Senate.gov, verbatim: *"Senate Rule XXV establishes
standing committees, determines their membership, and fixes their jurisdictions."* House Rule X
does the equivalent for the House; select, special, and joint committees are created by
resolutions. This is not just prose — it is a **live bug**: the schema's source-kind vocabulary has
no entry for a chamber rule or a resolution at all, and seven predicates (`SEAT_OF` among them)
require establishing evidence drawn only from constitution / statute / executive order /
regulation. **The registry would reject the actual constitutive instrument of every Senate standing
committee.** Filed — see §9. The invariant half-worked: the system correctly refused to mark
committees established on a roster's authority. It would also have refused the *correct* evidence,
which is the bug.

**Correction 2 — "NOT established" was absence presented as a finding, on our own screen.**
The UI printed **"NOT established"** beside all 49 committees. That conflates *"we have not
retrieved the establishing instrument"* (a statement about our evidence) with *"this institution is
not established"* (a claim about the United States Senate, which has — we are reasonably confident —
established its committees). The governing rule of this entire product is that absence may only
withhold, and the most prominent words in the UI granted a negative. The honest label names the
evidence state: **"no establishing instrument retrieved."** The conflation runs into the API's own
vocabulary (`unestablished`, `seat_not_established`). Filed — see §9.

**Correction 3 — "the Senate publishes no per-member attendance" was an overreach.**
The claim rested on finding zero quorum questions across the 659 roll-call votes in one XML dataset
we had downloaded. But the Congressional Record publishes quorum calls naming the senators who
answered. *"Absent from the dataset I happened to download"* was promoted to *"absent from the
public record"* — the exact move §2 forbids, performed inside the paragraph that states §2. The
corrected claim: the roll-call vote XML we ingest contains no Senate attendance question;
attendance-adjacent records exist elsewhere in the public record (Congressional Record quorum
calls, at minimum) and stay out of scope until someone writes their completeness contract. Same
scoping for the House: in the roll-call data we ingest, presence shows up only via quorum-call
votes, which are irregular and cluster around procedural fights — a statement about *that data*,
not about everything the House publishes.

**Correction 4 — "every project that tried this died" was false and lazy.** §1 now says what was
actually meant, and names the living counterexamples itself rather than waiting to be embarrassed
by them.

**Correction 5 — the rate ban contradicted the rate permission.** Resolved in §2: the denominator
was the whole question all along.

The pattern across all five: the failure modes we accuse the genre of are not other people's
failure modes. They are *the* failure modes. The only defense is the one we sell — checkable
claims, and corrections kept in view instead of sanded off.

---

## 4. Who it's for

**The owner.** That's the answer, and it does more work than it looks like: the hardest result in
the accountability literature (§5) is that information without a motivated user does nothing, and
this project ships with its motivated user pre-installed.

The old personas survive only as **design constraints** — each one changes what gets built, which
is the only reason to keep them:

- **Reporter-grade speed:** any claim to its citation in under a minute, no phone call.
- **Obsessive-grade reproducibility:** every surprising claim reproducible from preserved bytes,
  because the person who knows an agency's org chart better than the agency does will check.
- **Researcher-grade stability:** stable identifiers and bitemporal history, so nothing built on
  the map silently shifts underneath it.
- **Staffer-grade accuracy:** better than their own org chart. A low bar, held sincerely.

**Explicitly not designed for:** the person who wants their priors confirmed with a shareable
graphic. The data is free — go nuts — but nothing here optimizes for you.

---

## 5. The political science, now with its own error bars

An earlier version used this literature as decoration and overpromised what it licenses. Each entry
now carries four parts: the **mechanism**, what it **implies for the build**, its **limitation** —
including the evidence against — and an **observable test**. A theory section that can't be wrong
isn't a theory section.

**Principal–agent, with the Metaketa result stapled to it.**
*Mechanism:* you're the principal, they're the agent, and agency theory says shirking scales with
monitoring cost. When monitoring costs more than it's worth, rational principals stop monitoring,
and agents — knowing this — shirk exactly as much as they can get away with.
*Build implication:* reduce the cost of answering "who is responsible for this," the one input we
fully control. We are in the monitoring-cost-reduction business, not the persuasion business.
*Limitation, and it's a big one:* cheaper monitoring does **not**, by itself, move the equilibrium —
the earlier draft of this section said it did, and that was too strong. Metaketa I — seven
coordinated randomized trials in six countries with a preregistered pooled analysis (Dunning et
al., *Science Advances*, 2019) — found **no overall effect** of nonpartisan voter-information
campaigns on vote choice. Grossman & Michelitch (*APSR*, 2018) found that disseminating performance
scorecards improved *politicians'* performance between elections — but only in competitive
constituencies, and service delivery didn't move. Information needs three things it doesn't supply
itself: a motivated user, a route to an audience, and an institution able to respond. This
project's honest answer to the first is that **the owner is the motivated user** — pre-installed,
not assumed into existence. That is a legitimate answer to the Metaketa problem, not a dodge. The
other two are §7's job and are not solved by a database.
*Test:* not traffic. Did a specific published receipt change a specific actor's behavior — a
corrected committee page, an answered FOIA, a story that cites the chain. Count those, publish the
count, accept that it may be small.

**Olson's collective action problem, in its natural habitat.**
*Mechanism:* concentrated benefits, diffuse costs. A $400M carve-out is worth a lobbyist's career
to one firm and about a dollar to you. Of course they show up and you don't — you're being
rational. The asymmetry isn't apathy, it's arithmetic.
*Build implication:* the only lever a tool can pull is the cost side — make noticing nearly free.
*Limitation:* lowering the noticing cost changes the arithmetic only for people already near the
threshold of acting. The earlier draft said it changes the arithmetic "for a lot of people at
once"; Metaketa says assume no such thing.
*Test:* instances where a published receipt was picked up by someone with standing to act — a
litigant, a journalist, an IG complaint — because the noticing cost finally dropped below their
threshold.

**Fenno's paradox, still undefeated.**
*Mechanism:* people hate Congress and reelect their member. Gallup last measured congressional
approval above 40% in 2005 and recent readings sit in the teens; House incumbents who seek
reelection have won at rates above 85% in every cycle for sixty years, and above 90% in most recent
ones (OpenSecrets). The gap is informational: voters know a face and a form letter and nothing else.
*Build implication:* specificity. "Congress is corrupt" is a mood. "This person chairs the
subcommittee that oversees the industry that employed their last two chiefs of staff" is a *fact
with a citation* — a different kind of object.
*Limitation:* that specific facts travel differently than moods is **this project's hypothesis,
not a literature finding** — and the Metaketa result cuts against the naive version of it.
*Test:* do receipt-cards (claim + resolvable citation) get carried further than unsourced
equivalents, and by whom.

**Mayhew's electoral connection.**
*Mechanism:* assume members are single-minded seekers of reelection. Not cynical — *predictive*.
*Build implication:* members respond to what is legible to constituents and ignore what isn't, so
legibility is not the byproduct of accountability. It's the input.
*Limitation:* it's a modeling assumption, not a law, and it under-describes exactly some of the
most consequential actors — the safe, the retiring, the ones running for something else.
*Test:* when something becomes newly legible (a vacancy, a vote, a disclosure), does behavior near
it change — a question the bitemporal record is being built to someday answer and today cannot.

**Stigler's capture, minus the vibes.**
*Mechanism:* regulatory capture is a gradient, not a conspiracy — the regulated industry is the
only party with the sustained attention and technical depth to staff the regulator.
*Build implication:* the earlier draft said "capture is a shape, and you need the map to see
shapes." Too cute, and it skips the part where the shape has to be *demonstrated*. An employment
link is not the mechanism; it's one edge. The usable sequence is **relationship → access → decision
→ beneficiary → applicable duty → competing explanation**, each hop a sourced record. The graph's
job is to make that sequence *queryable* — it does not make the conclusion automatic, and the
product never emits the word "captured." It emits the hops it has and names the ones it's missing.
*Test:* calibration against adjudicated cases — for a known IG finding or conviction, can the
spine's data walk the sequence? Where it can't, that's the coverage gap, stated.

**Tsebelis, demoted to what we can actually claim.**
*Mechanism:* policy stability is a function of how many actors can say no and how far apart their
positions are.
*Limitation first this time, because the earlier draft overclaimed:* a roster is **not** a
veto-player model. The model needs policy positions and collective-actor characteristics —
cohesion, discipline — none of which we carry or intend to.
*Build implication:* what the spine *can* model is **authority over a particular decision** — who
can block it, under which rule, at what threshold, through which delegation. That's the layer
underneath any veto-player analysis, it's maintained nowhere in public, and it's what Stage 4 means
by decision-authority sets. Someone else can bring the positions.
*Test:* for a chosen decision class, does the modeled authority set match what actually happened
the last time that decision was contested?

**Kingdon's policy windows.**
*Mechanism:* problems, policies, and politics streams converge, briefly, and somebody who was
*ready* shoves something through. You cannot schedule a window.
*Build implication:* be the thing that's ready — the receipts already exist and are already
correct *before* the news breaks, not scraped after.
*Limitation:* "readiness" is unfalsifiable until a window opens. This is a bet, stated as one.
*Test:* the first window that opens on something in the graph — were we load-bearing or decorative?

**Scott, inverted, one more time.**
The state made you legible so it could govern you. Turnabout is fair fucking play. And his own
warning, aimed squarely at us (§0): the confident map in the hands of a power that mistakes it for
the territory is the villain of that book. Ours is a map too. It stays honest by publishing its own
coverage, carrying "unknown" as a first-class value, and keeping §3 in the document instead of in
the git history.

---

## 6. What you can actually do, by stage

Product stages, not engineering phases. Each one is "a human can now do X."

### Stage 1 — *"Who is on this committee, and says who?"* ← **we are here**

Working right now: 49 congressional committees, 531 people, 1,340 sourced membership observations,
clickable rosters — and every committee carrying its establishment state honestly: **no
establishing instrument retrieved.** (The instrument in question being a chamber rule that the
schema cannot yet even name — §3, Correction 1. The label on screen still shows the older, wrong
words — §9.)

What makes it non-trivial: every observation is dated and carried verbatim from a retrieved
snapshot with a verified digest. Be precise about what a digest buys, because "cryptographically
verified" is the genre's favorite way to launder confidence. **Digest ≠ truth.** Five different
claims, five different checks:

1. the bytes we preserved are the bytes we retrieved — **the hash settles this, and only this**;
2. they came from the source we say they came from — capture logs and transport security, weaker;
3. that source actually asserted the statement we extracted — our parser, auditable;
4. the source's statement is correct — **nothing in our pipeline can settle this**;
5. our interpretation of it is right — reviewable, and sometimes wrong.

A hash detects tampering. It certifies nothing about the account. The honesty on offer is that each
layer is checkable *separately* — not that any layer is infallible.

The source file published 2,787 dated terms and **we asserted none of them as tenures**, because a
roster cannot establish an appointment date, and we'd rather show you less than show you a guess.

Honest gaps: the evidence column currently reads `0` on facts with 1,340 evidence links behind
them, because the join path isn't built. Being fixed. Until then that column is a lie and we're not
demoing it.

### Stage 2 — *"Who holds this office, since when, and who put them there?"*

The actual product. Requires seats to exist as sourced entities, which requires
establishing-instrument evidence — statutes and executive orders for offices, chamber rules for
committees (§3, Correction 1) — which is slow and unglamorous and is the real work. **`OCCUPIES`
with a start date and an open end** is the fact everything else hangs off.

User-visible: a person page. One screen. Offices held, when each started, the appointing authority,
the confirmation if there was one, the evidence for each line. The thing that currently takes a
reporter forty minutes and a phone call.

### Stage 3 — *"What did they do, going forward?"*

Current activity — roll-call votes, as they happen. Scope was explicitly widened for this
(ADR-0018 §0, corrected). **Going forward only. No reconstructing a thirty-year voting record**,
because that's archaeology and other people do it better.

One precision, because the first draft of the anti-roadmap over-read it: forward-capture limits
what we **reconstruct**, not what a captured document may **state**. A document retrieved today can
perfectly well establish that an appointment took effect last month. That's two dates, both
preserved: when it took effect (effective time) and when we learned it (recorded time). ADR-0018 §0
draws the line exactly there — a current tenure's start date is in scope; *ended* tenures and
pre-capture activity are not. A **scope decision with a stated rationale**, not a law of
correctness.

The vocabulary already landed: positions normalize two-level, because a Speaker election puts
*candidate surnames* in the vote field and no flat enum survives contact with that. Per-member
positions are stored as assertions and deliberately emit **no** domain event — ~300k rows a year
that change no published state is a feed nobody wants.

### Stage 4 — *"Show me the shape."*

Where it stops being a lookup tool and starts being an instrument. The graph over time. Appointment
chains. The revolving door as a *query* rather than an investigation — emitting hops and gaps,
never verdicts (§5, Stigler). Decision-authority sets by policy area — who can say no, under which
rule (§5, Tsebelis, on why we don't call these veto players). Coverage as a published, sourced,
per-circle number so nobody mistakes our map for the territory.

### Stage 5 — *"Expand the circles."*

Seven concentric circles outward from the federal core, plus the military as a cross-cut (a rank is
not a billet — conflating them is how you end up claiming a colonel runs a command they left in
2019). Each circle gated on the previous one's coverage being *measured*, not vibed.

Far horizon, stated so it's on the record: state and local. This is where oversight is thinnest and
the local press corps is gone, and where a county commissioner can rezone their brother-in-law's
land on a Tuesday with nobody watching. It is also *brutally* hard — fifty schema dialects and some
of it is genuinely a PDF of a fax. Later. But it's the point.

---

## 7. The headache program

The owner's actual ambition, verbatim: *"give politicians and the bureaucracy a headache."* Three
operator notes arrived in the pre-mortem; they are the far end of the real roadmap, so they get
real treatment here instead of a stray bullet in someone else's section. The notes, preserved
verbatim, warts on purpose:

> - AUTOMATED FOIFA REQUESTS AND KEYWORD HARVESTING TO PROPERLY TARGET THOSE REQUESTS as the
>   government hides behind the unknown here, you have to be very good at asking for waht you want.
> - automatic email local congress/senate people
> - eventualy show suspicious deaths, people related to high power figures who seem to die alot
>   tbh. liek right now its 20 epstein whistle blower,s howard fucking lutnik...

### 7.1 FOIA — the gap engine

This is the strongest idea in the file. The spine already knows its own ignorance *precisely*: "no
establishing instrument retrieved," "cardinality basis unretrieved," "no published occupancy fact"
are machine-readable statements of exactly which record is missing. A FOIA request is the legal
instrument that converts that statement into a demand — **the specific record that would close the
gap, addressed to the likely custodian.** The operator note has the key insight: the government
hides behind the unknown, and the counter is being very good at asking. Keyword harvesting from
already-captured documents — office names, record series, system-of-record names — is how a request
gets specific enough to be hard to refuse.

The constraints, so no request is ever drafted on a false premise (verified against FOIA.gov):

- **Federal FOIA binds federal executive-branch agencies.** Not Congress, not the federal courts,
  not the states (which have fifty different public-records laws of their own). A gap about a
  congressional committee does not route to FOIA at all — it routes to chamber publications, or
  to §7.2.
- **Agencies are not required to create records**, do research, or answer questions. A request for
  records that *exist*, named precisely, beats a question every time — which is exactly why the
  keyword harvesting matters.
- **The 20-working-day clock is a determination deadline, not delivery.** Agencies blow through it
  routinely. Which is itself data: every request and response gets ingested with the same
  provenance discipline as everything else, and *the pattern of noncompliance becomes part of the
  map* — filed, acknowledged, determined, delivered, stonewalled, per agency, with dates. The
  headache, delivered in the government's own ink.
- **MuckRock already exists** and is good at filing, tracking, and publishing requests.
  Integrate-versus-rebuild is an open decision and the owner's call. The spine's unique
  contribution is the *targeting* — it knows which record is missing — not the mailroom.

### 7.2 Writing to the people who work for you

Same condition as the feed (§8b): an outbound message may only carry **claims already published
with resolvable evidence.** A message is a view over the spine, never a second write path — so the
worst case is a boring letter, not a wrong one. And a boring, checkable letter is the headache:
*"your office's published roster disagrees with the clerk's record; here are both, with sources;
which is it?"* costs a staffer an afternoon precisely because every sentence in it holds up.
(Delivery mechanics — congressional webforms, the CWC gateway, office email — are implementation
research, unverified here.)

### 7.3 Investigations — done rigorously or not at all

The third operator note names deaths connected to powerful people. Taken seriously — which means
taken apart, because this is where a hostile reader attacks first, and handling it right is what
makes the rest of the product credible. **Six different claims, which must never collapse into
each other:**

1. **A documented death.** Person, date, source. The spine can hold this as a fact with evidence.
2. **A documented relationship** to a powerful figure — employment, testimony, litigation. A
   sourced edge. Also holdable.
3. **A classification** — "whistleblower," "witness," "associate." *Per whom?* Always attributed to
   the source that used the word. Never ours.
4. **An allegation** of foul play. Someone else's claim, carried with attribution or not at all.
5. **A statistical hypothesis** — "this population dies at an excess rate." This one has teeth and
   a price: it requires a **denominator that includes the living** members of a population defined
   *before* looking at outcomes, a declared observation period, an expected baseline for that
   population's age and sex structure, and an honest account of how cases were discovered. A list
   of dead people collected *because they died* cannot establish a rate — that is selecting on the
   outcome, and it is the entire difference between a finding and a creepypasta.
6. **A responsibility claim.** Never, without evidence that would survive a courtroom — because it
   will be made about named people, some of whom are alive and lawyered. The evidence discipline is
   also the legal armor.

The spine's contribution: claims 1 and 2 at scale with provenance; 3 and 4 with attribution; and
the *infrastructure* for 5 — a population registry that includes the living is exactly what a spine
of office-holding is. The specific cases in the operator note are preserved above as direction and
are **unverified in this document**; nothing in this file asserts them.

---

## 8. The anti-roadmap

Two lists, because they are different kinds of claim. **Operator direction, 2026-10-08**, moved
three items off the first list and onto the second — recorded here rather than argued in a meeting.

### 8a. Never — these are correctness floors, not taste

- ❌ **An LLM that asserts.** It may *propose*. A human or a declared policy accepts. **A submitter
  cannot accept its own claim** — enforced in the schema, not in a code review.
- ❌ **Merging people by name similarity.** Two Donald Ts are two Donald Ts. The sibling repo did
  this and `identifiers.py` cites it *by name* as the thing it was written to prevent.
- ❌ **A number we cannot source.** Unknown denominators publish as **unknown**, never as a figure
  somebody remembers being roughly right.
- ❌ **Backfill passed off as observation.** History accrues forward from first capture (ADR-0018
  §0) — a scope decision with a stated rationale, and precise about what it forbids: it limits what
  we *reconstruct*, never what a captured document may *state* (§6, Stage 3 — two dates, both
  kept). What never ships is pre-capture history minted by us and dressed as something we observed.

Those four are not preferences. Break any one and the product's only differentiator is gone,
because the single thing it sells is that you can check it.

### 8b. Yes, later — and the condition that makes each one survivable

> **OPERATOR DIRECTION:** *"we want a feed, we want to memeify this, we want hate to drive open
> disclosure"* and, on predictions, *"we can add that shit when we have the data, it's not MVP."*

Taken, and it's a better read than the blanket refusal it replaces. **Distribution and epistemics
are separable, and the original list conflated them.** Fenno's paradox is already in §5: "Congress
is corrupt" is a mood; the sourced, specific version is a fact built to *travel* (a hypothesis,
and labeled as one — §5). Outrage is the attention mechanism that makes anyone pay the monitoring
cost at all. Refusing to be shareable is refusing to work.

So the question was never *whether* to be loud. It is **what the loud thing is allowed to say.**

| Wanted | The one condition |
|---|---|
| **A feed. Memeified. Shareable.** | It may only emit **facts already published with resolvable evidence**. The feed is a *view over the spine*, never a second write path — so the worst case is boring, not wrong. A shareable card carries its citation or it does not render. |
| **Scores and rankings.** | Only over a **declared, reconcilable inventory** (§2). "Recorded Not Voting on 14 of the 20 roll calls the chamber numbered in this window — here's the inventory, check it against the chamber's own numbering" ships. "Integrity: B−" is a composite nobody can check and never ships. And the number that ships is labeled as what it is: a recorded voting pattern — not attendance, not diligence, not character. |
| **Predictions.** | Post-MVP, as directed. Needs the data first, and a stated model with a public error rate — a prediction without one is a vibe with a percentage attached. |

**The asymmetry that makes this safe:** being loud about a *true* thing costs nothing if the claim
is checkable, because the argument lands on the government's own records rather than on us. Being
loud about a *wrong* thing is the end of the project. That is why 8a stays rigid while 8b is open —
the first list is what earns the right to do the second.

And the thing that actually goes viral here is not a score. It is **a receipt.**

---

## 9. Where it actually is, no spin

| | |
|---|---|
| ✅ Works | Ingest with verified digests · idempotent replay · review decisions · publication · read API · UI with real committees and rosters |
| 🚧 Broken | Evidence chain joins through an unwritten derivation ledger → every fact reports 0 evidence |
| 🚧 Broken | The source-kind vocabulary cannot name a **chamber rule or resolution**, and seven predicates (`SEAT_OF` included) require establishing evidence from constitution/statute/EO/regulation only — so the registry would **reject Senate Rule XXV**, the instrument that actually establishes Senate standing committees (§3, Correction 1) |
| 🚧 Broken | The UI prints **"NOT established"** — a claim about the institution — where it means "no establishing instrument retrieved," a claim about our evidence. The API's own names (`unestablished`, `seat_not_established`) carry the same conflation (§3, Correction 2) |
| 🚧 Missing | No seats → no tenures → `/v1/officials` is correctly, permanently empty |
| 🚧 Missing | Acquisition fetches nothing. The hourly schedule has **never once executed** |
| 🚧 Missing | A second source keyed on the same ID would silently mint a duplicate person |
| 🚧 Missing | Can't express **sourced negation** — "X is *not* a member, asserted" has no home |
| 🚧 Missing | No **completeness contracts**: nothing can declare a reconcilable roll-call inventory (the precondition for any count in §8b), and a roster absence currently produces *nothing* — no source-change observation, no freshness downgrade, no review task (§2) |

(An earlier version listed test counts in this table. Removed on principle: a test count is an
engineering artifact a reader cannot check, and a thousand tests of the wrong invariant prove
nothing. Build status lives in [ROADMAP.md](ROADMAP.md).)

If that list reads as damning, good — it's the same list we'd want from anyone else, and the fact
that we can *produce* it is the actual signal. Most projects in this space can't tell you what
they're wrong about, which is why they're wrong about so much.

---

## 10. How it dies

Pre-mortem, because the failure modes are more informative than the plan.

1. **Scope creep into vibes.** Someone adds a score without a denominator. The score gets
   screenshotted. The screenshot is wrong. Reputation is one bad number away.
2. **The honesty gets sanded off.** Someone decides "unknown" tests badly, swaps a null for a
   default, and the whole epistemic claim quietly dies. *This is the most likely death* — it's one
   PR and it looks like a UX improvement. Hence the schema-level constraints: make the lie
   expensive, not just discouraged. (§3, Correction 2 is this death in miniature, caught in the
   act: the honest state was in the schema and the dishonest word was on the screen.)
3. **Maintenance reality.** Upstream formats change. Someone has to care at 11pm on a Sunday.
4. **The owner stops.** This is a personal instrument with exactly one guaranteed user and no bus
   factor. The mitigation is not growth, it's cost: the thing has to stay cheap enough to run that
   the headache it delivers keeps beating the headache it costs.
5. **It works.** Which is the fun one. A system that makes power legible is irritating to the
   powerful in direct proportion to how well it works. Which means: no single point of failure,
   data mirrored and reproducible from public sources, and every claim traceable to a government
   document so the argument is with the government's own records rather than with us.
   **Reproducibility isn't only a scientific virtue here. It's armor.**

(Three operator notes that used to sit here as stray bullets grew into §7, verbatim.)

---

## 11. One paragraph, no jokes

Representative government assumes an informed public, and the information cost has gotten high
enough that the assumption is doing a *lot* of unearned work. Not because anyone banned the
documents — they're public, technically, in the sense that a landfill is public — but because
assembling them into an answer takes more hours than any normal person has. That gap is where
unaccountable power lives, and it is a **logistics problem**, not an ideological one. Logistics
problems have engineering solutions. This is one.

---

*Related: [ROADMAP.md](ROADMAP.md) for engineering phases · [docs/adr/](docs/adr/) for the decisions
and, more usefully, the ones that got withdrawn · [README.md](README.md) to run it.*
