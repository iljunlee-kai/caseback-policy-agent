# Caseback policy agent

A local Python RAG agent for Caseback, a service that helps online
sellers answer marketplace disputes (eBay, Amazon). Given a dispute case, it
finds the marketplace policy lines that support the seller, quotes them word
for word with their source, drafts a response that cites the seller's
evidence, and lists what evidence is still missing. The output fills
sections 7 to 9 of the Caseback evidence pack.

It runs entirely on a laptop at no cost: hand-saved policy pages, local
embeddings, and a local model through Ollama (Qwen3.5 9B by default). The
model sits behind one interface, so a hosted model can be added later as a
setting.

> Demo project. All cases are fictional. It has not been used on a paid
> Caseback case yet. Full policy pages are not included in this repository;
> outputs contain one-sentence quotes with their source links.

## How it works

```mermaid
flowchart LR
  P[Hand-saved policy pages<br/>URL + date checked] --> I[ingest.py<br/>chunk + index]
  I --> B[(BM25)]
  I --> D[(Chroma<br/>bge-small embeddings)]
  C[Dispute case JSON] --> A[agent.py<br/>tool loop]
  A -- search_policy --> R[retrieve.py<br/>filter + hybrid + RRF]
  R --> B & D
  A -- submit_draft --> K[checks.py<br/>quote verbatim?<br/>exhibits exist?<br/>no promises?]
  K -- issues --> A
  K -- passed --> O[Sections 7-9<br/>policy match · response · missing]
  A -. tool calls stall .-> F[fixed pipeline<br/>search → JSON → checks → revise]
  F --> K
```

- **Search**: filter by marketplace and policy type, then BM25 and embedding
  search merged with reciprocal rank fusion. BM25 alone still works if the
  embedding libraries are not installed.
- **Agent loop**: the model calls `read_case`, `search_policy`,
  `check_format` and `submit_draft` (written by hand on Ollama's tool-calling
  API, no framework). It may only cite chunks it actually retrieved.
- **Checks in Python, not in the prompt**: every quote must appear word for
  word in the cited chunk; exhibit ids must exist in the case; outcome
  promises ("you will definitely win") are rejected; length is limited. When
  a check fails, the model gets the exact issues and fixes them. A quote that
  is a near copy of one sentence is snapped to the exact sentence, and the
  trace records it.
- **Fallback**: small local models sometimes stop calling tools. After two
  stalls the agent runs a fixed pipeline (search, one structured-JSON call,
  checks, up to two revisions) with the same checks and output shape.

## Run it

```bash
# 1. Model (free, local)
ollama pull qwen3.5:9b              # if 9b is too slow: OLLAMA_MODEL=qwen3.5:2b in .env
                                    # thinking is off by default (OLLAMA_THINK=false) for speed
# 2. Python 3.11+
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
# 3. Index the policy pages (demo pages are included; add real ones in data/policies)
python -m caseback_agent.ingest
# 4. API and UI
uvicorn caseback_agent.api:app --port 8000
streamlit run app_streamlit.py
```

### Demo without a model

```bash
LLM_PROVIDER=replay uvicorn caseback_agent.api:app --port 8000
streamlit run app_streamlit.py
```

`replay` plays back the session baseline below for the 10 evaluation cases.
Search and the Python checks run for real; only the generation step is a
recording. Other cases return no draft in this mode.

## Evaluate

```bash
python -m eval.run_eval --retrieval-only        # search only, no model
python -m eval.run_eval                         # full run on 10 fictional eBay/Amazon cases
python -m eval.run_eval --cases data/cases      # the 3 demo-marketplace cases
pytest                                          # unit tests with mock models
```

Metrics: retrieval hit rate, share of quotes found word for word in the
cited chunk, share of drafts passing all checks, how often the fallback ran,
and seconds per case.

## Results

### Session baseline (Claude Opus 5.5, written in the build environment)

| Metric | Result |
|---|---|
| Cases | 10 (4 Amazon A-to-z, 6 eBay) |
| Retrieval hit rate | 10 / 10 |
| Drafts passing all checks | 10 / 10 |
| Quotes found word for word in the cited chunk | 100% |
| "Missing" mentions what the case expects | 2 / 2 cases that set it |

How these drafts were made: on 2026-12-14 Claude (Opus 5.5) did the
generation step by hand in the build environment. For each case it received
the case JSON and the chunks the agent's searches returned, and wrote
sections 7 to 9. The drafts were then run through the same Python checks and
evaluation as a model's output. They were **not** produced by the agent
calling a model automatically, and no API was paid for. Three first drafts
cited a chunk that was not in that case's search results; the
`unknown_chunk` check caught them and they were corrected.

Files: `eval/baselines/claude-opus-5-5.json` (drafts),
`eval/baselines/claude-opus-5-5-report.md` (sections 7 to 9 for every case).
Reproduce: `LLM_PROVIDER=replay python -m eval.run_eval`.

The baseline is the bar for the local model. Two drafts state plainly that
the seller's position is weak (a late shipment on Amazon, an untracked
letter on eBay) and suggest a refund or replacement instead of arguing.

### Local model (Qwen3.5 9B through Ollama)

Not run yet. Command: `python -m eval.run_eval`.

## Layout

```
caseback_agent/
  config.py     settings from .env
  ingest.py     page header parsing, chunking, index build
  retrieve.py   BM25 + Chroma hybrid search
  llm.py        model interface: Ollama client, hosted-model placeholder
  tools.py      the four agent tools and their shared state
  checks.py     rule checks on a draft
  agent.py      tool loop + fixed-pipeline fallback
  render.py     evidence pack sections 7-9
  api.py        FastAPI
app_streamlit.py
data/demo_policies/   made-up policy pages for tests and the first demo
data/policies/        hand-saved real pages (gitignored)
data/cases/, eval/cases/   fictional cases
eval/baselines/       recorded session baseline and its report
docs/                 overview and demo video script (Korean)
tests/
```

## Switching to a hosted model later

Set `LLM_PROVIDER=anthropic` and implement `AnthropicClient.chat` in
`llm.py` with the official SDK. The agent, tools, checks and evaluation stay
the same, so the two can be compared on the same cases.
