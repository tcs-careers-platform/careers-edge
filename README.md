# careers-edge

Portal login, session revocation and the browser API.

The gateway validates portal-specific cookies in its private session database. It creates short-lived audience-specific tokens and forwards only selected headers. It translates the existing browser commands into service calls. Neither tickets nor model calls are on the normal dashboard read path. Use the session and login interfaces only with synthetic users.

## Local development

Use Python 3.12. The following commands run from this repository root.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.lock
make test
make contract
```

The Docker build context is this directory only. Run `docker build -t careers-edge:dev .` for an isolated build. To run with other locally released images use `make dev SERVICE=edge` in careers-platform. Use the same version of the contracts across development and CI. The provider contract lives in contracts/openapi.json. Run make contract after a deliberate interface change, review compatibility, then run make test. Supply environment variables through the runner. Do not use placeholder values as keys.

Owner group — identity. Review changes through a pull request with a passing test and build. Update CODEOWNERS with actual team handles before enabling hosted review rules. Keep synthetic test data separate from real applicant information.
