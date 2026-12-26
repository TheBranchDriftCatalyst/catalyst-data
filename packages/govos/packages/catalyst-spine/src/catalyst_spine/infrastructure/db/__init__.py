"""PostgreSQL persistence: the ORM models, generated constraints, and Alembic access.

This file is not ceremonial. Without it the directory is an implicit NAMESPACE package,
which resolves fine from a source checkout and FAILS in the built wheel — so the API
and projector containers would start and then raise `ModuleNotFoundError` on their first
database import, while every local test passed.

Caught by `make test-spine-isolated`, which installs the wheel into a throwaway
environment. That target was itself vacuous until last session (a uv workspace shares
one `.venv`, so the "isolated" run still imported the package it excluded), and this is
the first real defect it has found since being fixed.
"""
