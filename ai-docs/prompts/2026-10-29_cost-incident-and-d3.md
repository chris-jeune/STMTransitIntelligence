# Prompts: October cost incident, speed layer off S3, D3 deck

Session log: [`../sessions/2026-10-29_cost-incident-and-d3.md`](../sessions/2026-10-29_cost-incident-and-d3.md)
Tool: Claude Code (desktop app). Author of the prompts: Christian (Team AJC).

Prompts are **verbatim**, typos included. Only prompts that produced a file now in the repository or brought
technical content are kept. The numbers count every prompt of the session in order, so gaps are prompts left
out: the D3 deck (not in the repo), status questions, commit/push and PR instructions. Prompts typed while the
AI was working count as well.

**P1**
> What are the D3 presentation requirements? also check the state of the code. are we deployed on AWS?

**P3**
> stop the EC2 instance now, check the code and see where we can cut costs and improve things

**P4**
> Ask jeff first. reduces the speed of s3 writes somehow. i thought we did that already

**P5**
> slow the stream trigger to 5 minutes a day and then do option a

**P11** (typed while viewing the D3 deck)
> For S3 change the update to once per few hour or per day. boot up the server for demo

**P14**
> alright change poller to every 30 minute and push

**P17**
> update ec2 now please. money is involved we dont have any cd
