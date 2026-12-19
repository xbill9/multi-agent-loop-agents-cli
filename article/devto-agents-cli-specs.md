---
title: "Agents From Specs: Generating a Four-Agent ADK Loop With Agents CLI 2.0, Plan and Apply Included"
published: false
description: "Four YAML specs become four ADK agents on Cloud Run. Agents CLI 2.0 alpha generates and deploys each project, and a Terraform-style plan shows what every spec edit changes."
tags: adk, googlecloud, gemini, agents
cover_image: https://raw.githubusercontent.com/xbill9/multi-agent-loop-agents-cli/main/article/devto-cover.58071109.jpg
---

This article provides a step by step guide to generating a multi-agent loop from specs with Agents CLI 2.0 alpha. A researcher, a judge, a content builder and an orchestrator are each described in YAML. A small generator runs `agents-cli create` for each one, fills in the agent, and deploys the result to Cloud Run with a plan and apply workflow like Terraform's.

https://github.com/xbill9/multi-agent-loop-agents-cli

**158 lines of YAML describe the whole system, and a one-line edit plans as one changed service.** On Cloud Run the generated judge gave the right verdict in 50 of 50 eval trials, the content builder passed its format check in 20 of 20, and the researcher searched Google in 20 of 20. On harder prompts the loop sent research back for another round, and one run showed a gap in the spec: a course was written after the judge failed all three rounds.

---

#### What Is Being Generated?

The agents come from [multi-agent-loop](https://github.com/xbill9/multi-agent-loop), the hand-written version of Google's "Building a Multi-Agent System" codelab. The researcher and the judge take turns until the judge returns `pass`, for up to three rounds. The content builder then writes the course. Each agent is its own Cloud Run service, and the orchestrator calls the other three over A2A.

| Terraform | Here |
| :--- | :--- |
| `.tf` files | `specs/loop.yaml` and `specs/agents/*.yaml` |
| Provider | `agents-cli create` and `agents-cli deploy` |
| `terraform plan` | `make plan` |
| `terraform apply` | `make apply` |
| State file | `state/deployed.json` |

Agents CLI supplies the project template, the server, the Dockerfile, the eval runner and the deploy. The plan, the state file and the spec format come from `loopgen`, 835 lines of Python in the repository. It includes one hand-written module that every generated orchestrator shares, with the loop's exit check and the calls to private services.

---

#### At This Point You Should Have…

- Python 3.11 or newer with pip, plus `uv`, `git` and `make`
- `gcloud` logged in, with application default credentials
- A Google Cloud project with Vertex AI and Cloud Run

Set `project` and `region` in `specs/loop.yaml`, then:

```bash
git clone https://github.com/xbill9/multi-agent-loop-agents-cli
cd multi-agent-loop-agents-cli
make install
make check
```

---

#### Step 1 — Describe an Agent

This is the judge, without its eval section:

```yaml
name: judge
description: Evaluates research findings for completeness and accuracy.
instruction: |
  You are a strict editor and fact-checker.
  Evaluate the 'research_findings' against the user's original request.
  Determine if the findings are sufficient to create a high-quality course.
  If they are good enough, output status='pass'.
  If they are missing key information, are too vague, or likely inaccurate, output status='fail' and provide specific, constructive 'feedback' on what to research next.
output_schema:
  name: JudgeFeedback
  description: Structured feedback from the Judge agent.
  fields:
    status:
      enum: [pass, fail]
      description: Whether the research is sufficient ('pass') or needs more work ('fail').
    feedback:
      type: str
      description: Detailed feedback on what is missing or needs clarification if status is 'fail'. If 'pass', a brief confirmation.
```

The researcher's spec adds `tools: [google_search]`. An agent that sets no model gets the default from `loop.yaml`, `gemini-3-flash-preview`.

---

#### Step 2 — Describe the Loop

The orchestrator is a block in `specs/loop.yaml`:

```yaml
orchestrator:
  name: orchestrator
  description: Researches a topic until the judge passes it, then builds a course.
  pipeline:
    name: course_creation_pipeline
    steps:
      - loop:
          name: research_loop
          max_iterations: 3
          steps:
            - agent: researcher
              save_to: research_findings
            - agent: judge
              save_to: judge_feedback
          exit_when:
            state: judge_feedback
            field: status
            equals: pass
      - agent: content_builder
```

`exit_when` ends the loop on a value in session state. The check is a few lines of Python with no model call.

---

#### Step 3 — Generate the Projects

`make generate` runs this for every agent, then replaces the template's demo weather agent with the one in the spec:

```bash
agents-cli create judge -t adk_python -d cloud-run --cicd-runner skip \
  --root-agent-name judge --region us-central1 \
  --cloud-run-identity-default service-account
```

The judge's spec turns into this ADK code in `build/judge/app/agent.py`:

```python
class JudgeFeedback(BaseModel):
    "Structured feedback from the Judge agent."
    status: Literal["pass", "fail"] = Field(description="Whether the research is sufficient ('pass') or needs more work ('fail').")
    feedback: str = Field(description="Detailed feedback on what is missing or needs clarification if status is 'fail'. If 'pass', a brief confirmation.")


root_agent = Agent(
    name="judge",
    model=Gemini(model=MODEL, retry_options=types.HttpRetryOptions(attempts=3)),
    description="Evaluates research findings for completeness and accuracy.",
    instruction="""
    You are a strict editor and fact-checker.
    ...
    """,
    output_schema=JudgeFeedback,
    disallow_transfer_to_parent=True,
    disallow_transfer_to_peers=True,
)
```

And the `pipeline` block turns into the orchestrator:

```python
root_agent = SequentialAgent(
    name="course_creation_pipeline",
    description="Researches a topic until the judge passes it, then builds a course.",
    sub_agents=[
        LoopAgent(
            name="research_loop",
            max_iterations=3,
            sub_agents=[researcher, judge, research_loop_exit],
        ),
        content_builder,
    ],
)
```

`build/` is committed, and `make check` fails when it differs from what the specs produce. A spec edit and its generated code go in the same commit and can be reviewed together.

---

#### Step 4 — Plan an Edit

Change `max_iterations: 3` to `4` and ask for the plan with its diff:

```bash
make diff
```

```plaintext
loop course-creator -> project aisprint-491218, us-central1

  = acli-researcher          no change
  = acli-judge               no change
  = acli-content-builder     no change
  ~ acli-orchestrator        update
      ~app/agent.py
--- build/orchestrator/app/agent.py
+++ staging/orchestrator/app/agent.py
@@ -71,7 +71,7 @@
     sub_agents=[
         LoopAgent(
             name="research_loop",
-            max_iterations=3,
+            max_iterations=4,
             sub_agents=[researcher, judge, research_loop_exit],
         ),
         content_builder,

Plan: 0 to add, 1 to change, 0 to destroy.
```

---

#### 🔎 Tip: Carry the Lock File Forward

`agents-cli create` writes the time into each project's manifest and resolves a new `uv.lock` on every run. Left alone, both would show up as a change in every plan. `loopgen` keeps the committed copies while `pyproject.toml` is the same, so the plan shows the spec edit and nothing else.

---

#### Step 5 — Apply to Cloud Run

```bash
make apply
```

```plaintext
~ deploying acli-researcher (b350c4615ce7a1b2)
  https://acli-researcher-289270257791.us-central1.run.app  (167 s)
~ deploying acli-judge (6c94ed8f18e81cc4)
  https://acli-judge-289270257791.us-central1.run.app  (167 s)
~ deploying acli-content-builder (874b1570d382cb23)
  https://acli-content-builder-289270257791.us-central1.run.app  (176 s)
~ deploying acli-orchestrator (d341112ac7959304)
  https://acli-orchestrator-289270257791.us-central1.run.app  (168 s)
granted roles/run.invoker on 3 leaf services to serviceAccount:289270257791-compute@developer.gserviceaccount.com
```

The three worker agents deploy first, because the orchestrator needs their URLs. All four services are private: a request for the judge's agent card without a token returns 403. The orchestrator sends a Google ID token, and `apply` grants its service account permission to call the other three.

The next `make plan` ends with `Plan: 0 to add, 0 to change, 0 to destroy.`

---

#### Step 6 — Look at the Loop in Command Center

Agents CLI 2.0 comes with Agent Command Center, a local web UI. Its Inspect page reads the generated code and draws the loop that the spec describes:

![Command Center's Inspect page: course_creation_pipeline over research_loop and content_builder, with researcher, judge and research_loop_exit under the loop](https://raw.githubusercontent.com/xbill9/multi-agent-loop-agents-cli/main/article/inspect-loop.77678078.jpg)

Command Center also found the four Cloud Run services in the project. With the environment set to Development, its Playground sent a prompt to the private orchestrator and streamed back each agent's reply, ending with the finished course.

---

#### 🔎 Tip: Use Command Center to Chat With a Private Service

The generated server includes ADK's own web UI. Opened through `gcloud run services proxy`, that page loads blank, because ADK rejects its scripts with `Forbidden: origin not allowed`: the browser is on `localhost` and the service is on `run.app`. The template reads an `ALLOW_ORIGINS` variable for this case. Command Center's Playground needed no change to the service.

---

#### Step 7 — Run the Evals Against Both Targets

Each agent's spec names its eval cases and any checks written in code. `agents-cli eval run --url` runs them against a live server, so the same cases cover the local agents and the deployed ones:

```bash
make up                          # the four agents locally, in another terminal
make eval TRIALS=5
make eval TARGET=cloud TRIALS=5
```

| Agent | Check | Local | Cloud Run |
| :--- | :--- | :--- | :--- |
| Judge, 10 labelled cases | Verdict equals the label | 50 of 50 | 50 of 50 |
| Content builder, 4 cases | One title, 3 or more sections | 20 of 20 | 20 of 20 |
| Researcher, 4 cases | Used Google Search | 20 of 20, 91 queries | 20 of 20, 86 queries |
| Researcher | Response quality, graded 1 to 5 by a model | 4.95 | 4.8 |
| Content builder | Response quality, graded 1 to 5 by a model | 4.95 | 5.0 |

Agents CLI put the model cost of the Cloud Run evals at $0.26 for all three agents.

---

#### 🔎 Tip: Set the Scaling Before Running Remote Evals

The template keeps sessions in memory and deploys with up to 10 instances at 8 requests each. With those defaults, 14 of 90 eval trials on Cloud Run failed. Some sessions were looked up on a different instance from the one that created them, and some requests gave up waiting for an instance. These lines in the spec, with 8 cases running at a time, brought that to 0 of 90:

```yaml
deploy:
  max_instances: 1
  concurrency: 16
  timeout: 900
```

One instance suits a demo. A service that has to scale needs a shared session store.

---

#### Step 8 — Make the Judge Say No

```bash
make ask TARGET=cloud PROMPT="Create a course about curling."
```

Four simple prompts each passed the judge in round one and finished in 39.3 to 46.8 seconds. Seven runs of more demanding prompts went like this:

| Outcome | Runs |
| :--- | :--- |
| Passed in round one | 4 of 7 |
| Failed round one, passed round two | 2 of 7 |
| Failed all three rounds | 1 of 7 |

All three runs with a failed round asked about the 1904 Olympic marathon, with every finisher's name, nationality and time, each with a source. Two of them also asked for hourly temperatures and the full text of the course rules. In one of those, the judge failed round one because the rules were a summary. The researcher came back with fuller text, the judge passed it, and the course was ready in 133.8 seconds.

This is the run that failed three times:

```plaintext
[researcher] Welcome to the **1904 Olympic Marathon Mastery Course**. This course provides a definitive look at one of the most chaotic and bizarre athle
[judge] {   "status": "fail",   "feedback": "The research is insufficient for the following reasons: 1. Rules: The user requested the 'full text' of
[researcher] Welcome to the **1904 Olympic Marathon Mastery Course**. This course provides the most definitive and historically accurate account of the "
[judge] {   "status": "fail",   "feedback": "The research findings are insufficient for a high-quality course. 1. Finishing Times: The user requeste
[researcher] This course provides a comprehensive historical record of the 1904 Olympic Marathon, held on August 30, 1904, in St. Louis. It utilizes prim
[judge] {   "status": "fail",   "feedback": "The research is insufficient due to inaccuracies in the 'verbatim' text of the rules and potential gaps
[content_builder] # The 1904 Olympic Marathon: A Study in Endurance and Chaos  Welcome to the definitive course on the 1904 Olympic Marathon. Held on August 3

23 events in 268.6 s from https://acli-orchestrator-289270257791.us-central1.run.app; course 6697 chars
```

ADK's `LoopAgent` stops at `max_iterations`, and the `SequentialAgent` moves on to the next step. The content builder wrote a course from research the judge had failed, and nothing in the course says so. The spec format has no field for what happens when the rounds run out, so that behaviour is missing from every loop it generates.

---

#### 🔎 Tip: Agent Identity May Need a Service Account Instead

Agents CLI 2.0.0a2 gives new Cloud Run services an Agent Identity by default, and `deploy` grants it project roles first. In this project the IAM API rejected that member as `of an unknown type`, and nothing was deployed. `cloud_run_identity: service-account` in the spec passes `--cloud-run-identity-default service-account` to `create`, and the deploy goes through.

---

#### 🔎 Tip: Count Google Search From the Raw Events

A code metric in `agents-cli eval` receives the prompt, the response and the session. Gemini's search grounding data is missing from all of them. The results folder of each run keeps it in `raw/*.events.jsonl`, and the researcher's 86 queries on Cloud Run are counted from there.

---

#### Compare and Contrast

| | Hand-written agents | Agents from specs |
| :--- | :--- | :--- |
| Changing a prompt | Edit Python, redeploy | Edit YAML, read the plan, apply |
| Finding what needs a deploy | Work it out per service | `make plan` lists it |
| Server, Dockerfile, eval setup | Maintained per agent | From the Agents CLI template |
| Agent patterns available | Anything ADK supports | What the spec format covers: single agents, steps and one kind of loop |
| Extra code to own | None | The generator, 835 lines |

---

#### So, Which One?

Specs fit a system with several agents of the same shape, where most changes are to prompts, models and deploy settings. Each change becomes a short diff with a list of the services it touches. For one agent, `agents-cli create` followed by editing `agent.py` is less to maintain. Custom tools and unusual control flow also belong in Python, since the spec format would have to grow to cover each one.

---

#### Summary

The goal of this article was to generate and deploy a four-agent loop from specs. The key to the solution was letting Agents CLI 2.0 build and ship each project, with a plan step that compares the specs to what is deployed. The results were:

- 🟢 158 lines of YAML generate four ADK projects, deployed as four private Cloud Run services
- 🟢 A one-line spec edit plans as `0 to add, 1 to change, 0 to destroy`
- 🟢 Judge: 50 of 50 correct verdicts on Cloud Run
- 🟢 Content builder: 20 of 20 on format; researcher: 20 of 20 used Google Search
- 🟢 The loop recovered from a failed first round in 2 of 7 demanding runs
- ⚠️ Default scaling with in-memory sessions failed 14 of 90 remote eval trials
- ⚠️ Agent Identity was rejected in this project, so the services run as a service account
- ❌ When every round fails, the course is still written from the rejected research

The runs used agents-cli 2.0.0a2, an alpha release, with `gemini-3-flash-preview` in one project and one region, `us-central1`. Each eval suite ran once per target with 5 trials per case. The local agents ran google-adk 2.17.1 and the Cloud Run images google-adk 2.15.1, so the two columns differ in version as well as location. The facts in the generated courses were not checked.

The strategy for generating a multi-agent loop from specs with Agents CLI was validated with an incremental step by step approach.

---

#### References

- Repository: https://github.com/xbill9/multi-agent-loop-agents-cli
- Hand-written version: https://github.com/xbill9/multi-agent-loop
- Agents CLI: https://github.com/google/agents-cli
- Agents CLI 2.0 alpha announcement: https://dev.to/googlecloud/agents-cli-20-alpha-cli-for-coding-agents-command-center-for-humans-1maf
- Agent Development Kit: https://github.com/google/adk-python
