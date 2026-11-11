# N130 urllib3 2.8.0: what the VLM transport relies on

- **Source:** the installed package `urllib3` 2.8.0 in the project `.venv` (`_request_methods.py` lines 54-110, `poolmanager.py` lines 425-510 and 661-673, `connectionpool.py` log calls at lines 247, 295, 333, 550, 874, 941, 973, 1081, `exceptions.py` lines 18-142)
- **Class:** source-verified (read from the installed source on 2026-11-11)
- **Checked:** 2026-11-11
- **Used in:** src/curation/vlm/transport.py, tests/vlm/test_vlm_transport.py

## What this project relies on

- `PoolManager.request(method, url, body=, headers=, timeout=, retries=, redirect=, preload_content=)`: a `headers` argument **replaces** the pool's headers; `redirect=False` makes the manager return the 3xx response instead of following it, so no header is ever sent to another host (the manager's own cross-host stripping, `poolmanager.py` lines 484-492, is not relied on); `retries=False` disables urllib3's retries, so every attempt is the client's own and is counted by the ledger.
- `urllib3.Timeout(connect=, read=)` sets the two limits; `ReadTimeoutError`, `ConnectTimeoutError` and `NewConnectionError` (a subclass of `ConnectTimeoutError`), `ProtocolError`, `SSLError`, `MaxRetryError` are in `urllib3.exceptions`. `MaxRetryError.reason` holds the underlying error; `urllib3` exception texts contain the URL, never the request headers (the `log.debug` calls above format host, method, URL and status only).
- **The timeout is per socket operation, not per request** (source-verified in `connection.py` and `response.py`, 2.8.0): `Timeout(read=)` is the socket timeout of each `recv`, so a server that sends one byte inside every read timeout keeps a request alive indefinitely. The transport therefore adds a total deadline: a `threading.Timer` that shuts the connection's socket down (`SHUT_RDWR`) and closes it when `timeout_s` has passed since the request began; connections are made by pool classes that register the socket with the deadline and mark the phase reached (`pool_classes_by_scheme`, `HTTPConnectionPool.ConnectionCls`). **Experiment (Windows 11, Python 3.12, loopback, fix round 2):** `shutdown()` from another thread did **not** wake a blocked `recv()` (the reader stayed blocked); `close()` woke a bare socket (`ConnectionAbortedError` after 0.5 s) but **not** a reader created by `makefile()`, which is how `http.client` reads (the file's reference defers the real close); the base class `_socket.socket.close(sock)` woke it (0.5 s). So the deadline calls `shutdown` and the base `close`. On Linux `shutdown()` wakes a blocked `recv()` (documented behaviour, `not_run` here). Experiment: the drip tests in `tests/vlm/test_vlm_transport.py` (a loopback double sending a byte per 50 ms, in the body and in the headers) and the hung-read test end at the deadline. urllib3's own per-read timeout is set to twice `timeout_s` and is only a backstop.
- Response: `response.status`, `response.data` (bytes, read in full when `preload_content=True`), `response.headers` (case-insensitive).

## Not verified

TLS behaviour against a real server, proxy environment variables (a `PoolManager` does not read them; `ProxyManager` is not used), and behaviour on a connection reset after the request body was sent are not exercised here.
