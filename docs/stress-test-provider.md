# Stress-test provider and demo plan

## Contest and BRD

Case §6.1–6.4 requires a runnable AI Agent MVP with an end-to-end UI, allows mocked CIC, Core Banking and e-invoice services, and requires traceable results and RM approval. Deliverables D8 and D11 require a prompt engineering document consistent with code and a recording of the submitted product. No specific commercial provider is prescribed. The latest BRD BR-07 accepts AI or manual control for the 1–28-day stress-test. NFR-04 requires manual engine fallback and NFR-05 bounds the LLM wait to 10 seconds. Show a runnable flow and identify which mode produced the result. [BRD](https://docs.google.com/document/d/1s8vnHaiB5iLb-7uVVet3uytMMft7V4zY/edit)

## Model allocation

| Workflow | Execution |
|---|---|
| Consent, Analyze, Forecast and Non-credit Optimization | FastAPI, deterministic Python and SQLite. Zero LLM calls. |
| Eligibility, Evaluate, structured Stress-test and presets | Deterministic Python. Zero LLM calls, including up to three local checks of alternate ranked plans. |
| Optional free-text routing in Stress-test Copilot | `deepseek-flash` (currently served by DeepSeek-V4.1-Flash-1214) in non-thinking mode, one JSON classification attempt per submitted question. Existing actions include simulation, explaining or optimizing a case, and asking for clarification. Python validates the action, invoice and delay, then executes the same tools. |
| Recommend, RM Review, Publish and SME summary | Deterministic calculations and output construction. A relationship manager reviews and approves the advisory revision. Zero LLM calls. |
| Later chatbot | Candidate `gemini-3.1-flash-lite`. Enable only in a separate approved channel with a shared project-level cap of four calls per rolling minute, leaving room below the supplied 5 RPM. |

The current integration reserves Gemini for the later chatbot and sends zero Gemini requests. A DeepSeek failure uses the deterministic classifier and exposes a manual scenario control. The engine never depends on a hosted model to return a financing calculation. [DeepSeek models](https://api-docs.deepseek.com/quick_start/pricing/) · [Gemini model](https://aistudio.google.com/docs/models/gemini-3.1-flash-lite) · [Gemini rate limits](https://aistudio.google.com/docs/rate-limits)

## Demo estimate

The non-model workflow has no LLM usage charge. A planning scenario for the optional Stress-test Agent is two questions per demo profile across four profiles, plus four clarifications or reruns. For costing, assume 2,000 input and 200 output tokens per provider call, without a cache discount.

| Scenario | Calls | Input / output tokens | DeepSeek Flash peak, uncached | Gemini Flash-Lite paid text, comparison only |
|---|---:|---:|---:|---:|
| Structured demo | 0 | 0 / 0 | $0 | $0 |
| One recording | 12 | 24,000 / 2,400 | $0.01008 | $0.00960 |
| Recording plus one rehearsal | 24 | 48,000 / 4,800 | $0.02016 | $0.01920 |

Prices per million tokens used here are DeepSeek $0.30 uncached input and $1.20 output at peak, and Gemini $0.25 text input and $1.50 output on the paid tier. Actual billed usage depends on the model, prompt and provider response. Gemini free usage depends on active project eligibility and quota. The estimate covers inference only. [DeepSeek pricing](https://api-docs.deepseek.com/quick_start/pricing/) · [Gemini pricing](https://aistudio.google.com/docs/pricing#gemini-3.1-flash-lite)

## Runtime limits

- Existing request validation limits the RM message to 2,000 characters. The prompt uses current case candidates, policy excerpts, and at most one previous validated scenario. The DeepSeek adapter caps the serialized prompt at 12,000 UTF-8 bytes and requests at most 384 completion tokens. The byte cap is a payload bound. Provider-reported token counts and the configured output limit are shown separately when available.
- The DeepSeek adapter reserves each attempted provider call against a rolling 12-per-minute and 60-per-day budget, including attempts that later fail. `LLM_DEEPSEEK_RPM` and `LLM_DEEPSEEK_DAILY_CALLS` can lower those ceilings. A value of zero disables provider attempts. Workers sharing the same persistent `H4B_APP_DB` file share the ledger, including after process restart. Each Vercel instance has its own scratch database, so these counters are not an account-wide hard cap there.
- Each chat can make one outbound attempt. Local quota exhaustion, upstream 402, 429 or 503, invalid output and the existing ≤10-second provider timeout all preserve local parsing. There is no automatic provider retry, queue, or Gemini failover. Provider-reported cache hits can reduce billed tokens. They do not reduce the number of accepted API requests.
- Before using Gemini, verify active RPM, TPM and daily quotas in AI Studio. Quotas apply to the Google project. A future shared broker must reserve slots across workers and leave headroom for other callers in the same project. Use client-side debounce for UX, and skip inference when the shared broker cannot reserve a request. [Gemini rate limits](https://aistudio.google.com/docs/rate-limits)

## Enable on a controlled demo backend

The existing deterministic deployment remains usable without either API key. To enable a real DeepSeek classification, supply `DEEPSEEK_API_KEY` via the backend's secret settings, set `LLM_PROVIDER=deepseek`, and select `LLM_ROUTER_MODEL=deepseek-flash` or leave the model variables unset for that default. `LLM_TIMEOUT_SECONDS` can lower the 10-second maximum. The dedicated key is sent only to DeepSeek's official endpoint. Keep rehearsal prompts and data synthetic.

Verify advisory status and live `llm_used: true` on one test question, then repeat with a key disabled or quota zero and check the deterministic result and manual controls. Provider mocks cover the same contract locally. Production activation and live charges require credentials and confirmation of the target deployment. [Internal API specification](api-specification.md#4-danh-mục-endpoint)
