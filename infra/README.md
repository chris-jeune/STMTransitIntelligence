# infra — Owner: Anuli

docker-compose (EC2 + local dev with DynamoDB Local and MinIO), API Gateway canary configuration,
CloudWatch agent / dashboard / alarms, S3 lifecycle rules, IAM roles.

CloudFormation stacks (`aws/cloudformation/`), deployed in this order:

- `transit-budget.yaml` — **first, before anything costs money**: monthly budget ($15 by default; it replaces the
  console budget "COEN 6313 Project", which only emails one person and has no daily budget) (alerts at 50 / 80 / 100%
  actual and 100% forecast), a $2 daily budget and cost anomaly detection, emailing up to three addresses
  (`Email1`–`Email3`). A monthly budget alone missed the $25/day S3 leak of Oct 2026 for four days.
- `transit-shared.yaml` — VPC, the 9 DynamoDB tables (`transit-` prefix), the data bucket.
- `transit-ecr.yaml` — image repositories. `transit-streaming.yaml` — the pipeline EC2 and its compose file.
- `transit-cd.yaml` — once, by a team member (`--capabilities CAPABILITY_NAMED_IAM`): the `transit-cfn-deploy`
  role that deploys the API stacks, and the policy that lets the GitHub deploy user use it (see
  `.github/workflows/README.md`).
- `transit-lambdas.yaml` — v1 (`transit-api-v1`, zip) and v2 (`transit-api-v2`, image), each with its own role
  and 14-day log group, tagged `version=v1/v2`. Deployed by `deploy-api.yml`; `FaultInject` (or
  `scripts/canary.py fault on|off`) makes v2 fail for the rollback demo.
- `transit-api.yaml` — the strangler facade: one REST API stage (only `GET /routes/{route_id}/reliability` → Lambda, so `/_whoami` stays private;
  it requires an `x-api-key` header, limited by the `transit-api` usage plan to 10 requests/s and 20,000 a day,
  and answers CORS preflights itself) whose stage variable
  `lambdaName` picks v1; the stage canary overrides it to v2 for `PercentTraffic` of requests. Also the
  `transit-canary` dashboard (requests, error %, p95, gateway 5xx, alarms) and two alarms on v2 (errors > 2%,
  p95 > 5 s over 5 min; optional email). Deploy after both Lambdas exist; shift traffic with
  `scripts/canary.py`, not by redeploying. The key's value never goes in the repo; read it with
  `aws apigateway get-api-key --api-key <ApiKeyId output> --include-value`. Changing a method needs a new
  `AWS::ApiGateway::Deployment` logical id, or the stage keeps serving the old one.
