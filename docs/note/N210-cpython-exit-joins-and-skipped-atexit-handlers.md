# N210: CPython interpreter exit joins every executor worker and non-daemon thread without a timeout; `os._exit` skips `atexit`

Class: **source-verified** (installed CPython 3.12.10, the base interpreter's `Lib` directory named by `pyvenv.cfg` `home`; the project `.venv` reads it, `pyvenv.cfg` `version = 3.12.10`). Site-package claims: source-verified in the project `.venv`. Not measured on Linux (the same pure-Python files ship on every platform; assumption for other CPython builds).
Used by: T-HANG G1 and the abandoned-worker exit (`src/curation/cli/main.py` `_hard_end` and the `teardown.abandoned()` branch), `src/curation/teardown.py` (`await_settled`, `_ABANDONED`).

## Claims

1. `concurrent/futures/thread.py:23-31` `_python_exit` sets `_shutdown`, puts `None` on every work queue in `_threads_queues`, then calls `t.join()` with no timeout on every worker still tracked in `_threads_queues` (`:15`, a `weakref.WeakKeyDictionary` keyed by the worker thread, filled at `:205`), an abandoned executor's workers included; `:37` registers it with `threading._register_atexit`, not `atexit`.
2. `concurrent/futures/thread.py:198` workers are `threading.Thread(name=..., target=_worker, ...)` with no `daemon` argument, so they inherit the creating thread's daemon flag (`threading.py:885`, `daemon=None`): from the main thread or any non-daemon thread they are non-daemon.
3. `threading.py:1575-1625` `_shutdown` (run by the interpreter at a normal exit, a `sys.exit` or an uncaught exception in the main thread) first calls every `_threading_atexits` entry in reverse (`:1593`, so claim 1 runs here), then acquires each non-daemon thread's shutdown lock with a plain `lock.acquire()` (`:1624`): no timeout. A worker or non-daemon thread blocked forever keeps the process alive forever.
4. Consequence: re-raising a non-`SystemExit` exception at the hard entry, or returning normally after a teardown cutoff abandoned an executor task, ends the process only when every stuck worker returns. `os._exit` is the only bounded end.
5. `os._exit` runs no `atexit` handler. Handlers registered by the stdlib and by libraries on the run path, which are skipped:
   - `logging/__init__.py:2281` `atexit.register(shutdown)`; `shutdown` (`:2245-2265`) takes each handler's lock with `h.acquire()` (`:968-973`, a plain `RLock.acquire()`: no timeout), flushes and closes every handler in `_handlerList`; `Handler.close` takes the module `_lock` (`:1058`, `:232-241`, no timeout). So a handler held by another thread or blocked on its stream blocks `shutdown` forever. The project runs `logging.shutdown` on a disposable lane, waited for only until the published cutoff, on two `cli/main.py` hard-entry branches: the crash branch (`_hard_end`) and the abandoned-worker branch (`teardown.abandoned()`). It then exits whether the flush ended or not (T-HANG fix round 1, F1). The unsettled-child `_exit(status)` branch flushes nothing.
   - `multiprocessing/util.py:365` `_exit_function` (finalizers, terminating daemonic children, joining non-daemon children): children are swept by `cancel.children` before the exit.
   - `weakref.py:573` `finalize._exitfunc`, registered on the first `weakref.finalize` with `atexit=True`.
   - `concurrent/futures/process.py:112` its own `_python_exit` (threading atexit, as claim 1).
   - `pyarrow/fs.py:70` `ensure_s3_finalized` (S3 file system finalization), when `pyarrow.fs` is imported.
   - `PIL/Image.py:4045` `core.clear_cache` (memory cache release).
   - `src/curation/` registers none (`rg atexit src` finds only the comments of `cli/main.py`).
