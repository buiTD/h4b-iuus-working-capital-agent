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

The guided recording can demonstrate all four cases with two Copilot questions on SME0009. Forecast, ranking, confirmed non-credit simulation, manual stress-test, review and publishing need zero LLM calls. An optional AI handover can consume a separate attempt. The planning examples below assume 2,000 input and 200 output tokens per provider call.

| Scenario | Calls | Input / output tokens | DeepSeek Flash peak, uncached | Gemini Flash-Lite paid text, comparison only |
|---|---:|---:|---:|---:|
| Structured demo | 0 | 0 / 0 | $0 | $0 |
| Guided recording | 2 | 4,000 / 400 | $0.00168 | $0.00160 |
| Rehearsal allowance (six repetitions) | 12 | 24,000 / 2,400 | $0.01008 | $0.00960 |

DeepSeek Flash peak cost in USD = `(uncached input × 0.30 + cached input × 0.006 + output × 1.20) / 1,000,000`. The table assumes zero cache hits. Gemini comparison uses $0.25 per million text input tokens and $1.50 per million output tokens. The estimates cover inference and exclude tax. Use the Copilot usage panel to check model, input/output and cached tokens per response, then reconcile with the provider dashboard. Missing usage in a trace leaves billing uncertain. [DeepSeek pricing](https://api-docs.deepseek.com/quick_start/pricing/) · [Gemini pricing](https://aistudio.google.com/docs/pricing#gemini-3.1-flash-lite)

## Pilot cost and ROI

The three-year BRD model assumes VND 300m upfront for pilot implementation and VND 100m/year for operating costs. The annual planning allocation is VND 55m for support and maintenance, 18m for app hosting and compute, 12m for managed database and backups, 5m for observability, 2m for inference and 8m contingency. These are budget envelopes. Include the LLM estimate within the inference line once. Exclude bank-wide system integration, taxes and the costs of lending.

For a cloud reference, one Vercel Pro deploying seat starts at $20/month including its monthly platform credit. Track function CPU, memory, transfer and paid seats. Neon Launch at 60 compute-unit hours and 2 GB-months is about $7.06/month for compute and storage. Add restore history, egress and extra branches if used. These examples use published prices and illustrative utilization. [Vercel pricing](https://vercel.com/docs/pricing) · [Neon pricing](https://neon.com/pricing)

At 100 RMs × 20 cases/month × 12 months and adoption of 20%, 50% and 80%, the model covers 4,800, 12,000 and 19,200 cases. Each adopted case with one gross hour saved contributes VND 50,000 of modeled value (VND 100,000/hour × 50% realizable). Discount year-end benefits of VND 240m, 600m and 960m and annual OpEx at 12%, with CapEx at year zero. PV benefits = VND 1,375.9m and PV costs = VND 540.2m. NPV = VND 835.7m and ROI = 154.7%. Break-even = `60 × PV costs / PV benefits` = 23.6 minutes saved per adopted case at the base assumptions. At 15 minutes the ROI is −36.3%. Year 3 represents 19,200 gross hours of capacity and 9,600 hours valued in the model. Measure active handling time and comparable decision accuracy in a paired pilot.

## Runtime limits

- Existing request validation limits the RM message to 2,000 characters. The prompt uses current case candidates, policy excerpts, and at most one previous validated scenario. The DeepSeek adapter caps the serialized prompt at 12,000 UTF-8 bytes and requests at most 384 completion tokens. The byte cap is a payload bound. Provider-reported token counts and the configured output limit are shown separately when available.
- The DeepSeek adapter reserves each attempted provider call against a rolling 12-per-minute and 60-per-day budget by default, including attempts that later fail. `LLM_DEEPSEEK_RPM` and `LLM_DEEPSEEK_DAILY_CALLS` configure those limits. A value of zero disables provider attempts. Workers using the same `H4B_APP_DATABASE_URL` PostgreSQL database or persistent local `H4B_APP_DB` SQLite file share the attempt ledger. In the Vercel sandbox, each scratch database has its own counter.
- Each chat can make one outbound attempt. Local quota exhaustion, upstream 402, 429 or 503, invalid output and the existing ≤10-second provider timeout all preserve local parsing. There is no automatic provider retry, queue, or Gemini failover. Provider-reported cache hits can reduce billed tokens. They do not reduce the number of accepted API requests.
- Before using Gemini, verify active RPM, TPM and daily quotas in AI Studio. Quotas apply to the Google project. A future shared broker must reserve slots across workers and leave headroom for other callers in the same project. Use client-side debounce for UX, and skip inference when the shared broker cannot reserve a request. [Gemini rate limits](https://aistudio.google.com/docs/rate-limits)

## Enable on a controlled demo backend

The existing deterministic deployment remains usable without either API key. To enable a real DeepSeek classification, supply `DEEPSEEK_API_KEY` via the backend's secret settings, set `LLM_PROVIDER=deepseek`, and select `LLM_ROUTER_MODEL=deepseek-flash` or leave the model variables unset for that default. `LLM_TIMEOUT_SECONDS` can lower the 10-second maximum. The dedicated key is sent only to DeepSeek's official endpoint. Keep rehearsal prompts and data synthetic.

Verify advisory status and live `llm_used: true` on one test question, then repeat with a key disabled or quota zero and check the deterministic result and manual controls. Provider mocks cover the same contract locally. Production activation and live charges require credentials and confirmation of the target deployment. [Internal API specification](api-specification.md#4-danh-mục-endpoint)
