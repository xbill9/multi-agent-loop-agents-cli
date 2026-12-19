# Notes

Measured results, newest first.

## 2026-12-19: the retry path on Cloud Run, and the web UIs

Seven runs of demanding prompts: 4 passed in round one, 2 failed round one and passed round two, 1 failed all three rounds. In the last one `LoopAgent` stopped at `max_iterations` and the content builder still wrote a course; the spec has no field for rounds running out. Raw events: `results/ask-cloud-retry-*.json`; logs and the tally: `article/evidence/`.

Agent Command Center's Playground (environment Development) drove the private orchestrator to a finished course. Its Inspect page creates a `.venv` in the project it reads. `/dev-ui/` through `gcloud run services proxy` gets 403 `Forbidden: origin not allowed` for its scripts unless the service sets `ALLOW_ORIGINS`.

## 2026-12-18: generated loop, local and on Cloud Run, 5 trials per case

Setup: agents-cli 2.0.0a2, template `adk_python`, `gemini-3-flash-preview` on Vertex AI (`GOOGLE_CLOUD_LOCATION=global`), project `aisprint-491218`, Cloud Run `us-central1`. Local servers ran with system Python 3.14.7 and google-adk 2.17.1; the Cloud Run images run Python 3.12 and google-adk 2.15.1 from each project's `uv.lock`. The template's response-quality judge uses `gemini-4-hydrogen`. Counts and means below are the `run` documents `agents-cli eval run --json` returned, copied into each `summary.json`.

| Agent | Target | Trials | Passed | Agent errors | Metric |
| --- | --- | --- | --- | --- | --- |
| judge | local | 50 | 50 | 0 | `judge_verdict_match` 1.0 |
| judge | Cloud Run | 50 | 50 | 0 | `judge_verdict_match` 1.0 |
| content_builder | local | 20 | 20 | 0 | `course_structure_ok` 1.0, response quality 4.95 |
| content_builder | Cloud Run | 20 | 20 | 0 | `course_structure_ok` 1.0, response quality 5.0 |
| researcher | local | 20 | no pass criteria | 0 | searched in 20 of 20 trials, 91 queries; response quality 4.95 |
| researcher | Cloud Run | 20 | no pass criteria | 0 | searched in 20 of 20 trials, 86 queries; response quality 4.8 |

Results: `results/20261218T212337Z-local/`, `results/20261218T215554Z-cloud/`. Judge by label, Cloud Run: 25 of 25 fail-labeled and 25 of 25 pass-labeled trials gave the labeled verdict.

Eval cost as agents-cli reports it (`usage.cost_usd`), Cloud Run run: researcher $0.088, judge $0.066, content builder $0.111.

### The full loop on Cloud Run

`loopgen ask --target cloud`, orchestrator calling the three private leaf services over A2A with ID tokens for the default compute service account:

| Prompt | Seconds | Rounds | Course |
| --- | --- | --- | --- |
| Create a course about the history of coffee. | 46.8 | 1 | 8,288 chars |
| Create a course about the Tokyo population in 2020. | 40.9 | 1 | 6,028 chars |
| Create a course about curling. | 39.3 | 1 | 7,206 chars |
| Create a course about the Agent2Agent protocol's agent card fields. | 44.2 | 1 | 7,466 chars |

Raw events: `results/ask-cloud-*.json`. The judge passed the first round of research in all four; the retry runs are above. `tests/test_loop_parts.py` covers its exit check on `pass`, `fail` and unparsable feedback. Without an ID token, a leaf's agent card returns 403.

Deploys: 160 to 225 s per service (`state/deployed.json` keeps the latest).

### agents-cli 2.0.0a2 behaviour this repo depends on

- **Agent Identity.** `create` defaults Cloud Run services to Agent Identity. `deploy` grants the identity project roles before it deploys, and in `aisprint-491218` the project IAM API rejects that member: `400 The member principal://agents.global.project-289270257791.system.id.goog/resources/run/projects/289270257791/locations/us-central1/services/acli-researcher is of an unknown type`. Nothing is deployed. `cloud_run_identity: service-account` in `specs/loop.yaml` passes `--cloud-run-identity-default service-account` to `create`.
- **Sessions and scaling.** The template keeps sessions in memory and deploys with up to 10 instances at 8 requests each. With those defaults, `eval run --url` against Cloud Run (up to 32 cases at once) had 6 of 20 researcher, 2 of 50 judge and 6 of 20 content builder trials fail: `404` on `/run_sse` when the session had been created on another instance, `500` with Cloud Run's "request was aborted after waiting too long for an available instance", and session-create read timeouts. With `deploy: {max_instances: 1, concurrency: 16}` in the spec and 8 cases at a time, 0 of 90 trials failed.
- **Grounding in code metrics.** A code metric receives `prompt`, `response`, `session` and `agent_data`; Gemini's `groundingMetadata` is absent from all of them, though the Run Bundle's `raw/*.events.jsonl` keeps it. Search use is counted from the bundle (`bundle_checks: [searched]` in the researcher spec).
- **Local runs.** `agents-cli eval run` without `--url`, `agents-cli run` and the Command Center Playground start the agent with `uv run`, which creates a `.venv` in the project. `make up` serves the generated projects with `python3 -m uvicorn app.fast_api_app:app` instead, and the evals use `--url`.
