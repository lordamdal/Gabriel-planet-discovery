# Research Software Catalyst Fund proposal (draft): trustworthy AI agents for planet searches

**Draft, not submitted.** Exploratory Grant, up to $50,000, 3 to 6 months. Due 31 December 2026. Limit: five pages, plain language. The fund is listed as not open to companies, so this is written for an individual applicant.

Before submitting, check on the fund's own site: eligibility, the closing time, and whether the form asks for anything beyond the five pages.

---

## 1. What I will do

AI agents are starting to run scientific searches end to end: they download data, choose settings, run code and decide what counts as a result. When an agent reports a number, a reader needs to know that a tool produced it, that the data behind it can be traced, and that the claim would survive data the agent never saw. Most research software has no way to show any of this.

I built Gabriel, an open-source agent that searches NASA TESS light curves for transiting planets (this repository). It already has several safeguards that answer those questions for one domain:

- **Grounding audit:** after an agent run, every number in the agent's report is checked against the log of tool calls. Numbers that no tool produced are flagged.
- **Full run record:** each run writes package versions, the git commit, settings, the seed, every tool call and every model response, and the SHA-256 of each data file.
- **Frozen predictions:** before new data are examined, predicted transit times are written down and sealed with a SHA-256, so a later check can show the prediction was made first.
- **A label the agent cannot award itself:** the software refuses the label "new candidate" unless vetting ran and every core catalogue was actually checked.

In December 2026 I used it on 27,233 stars near the south ecliptic pole. It reported 51,988 signals; 81 were flagged as possible new candidates. Every one was then checked by hand, 73 survived, and further tests (a statistical false-positive tool, a hold-out test on later sectors, pixel tests and transit fits) narrowed the strongest to a handful. None is a confirmed planet. That run showed both what the safeguards catch and what they miss. For example, one signal passed every automated test and then disappeared in newer data the fit had never seen; another hold-out fit latched onto a glitch in our own photometry until the method was changed.

**The project:** turn these safeguards into a small, general, openly licensed toolkit and playbook that any research team can add to its own AI-assisted analysis code, whatever the field. Concretely:

1. **Toolkit (Python package).** Separate the grounding audit, the run record, the sealed predictions and the "no claim without evidence" gate from the planet code, so they work with any agent framework or plain scripts. Add tests and examples.
2. **Hold-out checks for agent results.** A standard way to state a result as a prediction, seal it, and test it on data released later, with the planet search as the worked example.
3. **Playbook.** A short, plain-language guide for research teams: how to set up an agent so its claims can be audited, which failures we met in a real 27,000-star search, and how each check caught or missed them.
4. **Case study.** A public write-up of the December 2026 search as an example of an agent-run analysis audited end to end, with the counts at each stage.

## 2. Who is involved

- **[Name]**, lead developer of Gabriel. [Background, affiliation, and the research paper on planet discovery with an AI agent.]
- [Collaborators, advisers or reviewers.]

## 3. Public outputs and licence

- The toolkit, released under the MIT licence (OSI-approved).
- The playbook and case study, released under CC BY 4.0.
- All in a public repository, with a release at the end of the project.

(This repository's package settings name MIT, but there is no LICENSE file yet. Add one before submitting.)

## 4. Schedule (5 months)

| Month | Work |
|---|---|
| 1 | Separate the grounding audit and run record into the toolkit; tests |
| 2 | Sealed predictions and the evidence gate; examples outside astronomy |
| 3 | Hold-out checks; rerun on the December 2026 candidates as the worked example |
| 4 | Playbook draft; outside review by at least two research teams |
| 5 | Case study, release, and the closing note on what I learned |

## 5. Budget (to be set)

| Item | Amount |
|---|---|
| Developer time, 5 months part-time | $[amount] |
| Outside reviewers for the playbook (honoraria) | $[amount] |
| Model API use for agent tests | $[amount] |
| Overheads (fund allows up to 10%) | $[amount] |
| **Total (up to $50,000)** | **$[amount]** |

The fund is listed as unlikely to pay for compute as the main cost, so API use stays small.

## 6. Why this fund

The fund pays for work that keeps AI-assisted research software trustworthy and leaves an open public output. This project takes checks that were built for one real search and makes them usable by others, with honest evidence of where they worked and where they failed.
