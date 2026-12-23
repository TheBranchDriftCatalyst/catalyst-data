"""The ``source_hash`` byte format is frozen against silent drift.

**These literals are frozen for data compatibility, not for TypeScript
parity.** That distinction decides what happens when the two implementations
disagree. Everywhere else in ``benchmark/`` the TypeScript in
``image-compare/`` is a sibling implementation with no authority -- where it is
wrong, the Python is right and the divergence is recorded (see
``test_scoring_parity.py``). Here the authority is not the TypeScript either:
it is **the approved goldens already on disk**, which are keyed by this digest.
Change the separators and every reviewed golden is orphaned -- the review UI
reports "no golden approved", a fully reviewed corpus reads as unreviewed, and
someone re-approves a different one. Nothing raises. So these bytes do not get
"fixed"; they are what the stored data already says they are.

How the literals were obtained is a separate question from why they are
binding. Each is a 64-hex literal produced by **running the TypeScript
implementation**: ``sourceHash()`` was extracted verbatim from
``image-compare/core/extraction.ts`` (lines 71-85) into a thin ``node``/``tsx``
harness and fed these exact cases. They are deliberately not derived from the
Python implementation under test, which would make the assertions tautological,
and not hand-computed. The TypeScript was the convenient independent oracle for
*transcribing* a format both sides already agreed on; it is not the reason the
format cannot move.

What they pin: the separators are Python's ``json.dumps`` *defaults* -- ``', '``
between items, ``': '`` after a key -- not the compact ``separators=(",", ":")``
that capture-side descriptors elsewhere in this SDK use.
"""

from __future__ import annotations

import hashlib
import json

from catalyst_data_sdk.benchmark.reports import source_hash

C1 = "Ada Lovelace met Charles Babbage in London."
C2 = "Grace Hopper — trabajó en el Mark I; año: café."
C3 = "Alan Turing joined Bletchley Park."
C2_EMOJI = C2 + " \U0001f600"
RUN = "2026-12-23-parity"
NON_ASCII_RUN = "niño-run-é"


def test_non_ascii_corpus_digest_is_exact():
    """Three chunks, one of them non-ASCII, all with text: the corpus branch."""
    chunks = [{"id": "c1", "text": C1}, {"id": "c2", "text": C2}, {"id": "c3", "text": C3}]
    assert source_hash(RUN, chunks) == "c4edd078252422ce84c8bf010e212cf1bda280c5a6ed750250518eb4aa097b91"


def test_empty_chunk_text_mixes_the_run_id_in():
    """The other branch: any empty chunk text prepends the quoted run id."""
    chunks = [{"id": "c1", "text": C1}, {"id": "c2", "text": ""}, {"id": "c3", "text": C3}]
    assert source_hash(RUN, chunks) == "f4c5d3013c9eada10240edf6e9c3bd2c3b887cb631a2365d229b70501109a87a"


def test_astral_plane_and_non_ascii_ids():
    """Surrogate pairs and a non-ASCII chunk id and run id, corpus branch.

    An emoji is two UTF-16 code units in JavaScript and one code point in
    Python; both sides must escape it as the same ``\\ud83d\\ude00`` pair.
    """
    chunks = [{"id": "año", "text": C2_EMOJI}]
    assert source_hash(NON_ASCII_RUN, chunks) == "487f9e46f88bd0f1338fcb4470f0435bd53fb20749a9c0e4d13f232a4b52bdd3"


def test_astral_plane_and_non_ascii_ids_run_mixed_branch():
    chunks = [{"id": "año", "text": ""}]
    assert source_hash(NON_ASCII_RUN, chunks) == "8254210dee122e52c2f0568b9bd75ca0477b3711e43ac22838137a7f20661466"


def test_no_chunks_hashes_the_empty_corpus():
    """``[].every(...)`` is true in JavaScript and ``all([])`` is true in Python."""
    assert source_hash("empty", []) == "4f53cda18c2baa0c0354bb5f9a3ecbe5ed12ab4d8e11ba873c2f11161202b945"
    assert source_hash("empty", []) == hashlib.sha256(b"[]").hexdigest()


def test_the_run_id_only_participates_in_the_empty_text_branch():
    full = [{"id": "c1", "text": C1}]
    assert source_hash("one", full) == source_hash("another", full)
    blank = [{"id": "c1", "text": ""}]
    assert source_hash("one", blank) != source_hash("another", blank)


def test_compact_separators_would_change_the_digest():
    """The exact mistake the literals above exist to catch.

    ``descriptor()``-style compact separators produce a different digest for the
    same corpus. If this ever stops being true, the default separators have been
    replaced with the compact ones and every approved golden is orphaned.
    """
    chunks = [{"id": "c1", "text": C1}, {"id": "c2", "text": C2}]
    compact = json.dumps(
        [{"id": c["id"], "text": c["text"]} for c in chunks],
        sort_keys=True,
        separators=(",", ":"),
    )
    assert hashlib.sha256(compact.encode()).hexdigest() != source_hash(RUN, chunks)


def test_default_separators_reproduce_the_digest():
    """A cross-check on the format, independent of the literals.

    ``json.dumps(..., sort_keys=True)`` with Python's default separators over
    the same rows is what the TypeScript reproduces by hand. If the two ever
    disagree, the byte format has drifted.
    """
    chunks = [{"id": "c1", "text": C1}, {"id": "c2", "text": C2}, {"id": "c3", "text": C3}]
    default = json.dumps([{"id": c["id"], "text": c["text"]} for c in chunks], sort_keys=True)
    assert hashlib.sha256(default.encode()).hexdigest() == source_hash(RUN, chunks)
