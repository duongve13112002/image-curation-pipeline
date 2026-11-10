# N109 moto 5.2.5 `ThreadedMotoServer`: a loopback S3 test double

- **Source:** the installed moto 5.2.5 (`moto/moto_server/threaded_moto_server.py`, read 2026-11-11: constructor `(ip_address="0.0.0.0", port=5000, verbose=True)`, `get_host_and_port()` reads `self._server.server_address`, `stop()` at line 51) and the T-005a fixtures `tests/storage/storage_fixtures.py` and the teardown test in `tests/storage/test_storage_object.py`
- **Class:** source-verified (constructor and `get_host_and_port`); **experiment** for port 0 and for the socket left open after `stop()` (the teardown test failed until the fixture closed it)
- **Checked:** 2026-11-11
- **Used in:** tests/storage (test only), requirements-cpu.txt (test-only block), docs/storage-backends.md (Running against a real store)

## What this project relies on

- **It is a test double, never a real store.** Every object-backend test of the default suite runs against it; the real-store path is `not_run` ([storage-backends](../storage-backends.md#running-against-a-real-store-not_run-so-far)). `moto` is never imported by `src/curation`.
- **Loopback and an OS-chosen port:** `ThreadedMotoServer(ip_address="127.0.0.1", port=0)` binds the loopback interface only; with port 0 the operating system picks a free port and `get_host_and_port()` reports it (no fixed port can collide between parallel test workers).
- **Stop:** `server.stop()` ends the serving thread but in 5.2.5 leaves the listening socket open; the fixture then calls `server._server.server_close()` (a private attribute, hence an assumption tied to this version) and the teardown test shows that nothing listens on the port and no handler thread remains (a bounded 10 s drain).
- **Region:** `create_bucket` with another region than `us-east-1` and no `LocationConstraint` raised `IllegalLocationConstraintException`; the tests use `us-east-1`.

## Not verified

Behaviour on a real store: moto's S3 is an emulation (consistency is immediate, throttling and 503 are injected by tests, not emitted).
