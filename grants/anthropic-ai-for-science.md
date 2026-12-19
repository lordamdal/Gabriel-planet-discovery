# Anthropic AI for Science request (draft, university route)

**Draft, not submitted.** Up to $20,000 in API credits for six months. Applications are reviewed on the first Monday of each month.

The program is for researchers at academic or nonprofit research institutions, and the official rules ask for the institution's consent. The exact form questions weren't visible, so the text below fits a team, project and impact description; cut it to the form's limits.

## Team

[Name], [role] at [university]. Lead developer of Gabriel, an open-source AI agent that searches NASA TESS light curves for transiting planets, and author of a research paper in preparation on planet discovery with an AI agent. [Collaborators.]

## Project

Gabriel gives Claude the same 13 tools as a fixed search pipeline: data download, detrending, a GPU transit search, automated vetting (including LEO-Vetter), catalogue cross-matching and reporting. Claude acts as the scientist, choosing steps and classifying each signal, while the software blocks the label "new candidate" unless vetting ran and the catalogues were checked. After each run, an audit checks that every number in Claude's report came from a tool.

In December 2026 the fixed pipeline searched 27,233 dwarf stars near the south ecliptic pole on a GPU cluster: 81 signals were flagged, 73 survived hand review, and further statistical, hold-out and pixel tests left a few strong candidates. None is a confirmed planet.

The credits would pay for the agent side of the research paper: running Claude as the scientist on the same stars and on a labelled benchmark of known planets and known false positives, so the agent's decisions can be compared fairly with the fixed pipeline and with human review.

## Impact

- A measured answer to how well an AI agent does at real transit vetting, against a fixed pipeline and human review, with every decision logged.
- Open-source tools for auditable AI-run science: the grounding audit, sealed predictions and full run records.
- Planet candidates for follow-up, released openly.

## Safety and openness

All data are public (TESS, Gaia, NASA Exoplanet Archive). No personal or sensitive data are used. Code and results are public on GitHub.
