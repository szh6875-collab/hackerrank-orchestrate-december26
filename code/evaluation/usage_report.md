# Model token and cost usage report

## Scored run

- Run date: 2026-12-12
- Input: `dataset/marketing_requests.csv`
- Scored requests processed: 500
- Output: root `output.csv`
- Agent execution: local deterministic Python with local CSV/SQLite retrieval
- Tool trace events recorded: 10,186

## Model usage

The program that generated the submitted 500-row CSV did **not** call an external LLM or model API. It therefore used no model provider or model name during the scored run.

| Measure | Scored run |
|---|---:|
| Model providers | None |
| Model names | None |
| Model API calls | 0 |
| Input tokens | 0 |
| Output tokens | 0 |
| Total tokens | 0 |
| Average tokens per request | 0 |
| Estimated model API cost | USD 0.00 |
| Estimated model API cost per request | USD 0.00 |

These zero figures apply only to the local program run that produced `output.csv`. ChatGPT was used separately as the coding assistant during development; that hosted development session is not part of the scored Agent runtime, and its token accounting is not exposed in this execution environment. No development-session token amount or cost is fabricated here.
