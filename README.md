# multi-agent-loop-agents-cli

The course creator from [multi-agent-loop](https://github.com/xbill9/multi-agent-loop) (researcher, judge, content builder, orchestrator over A2A), generated from YAML specs by [Agents CLI 2.0](https://github.com/google/agents-cli) and deployed to Cloud Run with a plan and apply workflow, the way Terraform handles infrastructure.

No agent code is written by hand. Each agent is a spec; `loopgen` runs `agents-cli create` for it, renders the spec into the generated project, and `agents-cli deploy` ships it.

```
specs/loop.yaml               the system: project, region, model, deploy settings, the loop itself
specs/agents/*.yaml           one per leaf agent: instruction, tools, output schema, evals
specs/evals/*.evalset.json    eval cases (from multi-agent-loop-evals)
        │  make plan / make generate        (agents-cli create + render)
        ▼
build/<agent>/                four agents-cli projects, committed so every change is reviewable
        │  make apply                       (agents-cli deploy, only what changed)
        ▼
Cloud Run: acli-researcher, acli-judge, acli-content-builder, acli-orchestrator
state/deployed.json           what is deployed: URL, content hash, deploy settings
```

Measured results are in [NOTES.md](NOTES.md).

## The workflow

```console
$ make plan
loop course-creator -> project aisprint-491218, us-central1

  ~ acli-researcher          update
      deploy settings: None -> {'max_instances': 1, 'concurrency': 16, 'timeout': 900}
  ~ acli-judge               update
  ...
  ~ acli-orchestrator        update
      ~app/app_utils/loop_parts.py

Plan: 0 to add, 4 to change, 0 to destroy.
$ make apply
...
$ make plan
  = acli-researcher          no change
  = acli-judge               no change
  = acli-content-builder     no change
  = acli-orchestrator        no change

Plan: 0 to add, 0 to change, 0 to destroy.
```

- **plan** runs `agents-cli create` for every agent into a staging folder, renders the specs, and compares the result with `build/` and with `state/deployed.json`. It lists the files each change touches; `make diff` prints them as a unified diff.
- **generate** replaces `build/` with what the specs produce. `make check` fails when `build/` is stale, so a spec edit and its generated code land in the same commit.
- **apply** generates, then deploys only the services whose content hash or deploy settings changed: leaves first, then the orchestrator with the leaves' agent card URLs. It grants the orchestrator's identity `roles/run.invoker` on each leaf.
- **destroy** deletes the services in `state/`.

Generation is repeatable: `agents-cli create` stamps a time in every manifest and resolves a fresh `uv.lock`, so `loopgen` carries both forward from `build/` while `pyproject.toml` is unchanged. A spec edit shows up as that edit and nothing else.

## What a spec turns into

| Spec | Generated |
| --- | --- |
| `instruction`, `description`, `model` | `root_agent = Agent(...)` in `app/agent.py`, in place of the template's demo agent; the template's plugin wiring (local events, BigQuery Agent Analytics, billing labels) stays |
| `tools: [google_search]` | the ADK tool import and `tools=[...]` |
| `output_schema` | a Pydantic model, `output_schema=`, transfers disabled |
| `evals.dataset`, `evals.metrics` | `tests/eval/datasets/` and `tests/eval/eval_config.yaml` (code metrics, thresholds) |
| `orchestrator.pipeline` in `loop.yaml` | `RemoteA2aAgent` per leaf, `LoopAgent` with an exit check on a state field, `SequentialAgent` |
| `deploy` in `loop.yaml` | `agents-cli deploy` flags |
| `cloud_run_identity` | `agents-cli create --cloud-run-identity-default` |

Everything else comes from the `adk_python` template with `--deployment-target cloud-run`: the FastAPI server, the A2A routes at `/a2a/app`, the Dockerfile, Terraform for a single project, and the eval scaffold.

## Run it

You need `uv` (for `uvx google-agents-cli==2.0.0a2`), `gcloud` logged in with application default credentials, and a project with Vertex AI. Set `project` and `region` in `specs/loop.yaml`.

```bash
git clone https://github.com/xbill9/multi-agent-loop-agents-cli.git
cd multi-agent-loop-agents-cli
make install        # pyyaml, google-adk, a2a-sdk, uvicorn into python3
make check          # offline tests, lint, build/ matches the specs

make up             # the four agents on 127.0.0.1:8001-8004, using python3 (separate terminal)
make ask            # "Create a course about the history of coffee." through the local orchestrator
make eval TRIALS=5  # agents-cli eval run on each leaf

make plan
make apply          # Cloud Run, private services
make ask TARGET=cloud
make eval TARGET=cloud TRIALS=5
make destroy
```

`make ask` and `make eval TARGET=cloud` call the private services with your `gcloud auth print-identity-token`.

## Evals

`loopgen eval` runs `agents-cli eval run --url` against each leaf, locally or on Cloud Run, and writes Run Bundles plus a `summary.json` under `results/<UTC time>-<target>/`.

| Agent | Cases | Metrics |
| --- | --- | --- |
| researcher | 4 research requests | Google Search use, counted from the Run Bundle's raw events (`webSearchQueries`); the template's LLM-as-judge response quality (1 to 5) |
| judge | 10 labeled findings, 5 fail and 5 pass | `judge_verdict_match`: the judge's JSON `status` equals the label, in code |
| content_builder | 4 sets of approved findings | `course_structure_ok`: one `#` title, at least 3 `##` sections, no doubled markers, in code; the template's response quality |

The eval cases and the code metrics come from [multi-agent-loop-evals](https://github.com/xbill9/multi-agent-loop-evals), which runs the same agents with `adk eval`.

## Related

- [multi-agent-loop](https://github.com/xbill9/multi-agent-loop): the hand-written agents and the ADK 2.0 codelab
- [multi-agent-loop-evals](https://github.com/xbill9/multi-agent-loop-evals): ADK evalsets for the same three agents
- [multi-agent-loop-gcp-otel](https://github.com/xbill9/multi-agent-loop-gcp-otel): the same loop traced to Cloud Trace
- [Agents CLI 2.0 alpha: CLI for coding agents, Command Center for humans](https://dev.to/googlecloud/agents-cli-20-alpha-cli-for-coding-agents-command-center-for-humans-1maf)

Agent instructions follow GoogleCloudPlatform/devrel-demos (Apache 2.0) by way of multi-agent-loop.
