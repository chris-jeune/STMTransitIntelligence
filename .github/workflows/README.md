# workflows — Owner: Anuli

GitHub Actions CI/CD (extra feature: Docker + CI/CD). Planned:
- `ci.yml` — run tests against `tests/fixtures/` on every pull request (no STM calls, no secrets needed)
- `deploy.yml` — build and deploy; authenticate to AWS with GitHub OIDC rather than stored keys
