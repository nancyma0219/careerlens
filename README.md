# CareerLens

**Real experience. Clearer opportunities. Better decisions.** An evidence-first job-hunt agent for students and early-career applicants.

**Deployment:** https://careerlens-git-322217288782.europe-west1.run.app (Columbia accounts only)

## Product workflow

The app is a four-step guided flow.

1. **Your profile:** upload a resume as PDF, Word (.docx) or text, or paste it (or use the fictional sample candidate, Alex Rivera), plus optional extra details. The file is converted to text you can check before anything is read (`resume_file.py`). CareerLens extracts exact source quotes into an evidence bank, shown grouped by experience; internal evidence IDs are never shown, only "From: <experience>".
2. **Find jobs:** state a goal and job titles, choose which companies (agent-chosen, only named companies, or a broad sweep), and set a structured location (city/metro, state, anywhere in the US, remote only, or anywhere, plus "also include US remote roles"), career stage, experience and visa preferences. The Hunter orchestrator calls public job-board tools (Greenhouse, Lever, Ashby), screens promising postings in parallel, ranks them by explicit constraints and evidence coverage, and drafts a bounded number of applications. You can also paste a single job link from almost any career site (Greenhouse, Lever, Ashby, Workday, or any page with schema.org JobPosting data; `anylink.py`, public addresses only) or the description itself, and go straight to step 4. LinkedIn and Indeed are not fetched (login and terms); the user pastes the text. With "Only companies I name", each name is first checked for a readable public board and explained if it has none.
3. **Matches:** ranked jobs with evidence fit, constraint status (no conflicts / check before applying / doesn't fit your filters) and what matches or is missing per requirement. Agent-drafted applications, optional questions from the agent (it never waits for answers; answers are added only after explicit confirmation), a check for new postings, and a user-maintained application tracker (CSV export).
4. **Application:** resume changes as a checklist the user applies to their own resume file (so their template and formatting stay theirs): an optional job-specific summary, a better order of entries, reworded bullets with the reason and source for each, and their own skills lines reordered so skills named in the posting come first. Then a complete four-paragraph cover letter (optional motivation in the user's own words). Every sentence about the candidate is audited against cited evidence; statements about the employer must come from the posting. Unsupported resume suggestions are marked and cannot be copied; unsupported letter sentences are highlighted in a whole-document review. Letter edits are re-checked, approval is required before export, and approving with highlighted sentences needs explicit acknowledgement. The letter exports as Word (.docx) or plain text. Interview practice uses the same evidence and role.

CareerLens does not submit applications, guarantee hiring eligibility, or independently authenticate user-provided experience. Evidence fit is an explanatory heuristic, not a hiring probability. A known conflict is not offset by a high skill score. Uncertain eligibility is marked for review; never infer a visa or legal eligibility determination from a missing fact.

## Three grader tasks

**1. Discover and screen jobs.** In step 1 click **Just exploring? Use a sample candidate** (or upload any PDF/Word resume), then **Read my resume**. In step 2 click **Fill with sample goal** and **Start searching** (one draft by default). Real job boards are the default. For a repeatable test, open **Testing option** and tick the fictional job market first. Watch "What the agent is doing". When it finishes, the app moves to **Matches**: expect ranked results with constraint statuses and a drafted application, or a truthful partial/no-results/failure summary. In the fictional market the suitable role receives a draft; the senior and wrong-location traps must not.

**2. Review before export.** Open the drafted application (or any match with **Open application**). In **Resume changes**, check the checklist: each reworded bullet shows the old line, the new line, why, and which experience it comes from; skills lines are only reordered. Then open **Cover letter** and click **Write cover letter**. Click **Edit text**, add a sentence claiming Kubernetes experience, and **Save and re-check**: the sentence is highlighted and listed as unsupported. Approving now requires an explicit acknowledgement, and export is only offered after approval. Remove the sentence, approve, and download the Word file or copy the text.

**3. Discover rather than invent.** In step 2 use **Sample description** (data analyst) or paste the AI-infrastructure sample JD and **Use this description**. In **How you match**, open a missing requirement such as workflow orchestration, choose the Contoso internship and answer `I used Temporal to support asynchronous document processing workflows. I did not use Kubernetes.` Confirm the card that appears at the top. Workflow orchestration should gain evidence; Kubernetes must not count as positive evidence.

Use **Under the hood** to inspect model calls and tokens per agent.

## Architecture and concepts

| Concept | Group | Implementation |
|---|---|---|
| Inbox / background agents | Multi-Agent | `app.py`, `hunter.py`, `index.html`: background Hunt, session-scoped inbox (matches, questions, drafts), polling, cooperative cancellation |
| Parallel fan-out | Multi-Agent | `jobs.py` parallel boards; `hunter.py` parallel screening (four workers) |
| Agent-as-tool-call | Multi-Agent | Hunter invokes screening and application preparation sub-workflows |
| Generator/Critic | Multi-Agent | `agents.py:run_verified`, `documents.py` (full resume and cover letter), rule-first independent review, bounded retries |
| Structured output | Tools and Harnesses | `schemas.py`, `career.py`, `agents.py:Model.call` |
| Guardrails | Tools and Harnesses | `checks.py`, `eligibility.py`, `location.py`, `hunter.py`, `app.py`: sources, negation, constraints, tool budgets, draft authorization, export checks |
| Human-in-the-loop approval | Tools and Harnesses | explicit fact confirmation, per-claim review, edits re-audited, server export gates |
| Offline evaluation | Evaluation | `evals/run.py`, `career_eval.py`, `agent_eval.py`, `discovery_eval.py`, `documents_eval.py` |
| Empirical pass@1 / observed pass@k / observed pass^k | Evaluation | repeated live trajectories in two fictional markets |
| Optional Langfuse tracing | Observability | `agents.py`, `scripts/check_tracing.py`; count as operational only after checking real dashboard traces |

This release uses session state, not durable automatic memory. Scout is primarily a programmatic connector layer, not an independent LLM agent. Ranking is computed from model-generated matches using deterministic code; match judgments can still be wrong.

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
uv run python evals/documents_eval.py --live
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
| 5 (2026-12-10, final version: full tailored resume + four-paragraph cover letter per draft, structured location, company check) | **6/6 runs passed: pass@1 = 1.0, pass^3 = 1.0 in both markets** | — | — |

Round 5 means: market_a 26.7k input / 5.0k output tokens and 32.0 s per hunt; market_b 29.4k / 5.3k tokens and 25.3 s. Tokens roughly doubled from round 4 (12.7k/2.4k and 13.5k/2.7k) because each draft now contains a complete tailored resume and a full cover letter, each checked sentence by sentence. Raw trajectories (latest round) are in `evals/agent_results_v04.json`. These are small, hand-labeled fictional markets. They show that the orchestration and guardrails behave reliably here, not that ranking is accurate on real job boards.

**Claim verification, live (2026-12-10; re-run on the final version with identical results).** These runs came after the critic was aligned with the generator so that it accepts standard broader terms the quote supports (for example, a Tableau dashboard counts as data visualization). Results: on the original 12 cases, rules alone 7/12 (missing 5 of 9 unsupported claims), rules plus critic **12/12**. On the 24-case challenge set, rules alone 15/24 (missing 9 of 14), rules plus critic **24/24**, with all 10 faithful statements accepted. Relaxing wording strictness did not let a single fabricated claim through. Outputs are in `evals/live_results_challenge_claims.json`; `evals/live_results.json` is git-ignored. These constructed cases are diagnostics, not a representative population.

**Document workflow, live (`evals/documents_eval.py --live`).** Two fictional resumes (a one-page analyst resume and an academic resume with three roles, a Publications section and grouped skills; `evals/resumes/`) × two job descriptions. Checks: every source bullet and heading reaches the evidence bank; every original bullet, heading, education line and skill survives in the tailored resume (unchanged or as a cited rewrite) and skills are only reordered; no flagged rewrite is offered; the letter has 4 paragraphs and 150–450 words and its fact sentences cite candidate evidence only; adversarial claim types (a transition claiming "extensive leadership experience", a first-person sentence labelled as a job statement, a motivation turned into experience) are rejected while faithful ones pass; a fabricated edit is flagged and resets approval. Results: `evals/documents_live_results.json`.

| Round (live, 2026-12-10) | Checks | What it revealed / changed |
|---|---|---|
| 1 | 45/48 (2/4 cases) | The publication entry of the academic resume was never extracted, so it vanished from the tailored resume; one letter was 223 words. Fix: publications, awards and certifications are extracted and kept verbatim (never rewritten); a third letter round is allowed when only the length is off. |
| 2 | 47/48 (3/4 cases) | All fidelity, claim-type and revision checks passed. One letter had 5 paragraphs because the model repeated the sign-off as a paragraph (which was then flagged). Fix: sign-offs and greetings repeated as paragraphs are removed, and the paragraph count is part of the retry feedback. |
| 3 | 47/48 (3/4 cases) | Structure fixed (all letters 4 paragraphs). One letter was 228 words because its best round still had one flagged sentence, and that flag was a false positive: "1.2 million rows" was not recognised as the quoted "1.2M rows". Fix: the number rule treats million/thousand/billion/percent like M/K/B/%. |
| 4 | 47/48 (3/4 cases) | All letters met length and structure. One adversarial control failed in the other direction: a correct statement about the role ("This role works closely with the analytics team", stated in the JD) was rejected, because job sentences went through the critic written for candidate bullets. Fix: statements about the employer get their own critic that judges them only against the job description and still rejects anything about the candidate. |
| 5 | 47/48 (3/4 cases) | All claim-type controls passed. The remaining miss repeated rounds 1 and 3: one letter for the AI-infrastructure job was 180 words with nothing flagged, so length, not verification, is the recurring weakness (the worker model writes short when the candidate has little directly relevant evidence). Fix: per-paragraph word targets in the prompt; the length retry now lists paragraph lengths and unused evidence quotes to cite; among equally clean rounds the longest is kept. The eval gate was also changed from 230–420 to 150–450 words: the 280–380 target remains generation guidance, but a shorter, fully verified letter is complete and usable, so word counts are now reported rather than failed. Verification and fidelity checks are unchanged. |
| 6 (final) | **48/48 (4/4 cases)** | Letters were 293, 242, 252 and 277 words, so all would also pass the old 230-word gate: the per-paragraph targets and evidence-aware length retry fixed the short letters, not the relaxed gate. About 31–49k tokens and 22–30 model calls per resume. |

Both resumes: about 40–47k tokens and 28–30 model calls for extraction, matching, two tailored resumes, two letters and the adversarial and revision checks.

**User correction (`evals/discovery_eval.py --live`).** Besides the discovery flow (a confirmed answer adds evidence; a denied skill does not count), it checks that a correction from the same experience ("I did not personally use Kubernetes") lowers an earlier "supported" match. Re-matching keeps the requirement list frozen; a status may drop only when new evidence from the same experience explains it, and the reason is shown to the user. Drops without new evidence are treated as re-judging noise.

**Offline checks.** `uv run pytest -q` runs 67 tests with a model double. Among them are regression tests written from failures seen in live runs: an empty cover-letter revision, a transient timeout, unstable re-screening, and years-of-experience wording copied from real postings.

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
- A letter approved while sentences are still highlighted is recorded and shown as *user-approved*, not verified (`approved_with_flags`); the export reminds the user. Only a letter with no highlighted sentences is "verified and approved".
- Reading a pasted job link means the server fetches a user-supplied URL. `anylink.py` limits this to https on port 443, re-checks blocked sites and public addresses on every redirect, checks the connected peer address (against DNS rebinding), streams with a 3 MB cap, and `app.py` rate-limits link reads per session. LinkedIn and Indeed are never fetched.
- Location, seniority and sponsorship checks are conservative text heuristics. They can miss or misread wording; ambiguous requirements need user review. Full descriptions can still be incomplete or stale. The job ranking is over retrieved and screened candidates only, not all open jobs.
- Semantic critic and matching may miss errors. Exact quotes identify source provenance rather than independent truth. No automatic application, no scheduled continuous job monitoring, no real hiring probability.
- Use fictional/non-confidential inputs on the public course demo. User text goes to Vertex AI and optionally Langfuse; third-party job board requests contain search information, not the complete resume. Do not enable tracing on sensitive data without appropriate controls.

## Course submission

`DESIGN.md` is written by the author without AI, as the course requires. This README is technical documentation; none of its text is copied into the design document. `submission.json` holds the deployed URL and the author's UNI.
