"""congress-wtf — legislative source acquisition.

v0 is STONE CAPTURE ONLY (ADR-0013 §2): raw HTTP responses, content-addressed,
with an observation record per fetch. No bronze, no silver, no spine submission.

This package is a SIBLING of catalyst-spine, never a dependency of it. The arrow is
single-directional (ADR-0013 §5):

    congress-wtf  --->  spine     (at P1, via a GENERATED OpenAPI client)
    spine  --X-->  congress-wtf   never, in either phase
"""

__version__ = "0.1.0"
