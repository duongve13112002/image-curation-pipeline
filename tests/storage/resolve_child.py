"""Child process of test_storage_keys_race: resolves legal keys while its siblings create the same parents.

Usage: resolve_child.py <root> <rounds> <start file>. Prints the number of refused keys (0 expected).
"""

import os
import sys
import time
import uuid
from pathlib import Path

from curation.storage.errors import StorageKeyError
from curation.storage.keys import local_path

root, rounds, start = Path(sys.argv[1]), int(sys.argv[2]), Path(sys.argv[3])
deadline = time.time() + 60
while not start.exists() and time.time() < deadline:
    time.sleep(0.001)
refused = 0
for r in range(rounds):
    key = f"registry/storage/run-{r}/{uuid.uuid4().hex}.json"
    try:
        path = local_path(root, key)
    except StorageKeyError:
        refused += 1
        continue
    os.makedirs(path.parent, exist_ok=True)  # the sibling that gets here first creates the shared parent
print(refused)
