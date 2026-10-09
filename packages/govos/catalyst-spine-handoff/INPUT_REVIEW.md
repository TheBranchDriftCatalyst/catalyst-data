# Input-review checklist: eight government charts

## How to use this file

This preserves the **modeling work to perform** from the earlier audit without treating conversational assertions as authoritative database records. The original diagrams are in `input/original-government-charts.md`; line numbers below refer to that unchanged text.

For every proposed correction, retrieve the relevant primary institutional/legal source, record a source locator and observation date, then accept, qualify, or reject the proposed correction. Do not repeat an earlier claim solely because an assistant wrote it.

Every source node/arrow already has an inventory row. Use that row's stable occurrence ID in the reconciliation ledger. Cross-chart IDs are not necessarily global identities, and repeated definitions are not necessarily distinct organizations.

## Chart 00 — System map

Source: lines 5–50.

- Treat the three branch scopes differently from editorial navigation categories.
- Review the placement and meaning of independent agencies and government-related corporations; do not create fictional additional constitutional branches.
- Split bundled bidirectional edges into separate narrowly labeled claims where supported.
- Preserve the Constitution's role as constitutional foundation rather than a reporting manager.
- Navigation links belong in view configuration, not in the institutional authority graph.

## Chart 01 — Legislative institutions

Source: lines 55–151.

- Separate revenue-bill origination, appropriations legislation, treaty consent, impeachment, trial, and appointment consent.
- Review appointment targets: an institution called “Cabinet” is not itself the individual office being filled.
- Verify legislative support institutions and their actual administrative/governance relationships; do not infer peer-level independence from box placement.
- Preserve the historical source-image placement of health agencies only in provenance. Review and source the actual organizational containment separately.
- Do not turn the label “source chart referenced” into an institutional power.

## Chart 02 — Executive leadership/support

Source: lines 156–274.

- Distinguish Cabinet membership/advice from departmental leadership and administrative relationships.
- Model the President, Vice President, and executive support organizations as distinct offices/institutions, not a naive manager-subordinate tree.
- Review statutory entity names separately from secondary titles, branding, or aliases.
- Recheck the current EOP component list before treating a historical office listing as present-day structure.
- Correct arrows whose target is the wrong object, such as an institution supposedly “implementing” Congress rather than a statute/program.

## Chart 03 — Departments/components

Source: lines 279–469.

- Resolve the ambiguous “Office of Special Counsel” identity. An independent agency and a specifically appointed DOJ special counsel must not share one canonical entity.
- Check whether the Commerce–NWS arrow skips an intermediate institution. Preserve explicit immediate vs transitive containment semantics.
- Distinguish military departments from military services; do not conflate the Navy service with the Department of the Navy, or the Air Force service with its department.
- Do not use an administrative organization chart as proof of operational command.
- Model conditional affiliations, such as a transfer between departments, only with their actual conditions and temporal scope.
- Differentiate a department's leadership seat from the department's component agencies.

## Chart 04 — Courts and judicial institutions

Source: lines 474–537.

- Separate legal type, branch/institutional placement, administrative arrangements, and appellate jurisdiction.
- Review Article III vs Article I vs territorial court classifications individually.
- Give appellate review a clear direction and scope; it is not automatically an executive-style reporting chain.
- Add missing appellate-specific institutions when needed to represent an existing source court accurately rather than pretending all courts share a generic route.
- Separate courts from administrative, research, and policy institutions.
- Do not infer that every judicial official is appointed by the same mechanism.

## Chart 05 — Independent agencies

Source: lines 542–649.

- Functional groups are editorial categories, not supervisors.
- Replace vague undifferentiated independence with specific sourced attributes where needed: departmental placement, governance, funding, appointment, removal, and adjudicative arrangements.
- Recheck current legal claims, particularly removal protections and litigation. Do not seed a current Supreme Court holding or universal removal rule from the earlier conversational audit.
- Consider whether an aggregate such as the Federal Reserve System requires component identities in detailed views.
- Keep statutory existence, operational capacity, proposed abolition, completed dissolution, and source coverage as distinct statuses.

## Chart 06 — Government-related entities

Source: lines 654–740.

- Review `FREDDIE` and `FHLM` for alias reconciliation rather than automatically creating two entities.
- Distinguish government corporation, government-sponsored enterprise, federal trust/nonprofit arrangements, ownership, regulation, and constitutional legal treatment.
- Permit overlapping classifications with legal-purpose qualifiers; do not force all entities into one exclusive enum.
- Cross-reference departmental placement, boards, and leadership seats separately from corporate classification.
- Recheck operating/dissolution status for dated entities, including FICO and CPB. A proposal, vote to dissolve, statutory reference, wind-down, and completed legal dissolution are different facts.
- Do not invent a dissolution date or assume a statutory listing proves current operations.

## Chart 07 — Powers and process flow

Source: lines 745–831.

- Separate persistent capabilities from individual legislative, appointment, election, impeachment, or litigation processes.
- Review bicameral agreement, presentment, signature/veto/no-signature paths, and the actual conditions of each transition.
- Model consent and appointment separately. A rejected nominee cannot flow into office through an unconditional edge.
- Review impeachment targets and consequences separately from criminal proceedings.
- Keep electoral mechanisms distinct from ordinary direct-election edges where the distinction matters.
- Court review requires a scoped case/jurisdiction; no unrestricted background “approval” mechanism should be implied.

## Cross-chart identity checks

The source uses `FIN` for separate functional display groups in different charts and likewise reuses `OTHER`. Those are chart-local display IDs unless review establishes a shared concept. Preserve them as namespaced view groups, not accidentally merged government institutions.

The source also uses different labels and aggregates for courts and executive institutions in different views. A detailed institution, an aggregate, a seat, and a navigation link are not aliases just because their labels resemble one another.

## Coverage requirements

The source inventory contains eight Mermaid charts, 232 node/subgraph definition occurrences, and 166 explicit arrow occurrences. It retains parent-subgraph membership for display-group review. These counts do not express the number of unique real-world entities or true governmental relationships.

A complete reconciliation report accounts for every occurrence as retained, corrected, merged, split, display-only, process-only, historical, unresolved, or rejected. Unresolved items remain inspectable and do not become authoritative published edges by default.
