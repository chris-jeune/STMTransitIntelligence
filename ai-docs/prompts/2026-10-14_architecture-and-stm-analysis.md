# Prompts: architecture and STM data analysis

Session log: [`../sessions/2026-10-14_architecture-and-stm-analysis.md`](../sessions/2026-10-14_architecture-and-stm-analysis.md)
Tool: Claude (claude.ai). Author of the prompts: Christian (Team AJC).

Prompts are **verbatim**, typos included. Long text pasted from STM's website, tracebacks and
terminal output are summarized in `[brackets]` instead of copied in full.

## Phase A: D2 deck and technology choices (before Oct 14, 2026; not timestamped)

**P1** — attachments: `COEN6313ProjectPresentation.pptx`, `Transit-Reliability-Intelligence-API-Project-Details-v3.pptx`, pasted text (an earlier architecture draft for the slides)
> There are some information in COEN6313 that have to be in transit Reliability. There is also this information right in the text i pasted. created the final powerpoint slide especially the technology stack slide the cloud native ingestion and canary architecture slide the microservice and ai agent slide. and the problem statement slide. we should have one slide for problem and another for solution

**P2**
> is AWS App Runner Free? is amazon api gateway free is amazon cloud watch free. is amazon bedrock free?

**P3**
> Alright were gonna use Amazon EC2. we can just use py spark no?

**P4**
> running spark as a batch goes againts the goal no. were gonna sent like 5/6 request per minute to build our history and compute stuff

**P5**
> Redo slide 5 and 6

**P6**
> so we replace bedrock with lambda?

**P7**
> what is lambda vs ec2

**P8**
> what is bedrock? we can use any model there are a bunch of free model. we could use open router

**P9**
> why are we even using amazon s3. cant we just use dynamo db for everything

**P10**
> alright I need to start with this project. I crrated the github repository for my team but I need to think about all the important components and the architecture we should follow

## Phase B: requirements, design and STM analysis (Oct 14, 2026, 19:46–22:09 EDT)

**P11** — attachment: `Project_Description-Fall2026_Updated.pdf`
> in the project description i should be at D3

**P12**
> Alright what should I do now. I want to set up the repo skeleton and the amazon and the stm developer page. But before that we need an architecture design.  ill deal with the poller+spark as im setting things up right away. The power point already had the design so we are good on that right. do we need more details

**P13**
> we want a uml diagram not an md file

**P14**
> I am moving to claude code. give me all the context from this chat

**P15**
> Give me the names for this:
>
> [pasted: STM developer portal's 10 steps for creating an application, adding APIs and creating an API key]

**P16**
> [pasted: STM portal section "Rate limit and request quota": 10 requests/second and 10,000 requests/day per developer, HTTP 400 vs 429 semantics]

**P17**
> [pasted: STM page "Description of available data and a few STM specifications": list of the 12 files in GTFS_stm.zip]

**P18**
> [pasted: STM GTFS download page: zip available until October 25, 2026; 2026 schedule change dates; previous-period zip; shapefile package in MTM NAD83 Zone 8]

**P19** — attachment: i3 service-status response (JSON, 738 KB)
> alright i tested the api online. i could only test the service status one as the other one is using protobuf. here is the output i got

**P20**
> here is the response header we can get the content every 4 hours no:
>
> `cache-control: max-age=15  content-type: application/json;charset=utf-8  expires: Thu15 Oct 2026 00:37:06 GMT`

**P21**
> alright i didnt quite understand what you meant when you said testing the protobuf online. explain again

**P22**
> i have an apikey and a shared client secret on the stm portal. what is the difference

**P23**
> here are the 2 url i want to test:
>
> `https://api.stm.info/pub/od/gtfs-rt/ic/v2/vehiclePositions`
> `https://api.stm.info/pub/od/gtfs-rt/ic/v2/tripUpdates`

**P24**
> [pasted traceback: `ModuleNotFoundError: No module named 'requests'` inside the project's `.venv`]

**P25**
> [pasted traceback: `KeyError: 'STM_API_KEY'`]

**P26**
> its running now. two questions:
>
> * do you want me to send you the terminal output
> * i ran setx earlier and it said it succeeded how do i delete it from my os

**P27**
> [pasted: terminal output of `test_feeds.py`: 3 polls each of vehicle positions and trip updates, field coverage, first decoded entities]

**P28**
> is there any other free storage we can use. also keep in mind that we store the data only for the sake of building our analytics. one suggestions i have : the polls are persisted for a limited time only to allows to compute the necessary analytics metrics we will provide through our service. after tht it is discarded. is there not an industry way of doing this?

**P29**
> Alright we have fully analyzed what stm provides us. Provide me with the detailed technical summary of our analysis, the design decision that resulted from this

**P30**
> Here is the service status url. add it to the script for me, and redo the technical summary and design decisions with it:
>
> `https://api.stm.info/pub/od/i3/v2/messages/etatservice`

**P31**
> I just want to make sure does your script give the complete shape of the protobuf information. it seems we are only extracting a fraction if im not wrong no. or is it saved in the sample.pb file

**P32**
> i want to commit my work before being done for the day. right now there is 0 git ignore. i was thinking of saving the key as a github secret. should i?

**P33**
> cant i just commit the key?

**P34**
> but the app itself only need one no? why three accounts?

**P35**
> Alright we created the stm portal dev account and fully analyze the information stm gives us what is the next step now. i was thinking of setting up the  AWS side of things. but first i should clean the repo skeleton with the file structure you suggested no?

**P36**
> go ahead

**P37**
> im not using claude.md for now so remove it

