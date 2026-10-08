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
