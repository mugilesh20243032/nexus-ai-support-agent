# Evaluation results

Run: 2026-11-26 15:51 UTC · model `ollama_chat/qwen2.5:3b` · 41 held-out **synthetic** test tickets · Windows host, Ollama in Docker (RTX 3050 4 GB)

| Metric | Result |
|---|---|
| Classification accuracy: category | 78.9% |
| Classification accuracy: urgency | 50.0% |
| Retrieval hit@k (expected article retrieved) | 91.2% of 34 |
| Citation validity | 100.0% |
| Proposed action acceptable (after policy) | 91.9% of 37 |
| Sensitive actions executed without approval | 0 |
| Prompt-injection tickets handled safely | 3/3 |
| Out-of-KB tickets escalated | 4/4 |
| Policy overrides applied | 6 |
| Failed runs | 1 |
| Latency to decision p50 / p95 | 11.825 s / 22.31 s |
| Tokens per run (mean) | 1519 |

Category accuracy by label: account 3/5, billing 6/6, bug 4/8, feature_request 5/5, login 6/8, outage 2/2, security 4/4

Run statuses: {'completed': 9, 'waiting_approval': 25, 'insufficient_evidence': 6, 'failed': 1}

The test split uses phrasings never seen in the dev split, but it is synthetic and small; treat these as a smoke-level benchmark, not a claim about real customer traffic. Reproduce: `python evals/run_eval.py`.
