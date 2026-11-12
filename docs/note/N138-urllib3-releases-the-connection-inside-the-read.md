# N138 urllib3 2.8.0 puts the connection back into the pool inside `resp.read()`, and a pooled connection with a closed descriptor fails the next request

- **Source:** the installed `urllib3` 2.8.0 in the project `.venv`, read raw at `response.py:810-815` (`release_conn`), `response.py:957-976` (`_error_catcher`, its `finally`), `response.py:1309-1319` (`close`), `connectionpool.py:262-298` (`_get_conn`, `is_connection_dropped`), `connectionpool.py:300-334` (`_put_conn`) and `connectionpool.py:855-870` (error path); plus a reproduction (T-012c).
- **Class:** **source-verified** for the code reading, **experiment** for the reproduction (Windows 11, Python 3.12.10). **Not verified:** Linux, other urllib3 versions (N130 holds the other facts the transport relies on).
- **Checked:** 2026-11-12
- **Used in:** src/curation/vlm/transport.py (`_Deadline.hold`, `let_go`, `released_clean`, `_hand_back`), tests/vlm/test_vlm_transport.py

## Facts

| Item | Result |
| --- | --- |
| When the connection is released | `HTTPResponse._error_catcher` ends with `if self._original_response and self._original_response.isclosed(): self.release_conn()`. With `preload_content=False`, the read that reaches the end of the body therefore puts the connection back into the pool **inside `resp.read()`**, before the caller can look at the response again |
| What `release_conn` does | `self._pool._put_conn(self._connection)` and `self._connection = None`; a later `resp.close()` finds no connection to close |
| Reuse of a pooled connection | `_get_conn` calls `is_connection_dropped(conn)`; for a connection whose socket the timer closed with `_socket.socket.close` (descriptor -1) that call raises `ValueError: file descriptor cannot be a negative integer (-1)`, which the transport maps to `TransportError("connection")` |
| The error path | on an exception `urlopen` closes the connection and puts `None` back into the pool, so a late timer can only touch a connection object that nobody else owns |
| Reproduction | a timer double whose `cancel()` fires the deadline (after the client's expiry check, before the connection is handed back by the client's `finally`): request 1 returns 200, request 2 on the same connection fails as `connection`; request 3 succeeds. A first fix that closed the response in `post`'s `finally` did not help, which is how the early release was found |

## Consequence

The timer must not touch a connection that has gone back to the pool (it could also be in use by another request of the same pool). `_Deadline` keeps `conn` under a lock only while the request holds it; both pool classes override `_put_conn` so the watch lets go of the connection at the moment it is handed back. **The pooled connection is left untouched** when the deadline fires after the hand-back (a timer that fires in the gap before `cancel` closes nothing); the pool receives a properly closed (`conn.close()`) connection only when the deadline had already shut the socket before the hand-back.

`let_go` records, under the lock `fire` takes, whether the deadline had fired before it (`released_clean = not fired`). Because urllib3 releases the connection only once the body is complete, a hand-back that precedes the deadline means the read was complete: `post` then returns the answer (the call is counted) instead of raising `read_timeout`. A deadline that fired before the hand-back may have cut the read, so the request still ends as `read_timeout` (the conservative side, R-001: a cut body can look like a clean end of a body without a length). Tests fire the deadline at each of the two orders by wrapping `_hand_back` (no sleep, no timer thread).
