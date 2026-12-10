# CareerLens

**Real experience. Clearer opportunities. Better decisions.** An evidence-first job-hunt agent for students and early-career applicants.

**Deployment:** `REPLACE_WITH_CLOUD_RUN_URL`

## Product workflow

1. **Profile:** paste a resume and optional project details. Extract exact source quotes into an evidence bank. Download/import a private Career Passport to reuse your source material and confirmed clarifications; imported content is extracted again, not trusted as approved output.
2. **Find jobs:** state a goal, select a search scope, and set location, career stage, experience and sponsorship preferences. The Hunter orchestrator calls public job-board tools, screens promising postings in parallel, ranks screened roles by explicit constraints and evidence coverage, and prepares a bounded number of application drafts.
3. **Inbox and tracker:** receive shortlists, clarification questions and drafts. Open any screened role to inspect requirements, answer questions and re-screen. The tracker records user-reported stages. Check for new results manually. Stop a running hunt if needed.
4. **Workbench:** use a discovered posting or paste a JD. Review evidence gaps, compare roles, and generate resume changes, cover-letter bodies and application answers. Every proposed factual claim is checked against cited evidence; rejected resume changes preserve the original. Editing resets approval and triggers re-verification. Export requires human review. Optional motivation text is scoped to the draft, not silently added to the experience bank.
5. **Interview:** generate preparation questions and evaluate practice answers against the same evidence bank and role. The coaching feedback is not an expert-validated assessment.

CareerLens does not submit applications, guarantee hiring eligibility, or independently authenticate user-provided experience. Coverage is an explanatory heuristic, not a hiring probability. A known conflict is not offset by a high skill score. Uncertain eligibility is marked for review; never infer a visa or legal eligibility determination from a missing fact.

## Three grader tasks

**1. Discover and screen jobs.** Load the sample candidate, build the evidence bank, then start a Hunt with one draft. Real search is the default. For a repeatable test of orchestration, explicitly select **Fictional demo market** before starting; this calls the configured model on fixed fictional board responses, not the live market. Watch the activity log and ranked table. Expect ranked results, explicit constraint statuses, and an inbox shortlist or a truthful partial/no-results/failure state. With a successful fixture run, a suitable fictional role should receive a draft; the senior/wrong-location traps must not receive automatic drafts. Fixture roles are labeled fictional and have no external application links. Real job availability and model tool choices vary.

**2. Review before export.** Open a ready draft in the inbox. Try exporting before reviewing: the backend rejects an incomplete review. Approve one valid revision and reject another, and resolve all remaining pending items. Export the resume and evidence report. Rejected/fallback items retain their original wording. For application materials, review each valid claim; no approved claims means no export. Edit a bullet to assert unsupported Kubernetes experience and attempt re-verification: it must not become exportable. A role can also be opened from the shortlist without automatically preparing a draft.

**3. Discover rather than invent.** Select the sample AI infrastructure JD and match it against the original profile. Inspect the missing/partial requirements. If the orchestration question is present, answer with `I used Temporal to support asynchronous document processing workflows. I did not use Kubernetes.` Select the relevant internship, propose the clarification, then explicitly confirm it. Inspect the new exact quote. Re-match or re-screen; workflow orchestration should gain evidence, but denied Kubernetes experience must not count as positive evidence. The exact matching classifications remain model-dependent. Download the Career Passport and import it into a fresh workspace to demonstrate source reuse without carrying over approval status.

Optional: generate an application answer or interview plan for the selected role, then practice a question. Use the trace panel to inspect model calls and tokens.

## Architecture and concepts

| Concept | Group | Implementation |
|---|---|---|
| Inbox / background agents | Multi-Agent | `app.py`, `hunter.py`, `index.html`: background Hunt, session-scoped inbox, polling, cooperative cancellation |
| Parallel fan-out | Multi-Agent | `jobs.py` parallel boards; `hunter.py` parallel screening (four workers) |
| Agent-as-tool-call | Multi-Agent | Hunter invokes screening and application preparation sub-workflows |
| Generator/Critic | Multi-Agent | `agents.py:run_verified`, `career.py:material`, rule-first independent review, bounded retries |
| Structured output | Tools and Harnesses | `schemas.py`, `career.py`, `agents.py:Model.call` |
| Guardrails | Tools and Harnesses | `checks.py`, `eligibility.py`, `hunter.py`, `app.py`: sources, negation, constraints, tool budgets, draft authorization, export checks |
| Human-in-the-loop approval | Tools and Harnesses | explicit fact confirmation, per-claim review, edits re-audited, server export gates |
| Offline evaluation | Evaluation | `evals/run.py`, `career_eval.py`, `agent_eval.py`, `discovery_eval.py` |
| Empirical pass@1 / observed pass@k / observed pass^k | Evaluation | repeated live trajectories in two fictional markets |
| Optional Langfuse tracing | Observability | `agents.py`, `scripts/check_tracing.py`; count as operational only after checking real dashboard traces |

This release uses session state, not durable automatic memory. Career Passport is user-managed source portability. Scout is primarily a programmatic connector layer, not an independent LLM agent. Ranking is computed from model-generated matches using deterministic code; match judgments can still be wrong.

## Data and model services

- Greenhouse, Lever and Ashby public job-board feeds (read-only, no keys needed). A bundled 78-company directory provides starting points; live availability has not been rechecked for this release. Board-slug discovery is heuristic and can misidentify companies; check official posting links.
- Optional Adzuna aggregator via `ADZUNA_APP_ID` and `ADZUNA_APP_KEY`; snippets cannot be used for automatic drafts. Truncated descriptions are also flagged. No claim of comprehensive market coverage.
- User resume, supplement and confirmed clarifications; synthetic sample profile and two explicitly fictional markets for testing.
- Google Vertex AI via LiteLLM. Default worker `vertex_ai/gemini-3.5-flash-lite`; orchestrator `vertex_ai/gemini-3.5-flash`, configurable through `MODEL` and `AGENT_MODEL`.

## Run locally

Python 3.10+ (3.12 recommended), uv, an existing Vertex AI project and Application Default Credentials. Do not share keys or upload them to GitHub. An existing local `.env` may be copied privately into this separate working directory.

```bash
uv sync --locked
# Only if existing ADC are not working:
gcloud auth application-default login
export GOOGLE_CLOUD_PROJECT=YOUR_PROJECT_ID
export VERTEXAI_PROJECT="$GOOGLE_CLOUD_PROJECT"
export VERTEX_LOCATION=global
uv run uvicorn app:app --host 127.0.0.1 --port 8000
```

Open http://127.0.0.1:8000. Optional tracing: `uv sync --locked --extra tracing`, configure Langfuse keys privately, then `uv run python scripts/check_tracing.py`. Check that the trace actually arrives. Tracing may capture personal input, so use fictional data when enabled.

## Evaluation and reproducibility

```bash
uv run pytest -q
uv run python evals/agent_eval.py
uv run python evals/run.py
uv run python evals/run.py --cases challenge --claims-only
# Real model calls (Vertex credentials required):
uv run python evals/run.py --live
uv run python evals/run.py --live --cases challenge --claims-only
uv run python evals/career_eval.py --live
uv run python evals/discovery_eval.py --live
uv run python evals/agent_eval.py --live -k 3 --market all
# Live board availability:
uv run python scripts/check_boards.py
```

**Live agent trajectories (2026-12-09, orchestrator `gemini-3.5-flash`, workers `gemini-3.5-flash-lite`).** `agent_eval.py --live -k 3 --market all` runs the real orchestrator 3 times on each of two fictional markets (6 hunts in total). Each trajectory is scored against 15 deterministic checks: best fit screened and ranked first, drafts only for acceptable roles and never for traps, location and known-conflict enforcement, no invented job ids, evidence bank unchanged, every resume or letter claim cited or blocked, budgets respected, and human review still required. Four live rounds are recorded as found, since the failures are what led to the fixes:

| Round | Result | What failed | Fix |
|---|---|---|---|
| 1 | 5/6 runs passed | market_a run 3: the cover-letter revision came back empty, discarding round 1's usable sentences | `career.material` keeps the revision with the most verified sentences (`tests/test_best_round.py`) |
| 2 | 5/6 runs passed | market_b run 1: one Vertex call timed out after 55 s, ending the hunt early. It failed safely: no drafts, evidence unchanged | `agents._completion` retries a transient timeout, 429 or 5xx error once with backoff; real errors are not retried (`tests/test_retry.py`) |
| 3 | **6/6 runs passed: pass@1 = 1.0, pass^3 = 1.0 in both markets** | — | — |
| 4 (2026-12-10, after the re-screening, tailoring and eligibility changes and the rename) | **6/6 runs passed again: pass@1 = 1.0, pass^3 = 1.0 in both markets** | — | — |

Round 4 means: market_a 12.7k input / 2.4k output tokens and 19.0 s per hunt; market_b 13.5k / 2.7k tokens and 22.2 s. Raw trajectories (latest round) are in `evals/agent_results_v04.json`. These are small, hand-labeled fictional markets. They show that the orchestration and guardrails behave reliably here, not that ranking is accurate on real job boards.

**Claim verification, live (2026-12-10).** These runs came after the critic was aligned with the generator so that it accepts standard broader terms the quote supports (for example, a Tableau dashboard counts as data visualization). Results: on the original 12 cases, rules alone 7/12 (missing 5 of 9 unsupported claims), rules plus critic **12/12**. On the 24-case challenge set, rules alone 15/24 (missing 9 of 14), rules plus critic **24/24**, with all 10 faithful statements accepted. Relaxing wording strictness did not let a single fabricated claim through. Outputs are in `evals/live_results_challenge_claims.json`; `evals/live_results.json` is git-ignored. These constructed cases are diagnostics, not a representative population.

**Offline checks.** `uv run pytest -q` runs 35 tests with a model double. Among them are regression tests written from failures seen in live runs: an empty cover-letter revision, a transient timeout, unstable re-screening, and years-of-experience wording copied from real postings.

Evaluate success and failure counts, unsupported claim detection, faithful retention, constraint compliance, question relevance, and per-model latency/token cost. Three repeats per market do not estimate general reliability. Never report scripted pass rates as live model accuracy. For real-user usefulness, ask volunteers to complete an actual search and note time to shortlist, irrelevant roles, edits, and blockers; no user study has been conducted here.

## Deploy to Cloud Run

Use the course-required GitHub continuous deployment with the root Dockerfile. Keep one worker and one maximum instance for in-memory state. Use instance-based CPU allocation for work after HTTP responses; keep one minimum instance during grading if budget permits. Cloud Run can still terminate/restart instances; background work is not durable. Configure Vertex AI User for the service account and the environment variables above. The Docker build has not been executed here.

For an existing service (replace placeholders with your actual service and region):

```bash
gcloud run services update YOUR_SERVICE --region YOUR_REGION \
  --no-cpu-throttling --max-instances=1 --min-instances=1 \
  --memory=1Gi --concurrency=20 --timeout=300
```

Instance-based CPU and minimum instances may incur idle costs. Keep deployment available for grading; monitor billing. Test `/health`, all three grader tasks, a real-board hunt, and an explicit fictional-market hunt in an incognito window. Fill in the real deployment URL in README and `submission.json` and actual author(s).

## Limitations and privacy

- In-memory sessions expire lazily after inactivity and disappear on restart. Same-tab refresh can recover a still-live session; this is not a durable account system. Passport contains private source material, not a trusted identity or saved approvals. The session token is a bearer credential; do not share it.
- Maximum three concurrent hunts per process; bounded search attempts, 12 orchestrator turns, 24 tool calls, eight screening attempts, up to three questions and three application packets. A cooperative 220-second deadline and cancellation stop later work, but cannot guarantee immediate termination of in-flight model/HTTP requests. Partial results can be useful.
- Location, seniority and sponsorship checks are conservative text heuristics. They can miss or misread wording; ambiguous requirements need user review. Full descriptions can still be incomplete or stale. The job ranking is over retrieved and screened candidates only, not all open jobs.
- Semantic critic and matching may miss errors. Exact quotes identify source provenance rather than independent truth. No automatic application, no scheduled continuous job monitoring, no real hiring probability.
- Use fictional/non-confidential inputs on the public course demo. User text goes to Vertex AI and optionally Langfuse; third-party job board requests contain search information, not the complete resume. Do not enable tracing on sensitive data without appropriate controls.

## Course submission

Write your own `DESIGN.md` without AI, as required by the course. No submission design document is included. The README and upgrade notes are technical reference materials, not text to copy into that assignment. Preserve your own `.git`, `.env`, design document, historical evaluations and submission metadata when merging the upgrade.
