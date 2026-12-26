"""The declarative base, and the naming convention Alembic depends on.

SPEC §2.2 makes Alembic the owner of the PostgreSQL schema. That only works if
constraint names are DETERMINISTIC: without a naming convention, PostgreSQL invents
names for unnamed constraints, Alembic autogenerate cannot match an existing
constraint to a model one, and every `alembic revision --autogenerate` proposes
dropping and recreating constraints that did not change. The migration history then
becomes unreadable and `make migrate` stops being a safe no-op on an up-to-date
database.

So the convention is set once, here, before any model is declared.
"""

from __future__ import annotations

from sqlalchemy import MetaData
from sqlalchemy.orm import DeclarativeBase

#: Deterministic constraint names. `ix`/`uq`/`ck`/`fk`/`pk` prefixes, then the table,
#: then the columns — so a constraint's name says what it constrains, which is most of
#: the diagnostic value when one fires in production.
NAMING_CONVENTION = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_N_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


#: JSONB column types. `object` rather than `Any` so a reader must narrow before using
#: a value: SPEC §10.1 allows JSONB for "validated variable qualifiers, selectors,
#: interpretation metadata, and envelopes", and the validation happens at the
#: application boundary — the ORM must not imply it already did.
JsonObject = dict[str, object]
JsonArray = list[object]
