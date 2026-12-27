# Sprint 17 review: serving

27 December 2026 · Branch `sprint-17-serving`

**Goal:** the API is ready for another system to rely on.

| D13 | Result | Evidence |
|---|---|---|
| Typed responses | Every endpoint returns a declared model; a field that is not declared cannot be served | `src/pa/api.py`; contract tests in `tests/test_api.py` |
| Rate limit | 120 requests a minute per address, then 429 with the seconds to wait | Tests; flood of the container in `scripts/check_image.py` |
| Audit log | One JSON line per data request, also a refused one | Tests; read back from the container's log |
| Readiness check | `/ready` gives 503 and names the failed check | Tests with a missing key, missing file, damaged file and failed quality report |
| Latency target: 95th percentile under 500 ms, 10 clients | 31 ms in the local container | Load test below |

Security headers are on every response, and `/docs` is closed unless `PA_API_DOCS=1`.

## Load test

Ten clients for 10 seconds, each asking for the next thing as soon as it has an answer. `python scripts/check_image.py`, on one laptop, 27 December 2026.

| Requests | Failed | Per second | Median | 95th percentile | Slowest |
|---|---|---|---|---|---|
| 4,134 | 0 | 413 | 23 ms | 31 ms | 195 ms |

The rate limit is raised for this test, because all ten clients share one address. Client and server ran on the same machine, so network time is not included.

## An audit line

```json
{"time": "2026-12-27T09:53:55.489+00:00", "level": "INFO", "logger": "pa.api", "message": "data request", "request_id": "e07a8a42e89044989bf3690409220b9f", "client": "10.0.0.5",
 "method": "GET", "route": "/kpis/{business_unit}", "business_unit": "Sales",
 "status": 200, "duration_ms": 58.3, "published_run": "20261226T114211Z"}
```

## Found on the way

- An API key with an accented letter caused a server error instead of 401. Fixed and tested.

## Choices

- **The limit is counted before the key is checked,** so it also slows down guessing the key.
- **Nothing the caller typed is logged:** no path, query or key. Someone could ask for `/kpis/<a name>`. The audit line holds the route, and the unit only if it exists.
- **No new package.** The limit and the JSON log are a few lines each.

## Limits

- One shared key: the log shows which address asked, not which person.
- The limit is kept in memory, per copy of the server. Behind a proxy, `FORWARDED_ALLOW_IPS` must be set or all callers share one limit.
- The caller's address can be personal data. Whoever hosts the API must set who reads the log and how long it is kept.
- Not deployed, so HTTPS and the host's own limits are untested.
