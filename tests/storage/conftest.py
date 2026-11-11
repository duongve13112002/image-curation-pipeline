"""pytest entry point of the storage tests: the fixtures live in `storage_fixtures.py`."""

from storage_fixtures import (  # noqa: F401  (fixtures are found by name in this namespace)
    moto_endpoint,
    object_store,
    object_values,
    posix_store,
    posix_values,
    root,
    store,
)
