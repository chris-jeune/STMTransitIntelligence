# Prompts: repo review, doc fixes, GTFS archive and transit_core

Session log: [`../sessions/2026-10-16_repo-review-and-doc-fixes.md`](../sessions/2026-10-16_repo-review-and-doc-fixes.md)
Tool: Claude Code (desktop app). Author of the prompts: Christian (Team AJC).

Prompts are **verbatim**, typos included. Only prompts that produced a file now in the repository or brought
technical content are kept; numbers are the original ones, so gaps are prompts left out (reviews, status
questions, commit/push instructions, logging instructions).

**P2** (sent with the app's "Fix them" reply button)
> Fix the doc inconsistencies you listed, and log this Claude Code session in ai-docs.

**P10**
> yes anuli does the containerizing and load test and github action. this has already been determined. you can update the owner TBD

**P11**
> jeff own contracts

**P12**
> i own transit_core and jeff reviews

**P13**
> JeffZhang852 and Nuli-O. you can add the CODEOWNERS for the whole code

**P20** (sent with a reply button)
> Yes, remove the AI-Session trailer step from ai-docs/README.md, but don't commit.

**P21**
> alright i have the static data. where do i archive it? in the repo?

**P22**
> @"C:\Users\CJ\Downloads\gtfs_stm.zip"
> keep it locally outside of git and commit a small manifest

**P23** (sent with a reply button)
> Update docs/stm-data-analysis.md and CLAUDE.md with the new GTFS findings (metro timetable, file list, validity dates), but don't commit.

**P26**
> you dont have to create any docs changes or generate new documents just update the existing files. they both have write access. for dynamo db we already have the uml database schema. just use that. i dont need jeff consent. i come up with something i give it to jeff and depending we may change . after that yiu can start transit_core on new branch

**P27**
> after the update of static file we saw we might need to update the uml schema

**P29**
> the anomaly z-score what is it exactly

**P30**
> which one is better?

**P31**
> go ahead

**P32**
> Now what other metrics can we compute with the data we have

**P33**
> go ahead

**P34**
> how do people typically decide on reliability in industry. cant we just use a plain total of successful events/total events

**P35**
> go ahead

**P36**
> vehicle positions/live state how are they looking

**P37**
> go ahead

**P39**
> lets do i3 now then

**P41**
> can we do the database access helpers and the route summaries?

**P47**
> do 3, 4, 5, 6, 7

**P50**
> check it now. check if we can set up the databases and such and all the things i need for my side of things

**P51** (answers to the AI's two questions: create the resources? / AWS help level)
> Create all (Recommended)
> High

**P53**
> do i want to store an api key as a secure parameter or as a secret in secret manager
