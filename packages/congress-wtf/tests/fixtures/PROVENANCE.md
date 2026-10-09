# Fixture provenance

Every byte in this directory is a **real capture from a live source**, taken on
**2026-10-08** with `curl`. Nothing here is synthesised. There are no invented votes,
no invented members, and no plausible-looking fake government data — the only
non-captured files are the `*.headers.json` sidecars, which transcribe real response
headers and label exactly what was elided.

`tests/test_fetch.py` serves these through `httpx.MockTransport`, so the test suite
makes no network call. The fixtures are what keep that true while still exercising
the real `httpx` request/response path.

## `clerk_house_roll700_error_200.xml` — the 200-with-an-error-body

```
curl -sS -D - -o err_body.bin https://clerk.house.gov/evs/2025/roll700.xml
```

- **HTTP 200**
- 65 bytes
- `content-type: application/xml; charset=UTF-8`
- sha256 `91c3a1d639d5d099747072c415b996a9e9c6019ffbf3fe4b193c47e04b484c0d`

Body, in full:

```xml
<xml>Error sanitizing file "roll700.xml". Please try again.</xml>
```

This is the single most important fixture here. Three things a careless acquirer
would treat as proof of success are all present: a 200 status, an XML content type,
and a **well-formed XML body**. `roll999.xml` returns the byte-identical response, so
this is the generic answer for any roll that does not exist, not a transient glitch.
Only a check for the required root element rejects it — see `fetch.HOUSE_ROLLCALL_VOTE`.

### Correction to the audit record

The audit that commissioned this work recorded the body as **82 bytes**. The live
response is **65 bytes**, verified by `content-length: 65`, `curl -w %{size_download}`,
`wc -c`, and an `xxd` dump ending at offset `0x40`. The body *text* in the audit is
exact; the byte count is not. The fixture is the measured 65 bytes.

## `clerk_house_roll023_success_200.xml` — the genuine success

```
curl -sS -D - -o b_r023.xml https://clerk.house.gov/evs/2025/roll023.xml
```

- **HTTP 200**
- 94,390 bytes
- sha256 `7d44ca7cded3649d57ee1048fd5431306127c1da9a118847dd709e45390a4186`
- A real House roll-call vote document: `<rollcall-vote>` root, 119th Congress.

Committed whole rather than trimmed, deliberately: a truncated XML document is not a
document, and a truncated-then-reclosed one would be invented data. It is large
because a roll call lists every voting member — which is also why it sits well above
`COMPRESS_THRESHOLD_BYTES` and therefore exercises the store's zstd branch on the
success path.

`roll001.xml` (96,432 bytes) and `roll003.xml` (94,674 bytes) were also captured and
are *not* committed; one real success fixture is enough and three would be 285KB.

## `raw_githubusercontent_304.headers.json` — a real 304

```
# 1. unconditional, to learn the validator
curl -sS -D - -o /dev/null \
  https://raw.githubusercontent.com/unitedstates/congress-legislators/main/legislators-current.yaml
#    -> HTTP 200, 1,081,187 bytes,
#       etag: "313a16b1dd1d07726f37fda6d1e0c5b10b69e4e5513e929bb60f255521a34ee6"

# 2. conditional, with that validator
curl -sS -D - -o b_gh304.bin -H 'If-None-Match: "313a16b1..."' <same url>
#    -> HTTP 304, size_download=0, and curl created NO output file
```

**Why this host and not a `.gov` one.** `clerk.house.gov` sends neither `etag` nor
`last-modified` and sets `cache-control: no-store`, so no conditional request to it
can ever produce a 304 — a real 304 is not obtainable from it at any effort. The
`unitedstates/congress-legislators` repository on `raw.githubusercontent.com` is a
source this package genuinely polls (it is the `legislators-current.yaml` whose
change rate — 23 of 8,928 hourly slots over 372 days — is the measurement behind the
observation-log durability argument), and it serves a strong ETag and honours it.

The body is not committed because **there is no body**: a 304 has none, and the
1,081,187-byte 200 response is not what the fixture is for. The zero-byte body is the
property under test.

## What was NOT captured, and so is not tested from a fixture

- **A real `senate.gov` 403 under concurrency.** Reproducing it means deliberately
  hammering a government host from six workers, which is the behaviour this package
  exists to prevent. The 403 path is driven by a `MockTransport` returning 403 —
  synthetic, and labelled as such in the test. `https://www.senate.gov/legislative/LIS/
  executive_calendar/xml/executive_calendar.xml` was fetched **once** during this work
  and returned a 302 to a canonical path; that single observation is why
  `fetch.build_client` follows redirects.
- **A transport error.** Driven by a `MockTransport` that raises `httpx.ConnectError`.
  Synthetic by necessity — an injected exception is the honest way to test an
  exception path.

## The `congress-legislators` fixtures — real byte PREFIXES, labelled as such

Added 2026-10-09 for `tests/test_congress_legislators.py`, which exercises the live
pipeline's whole path (conditional fetch → content validation → stone store → snapshot
directory → `intake-manifest.json`) with `socket.connect` patched to raise.

The three live files total **1,436,972 bytes**, which is not a reasonable thing to commit
to exercise a code path. So each fixture is a **byte-exact PREFIX of the real file, cut at
a top-level item boundary** — never a trimmed-and-reclosed document, and never synthesised.
A YAML sequence truncated between items is a genuine subset of the real sequence: every
committee, roster and member in these files is real, the fields are unaltered, and nothing
was added. What is lost is the tail, and that is stated here rather than implied.

The source files are the three committed under
`docs/grounding/authorities/congress-legislators/`, retrieved `2026-10-05T20:48:57Z`,
whose digests the seed `intake-manifest.json` declares. The `source_sha256` values below
were recomputed from those bytes and match that manifest exactly.

| fixture | source file | source bytes / sha256 | prefix bytes / sha256 | cut after |
| --- | --- | --- | --- | --- |
| `congress_legislators_committees_prefix.yaml` | `committees-current.yaml` | 63,366 · `3885591df90465f004695444aca47db88188471542cb35cf8a88f24c8649b4b4` | 5,429 · `b03297b6b9b68eb9349a9a66416231673aaea9d85b5556e79f2e30c1b9bc98dd` | 3 parent committees |
| `congress_legislators_membership_prefix.yaml` | `committee-membership-current.yaml` | 292,419 · `f07d5156772ec91bcd6b8c4d36580589aedbcf7eea3249019776ad46c81e9c98` | 2,687 · `9162b2babc834c220b4aa53a63b8a33ea0c058944f8acf67ebf04ccd287ae9ae` | 2 rosters |
| `congress_legislators_legislators_prefix.yaml` | `legislators-current.yaml` | 1,081,187 · `bd32e62b1c89e9585e4ec49df5676563510e9435d779c061ff50139833f73a49` | 5,049 · `6229fd3ecf37d19d394113dc7e46e539b362ef8e8169dc015c9588f0dec6ba56` | 2 members |

**Consequence worth knowing.** A prefix cannot satisfy the real `min_bytes` and
`min_records` floors declared in `congress_wtf.congress_legislators.SOURCES` — that is
what those floors are FOR. So the end-to-end tests build scaled-down `SourceFile`
declarations around these fixtures, and the real declarations are asserted separately:
every `require_substrings` marker of each real policy is checked to be PRESENT in that
file's prefix and every `reject_substrings` marker ABSENT, which is a real property of
the real policy against real bytes and needs no full file.

## `github_commits_committees_current.json` — the real commits API response

```
curl -sS -D - -H 'accept: application/vnd.github+json' \
  'https://api.github.com/repos/unitedstates/congress-legislators/commits?path=committees-current.yaml&per_page=1'
```

Captured **2026-10-09**, unauthenticated. Committed **whole and unedited**, 3,991 bytes,
sha256 `6e0cc8647ef567e3ddea7f94c328b47a5c6e4f88e176ce377a3b88d136f4cb71`.

- **HTTP 200**, `etag: W/"bbb121108a61b8c60aa942dbddb8b19f5a0a55ec0fab2cd2bb04e3321e5a6a1f"` (WEAK)
- `cache-control: public, max-age=60, s-maxage=60`
- `x-ratelimit-limit: 60`, `x-ratelimit-resource: core`
- `commits[0].sha` = `46b3d1480d8987b31761df9968d67400191e99d7`
- `commits[0].commit.committer.date` = `2026-09-02T17:40:14Z`

This is the fixture behind `as_of`. It contains real names and real email addresses of
the repository's committers, because that is what the endpoint returns and editing them
would make the fixture a fabrication; the data is public and is already in the
repository's git history.

Two measurements taken alongside it, and both are recorded in
`fetch.HOST_POLICIES["api.github.com"]`:

- a conditional request carrying that weak ETag returned **HTTP 304, size_download=0**,
  so the endpoint honours `If-None-Match`;
- the 304 **still consumed a rate-limit unit** (`x-ratelimit-remaining` 58 → 57), so the
  conditional saves bandwidth and not quota.

## `raw.githubusercontent.com`'s 404 — measured, not committed

There is no fixture file because the body is 14 bytes and is quoted in full here.
MEASURED 2026-10-09, four ways — a missing filename, a typo'd filename
(`committees-current.yam`), a missing repository, and a missing branch — all four
returned:

```
HTTP/2 404
content-type: text/plain; charset=utf-8
content-length: 14

404: Not Found
```

So this host, unlike `clerk.house.gov`, returns an **honest status code** for a missing
path. `congress_legislators.NOT_FOUND_MARKER` rejects that body anyway, and the test
suite drives it through a MockTransport that returns it with a **200** — the case the
status code would get wrong.
