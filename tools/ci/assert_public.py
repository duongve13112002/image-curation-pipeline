"""First check of every CI job: fail fast unless the repository is public (decision 75).

The `github` context has no visibility field, so this reads `visibility` from the REST "Get a repository"
endpoint with the automatic workflow token (read permission only; no created secret). The API base and the
repository come from the run's environment (GITHUB_API_URL, GITHUB_REPOSITORY); the token from GITHUB_TOKEN,
which the workflow maps from `github.token`. Standard library only.

Usage: python tools/ci/assert_public.py --timeout <seconds>
Exit 0: public. Exit 1: not public or the API answered with an error. Exit 2: environment or usage problem.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request

# Protocol-bound: the media type the REST documentation recommends for this endpoint.
ACCEPT = "application/vnd.github+json"
REQUIRED_ENV = ("GITHUB_API_URL", "GITHUB_REPOSITORY", "GITHUB_TOKEN")


def fail(message: str, code: int) -> int:
    # `::error::` is the workflow command that marks the line as an error annotation in the run summary.
    print(f"::error::{message}", flush=True)
    return code


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Fail unless the repository is public.")
    parser.add_argument("--timeout", type=float, required=True, help="HTTP timeout in seconds")
    args = parser.parse_args(argv)
    if not args.timeout > 0:
        return fail("--timeout must be a positive number of seconds", 2)
    missing = [name for name in REQUIRED_ENV if not os.environ.get(name)]
    if missing:
        return fail(f"missing environment variable(s): {', '.join(missing)}", 2)
    url = f"{os.environ['GITHUB_API_URL'].rstrip('/')}/repos/{os.environ['GITHUB_REPOSITORY']}"
    request = urllib.request.Request(
        url,
        headers={
            "Accept": ACCEPT,
            "Authorization": f"Bearer {os.environ['GITHUB_TOKEN']}",
            "User-Agent": "ci-visibility-check",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=args.timeout) as response:
            data = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return fail(f"repository lookup failed: HTTP {exc.code}", 1)
    except (urllib.error.URLError, TimeoutError, ValueError) as exc:
        return fail(f"repository lookup failed: {type(exc).__name__}", 1)
    visibility = data.get("visibility") if isinstance(data, dict) else None
    if visibility != "public":
        return fail(
            f"repository visibility is {visibility!r}, not 'public': CI runs only inside the PM's "
            "visibility window (python tools/ci/gh_ci.py run; see tools/ci/README.md)",
            1,
        )
    print("repository visibility: public", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
