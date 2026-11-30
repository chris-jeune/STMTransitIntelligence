# Prompts: new AWS project, CD, canary facade, v2 tool choice, rollback demo

Session log: [`../sessions/2026-11-23_new-aws-project-cd-canary.md`](../sessions/2026-11-23_new-aws-project-cd-canary.md)
Tool: Claude Code (desktop app). Author of the prompts: Christian (Team AJC).

Prompts are **verbatim**, typos included. Only prompts that produced a file now in the repository or brought
technical content are kept. The numbers count every prompt of the session in order, so gaps are prompts left
out: status and "what's left" questions, AWS sign-in, push/PR/merge instructions, SwaggerHub clicks, the final
report (not in the repo), the demo runbook and this logging request. Prompts typed while the AI was working
count as well.

**P1**
> Check at the remote branch things have been updated. tell me what is there left to do for this project (including my parts) the aws project got shutdown because we ran out of credits. we were only able to extract data from dynamo db

**P5**
> I also want you to work on things for the whole project not just my parts

**P6**
> not yet. we need to run some tests and create unit tests

**P7** (with the updated course project description attached)
> @"E:\Téléchargements\Project_Description-Fall2026_Updated.pdf"
> compare the current state of things to the project requirements

**P12**
> lets try closing as much loose ends as possible. check the current state of AWS

**P14**
> We still have no CD. can we tackle that

**P15** (answer to the AI's choice: CloudFormation-driven CD or code-only CD)
> Option A

**P16** (deploy the `transit-cd` stack)
> Deploy it

**P26**
> I am trying to deploy it to swaggerhub but it says:
> Note: "Try it out" is disabled because no servers are specified in the "servers" array.
> Please see: [info on OAS3 servers](https://swagger.io/docs/specification/api-host-and-base-path/)

**P29**
> is there a way to block the api call with a specific key or code or smtg

**P31**
> what other security features could we add?

**P32** (picks from the AI's numbered list)
> Yes, 1, 3, 4, 5

**P34**
> Then you need to to an audit for the current state of things and you need to make sure the costs are minimal and the loose ends are tied up

**P35**
> Things have to rely on free things as much as possible. this is a school project

**P36** (start the API key, URL and CORS branch)
> Start it

**P37**
> also have the qween model choose the tools itself do not use bedrock

**P38**
> apparently the model was uploaded to the ECR image. why do we have an issue fetching the model on the CD.

**P40**
> #19 has conflicts

**P46**
> run the canary once the deploy passes. also help me with the swagger hub i already imported the api over there

**P49**
> delete the merged branches and update CLAUDE.md status

**P53** (bump the contract version to SwaggerHub's 0.2.0)
> Yes, bump it

**P54** (with the team's report draft attached; led to the UML fixes)
> @"E:\Téléchargements\COEN 6313 Final Report Depo.docx"
> Here is the final report we started on it. add the necessarry diagrams and my parts genereated in the artificat to it. some diagrams can be found in the repo

**P55**
> in the api, there is no way to send prompts(for AI agent). is that normal?

**P58** (run the rollback demo)
> Yes, run it

**P59**
> fix the contract and the transit-streaming stack issues

**P61** (count HTTP 5xx in the availability check)
> Yes, fix it

**P62**
> merged everything, deploy and rerun the rollback demo

**P63** (cap the error rate at 100%)
> Yes, fix it
