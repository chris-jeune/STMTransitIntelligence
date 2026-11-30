# Prompts: baselines granularity, test data for the API, pooled anomaly baselines

Session log: [`../sessions/2026-10-22_baselines-and-test-data.md`](../sessions/2026-10-22_baselines-and-test-data.md)
Tool: Claude Code (desktop app). Author of the prompts: Christian (Team AJC).

Prompts are **verbatim**, typos included. Only prompts that produced a file now in the repository or brought
technical content are kept. The numbers count every prompt of the session in order, so gaps are prompts left
out: status questions, explanations, uploads, commit/push and git housekeeping. Prompts typed while the AI was
working count as well.

**P1**
> alrigth what are the baselines granularity options. i want to start the poller and the spark job so jeff has some data to tst his api with

**P3**
> I ran aws login --profile stm. Go ahead and fill the DynamoDB tables for Jeff.

**P5**
> i want to highlight something: this is a student project. so everything has to remain with free tiers. so any solutions yiu have for the baseline thing has to remain within the free thing. it doesn't matter if it not perfect. if to remain fre we have to change things with our metrics so be it

**P20**
> what is the current baseline granularity? we can afford a few cents

**P21**
> what the hell I want A but with anomalies. is that possible?

**P22**
> build it that way and have it be rewritten weekly. im afraid that the issue is that it will never have enough sample which is more than 30. should we increase the retention to 2 months instead of 28?

**P24** (sent with a reply button)
> Use a 56-day window: set the default to 56, curated lifecycle to 63 days and raw to 2 days.

**P32** (sent with a reply button)
> Merge origin/main into contract-service-update, keep both sides of requirements-dev.txt with pytest listed once and boto3 loosened to >=1.40, run the tests, commit and push to Jeff's branch.
