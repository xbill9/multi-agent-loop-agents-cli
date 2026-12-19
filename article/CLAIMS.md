# Claims measured earlier and kept only as notes

## LOG

| Date | Claim |
| --- | --- |
| 2026-12-18 | default agents-cli scaling (10 instances, 8 requests each) against Cloud Run, up to 32 cases at once: 6 of 20 researcher, 2 of 50 judge and 6 of 20 content builder trials failed, 14 of 90 in all; 0 of 90 with max_instances 1, concurrency 16 and 8 cases at a time. Recorded in NOTES.md; that run's result folder was deleted. |
| 2026-12-18 | `agents-cli deploy` with Agent Identity returned `400 ... is of an unknown type` from the project IAM API. Recorded in NOTES.md. |

## ENV
- google-adk 2.17.1, 2.15.1
- google-genai 3.12.0, 2.34.0
- a2a-sdk 1.4.1, 1.4.0
