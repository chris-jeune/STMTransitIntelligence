# workflows — Owner: Anuli

GitHub Actions CI/CD (extra feature: Docker + CI/CD).

- `ci.yml` — lint and tests (fixtures only: no STM calls, no secrets) on every pull request and push to main.
- `docker-build.yml` — builds the poller, Spark and v2 images on pull requests (no push).
- `cfn-lint.yml` — lints the CloudFormation templates.
- `deploy-images.yml` — CD for the pipeline: on main, pushes changed poller / Spark images to ECR and updates
  the EC2 server over SSM (skipped while it is stopped).
- `v2-eval.yml` — on PRs touching v2: builds the PR's v2 image (model taken from the deployed one) and runs it in
  a Lambda-sized container on mock data, reports the tools chosen and time per request, fails above 25 s.
- `deploy-api.yml` — CD for the API: on main, runs the API tests, builds v1 (Lambda zip of its own
  dependencies, Linux wheels) and v2 (image; model from S3, else extracted from the deployed image), deploys `transit-lambdas` then `transit-api`
  through the `transit-cfn-deploy` role, and smoke-tests both functions. It never moves canary traffic.

AWS access: the repository secrets `AWS_ACCESS_KEY_ID` / `AWS_SECRET_ACCESS_KEY` belong to the IAM user
`transit-github-deploy` (OIDC providers can't be managed in our project). Its API-deploy permissions come from
`infra/aws/cloudformation/transit-cd.yaml`: it can start the two API stacks only through the deploy role.
