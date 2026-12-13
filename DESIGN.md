# CareerLens

## 1. User Story

Everyone looking for a job would agree that job hunting is quite a tedious process to go through. Although mass applying is a common strategy by leveraging probabilities, it would be helpful to figure out which positions are more worth applying to in the very first place. 

Sometimes, a role could sound promising but still have many restrictions. Tailoring application materials to fit each position also takes time and feels repetitive. Although some existing tools can help simplify some of the steps, one could not find anything for all. Therefore, I wanted to build an agent that can handle the entire job application process in one go. 


## 2. Design

CareerLens is built with the idea of a shared evidence bank through all stages. 

First, users can upload a resume or simply paste the contents, and add extra info if desired. The system then extracts structured facts with exact source quotes and associated experiences.

Next, the main agent Hunter runs in the background and uses tool calling to search and inspect positions. Search can also be adjusted based on analyzed results them rather than sticking to a fixed pipeline. Hunter reads public APIS like Greenhouse and has a starting directory of 78 companies. Users can also specify companies or job posts. Adzuna is available as an optional aggregator, but one would need paid credentials to actually use it.

After initial filtering, candidate jobs are screened in parallel with up to 4 workers. LLM identifies requirements and evaluates the applicant's evidences. Coverage scores are also provided. Required qualifications get greater weight and explicit conflicts against eligibilities cannot be compensated. 

One feature I particularly wanted to include was active evidence discovery. When relevant experience or information of interest seems missing, the agent asks targeted questions rather than simply making assumption. Once confirm, user's answers enter the evidence bank for reassessments of jobs.

After we know which jobs to apply, the upcoming application preparation stage combines the roles of a generator and a critic. The resume tailer gives a list of suggestes changes to fit the specific job. The cover letter helper takes users' input and generates a draft based on the JD and relevant evidence. The user can regenerate or make edits. Potential conflicts or mismatches between the evidence bank and JD will be highlighted for caution. Once satisfied, users can download it for use. 

In addition, one can see how each piece of evidence matches JD in details. There is also an interview helper, where a list of questions are provided and the user could practice answering and get feedback by interacting with the agent. Note that CareerLens never submits applications.


## 3. Evaluation

I ran 4 live evaluations and had 69 offline tests.

To verify claims, I constructed 2 labeled datasets of 12 and 24 examples for faithful rewrites and errors such as invented skills and exaggerations. Using rules alone correctly classified 7 and 15. Adding the semantic critic improved both scores to 100%.

For trajectory eval, I created 2 fictional job markets with traps like suitability and unavailable boards. Each run was evaluated against 15 deterministic checks covering ranking, constraints, tool usage, evidence integrity and application drafting. All 6 passed.

Discovery passed all 9 checks, including distinguishing confirmed experience from explicitly denied skills and correcting earlier match. Document eval passed all 48 checks on combinations of 2 fictional resumes against 2 job descriptions, covering content fidelity, completeness, unsupported claims and edits verification.

Besides, I also tested the deployed app with my own resume and real job postings from different sources. The results are overall encouraging, but larger datasets and user studies would be helpful to evaluate generalizability.


## 4. Token Cost

Used Gemini 3.5 Flash for orchestration and Flash-Lite for routine tasks. The 6 final benchmark hunts each included a drafted application. They averaged about 28k input and 5k output tokens. Based on Vertex AI listed prices, it's about $0.043/hunt. A hunt took about 28.6 seconds on average on the fictional markets, and 1 to 3 minutes for real borads which are mostly of network time. Tokens roughly doubled once drafts were being checked sentence by sentence. However, 4 cents for a usable application should be worthwhile and costs less if search only.


## 5. Metrics

Fist, we want to know how quickly users find fit jobs, how many of the recommended they actually went for, and how often they take or reject application suggestions. Then about quality, which includes job search coverage, matching accuracy, unsupported claims and false flags. We also want to measure the usefulness of clarification questions and constraint violations highlight. Last is about operations like cost/hunt, latency, completion rates, retries and failures. We can use Langfuse traces where applicable.


## 6. Risks

The biggest uncertainty was connecting the agent to the real job market. Recruitment data is relatively fragmented and many employers have their own websites. I chose public boards as a reliable starting point and added dynamic searching. Direct user input for job link and JD were also allowed to extend the scope.

It's also hard to balance factual accuracy and usefulness. For example, strict rules checkers alone can miss subtlties, but full reliance on LLM introduces great uncertainty. Fortunately, the hybrid approach with fallbacks addressed these at the same time of allowing useful rewriting.

More caution needed with reliability for autonomous execution too. So by adding execution budgets, retries, cancellation and partial result handling, unexpected failures do not have to invalidate an entire hunt. 

For privacy and security, links being fetched are restricted to public addresses and users data are stored in temporary sessions. So a production version might needs considerations for authenticated accounts and optional persistent storage.

Finally, CareerLens is essentially a tool to support decisions and streamline the application process. Final decisions are still in users' hands and require careful inspection.