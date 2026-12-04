# Job Search Agent — AI-assisted role matching

A personal project exploring how an AI assistant can make job discovery more focused and explainable. The agent collects vacancies from configured public career boards, screens them for location and role relevance, and uses a language model to compare each job description with a structured evidence profile.

This repository is a **public portfolio edition**. It contains source code, tests and generic configuration examples only. It intentionally excludes personal application history, private candidate data, API credentials and scheduled automation.

## Why I built it

I wanted to address a practical problem: job searching creates a large volume of listings, but a title or keyword match rarely tells you whether a role is genuinely suitable. The project explores a more structured approach: compare the actual requirements with evidence, distinguish mandatory from preferred criteria, identify gaps, and make the reasoning visible before deciding whether to apply.

## What it does

- Collects job listings from configured public ATS/company career-board sources.
- De-duplicates roles and applies recency, role-track and location screening.
- Uses Gemini to assess requirements against a structured professional evidence profile.
- Separates mandatory requirements, preferred qualifications, responsibilities, seniority and location fit.
- Produces an explainable score, strengths, gaps and an Apply / Consider / Skip recommendation.
- Includes tests for matching, scoring, storage and digest formatting.

The agent is decision support only. It does not submit applications, contact recruiters or make hiring decisions. Users should verify every original job posting and assessment.

## Design principles

1. **Evidence over keywords:** role fit should be grounded in specific experience, not just matching titles.
2. **No invented qualifications:** missing or unclear requirements should be marked as gaps, not assumed.
3. **Location discipline:** remote work is not treated as permission to work from a country unless the employer makes that eligibility clear.
4. **Privacy by default:** personal candidate data and application history belong in a private local environment, not a public repository.
5. **Cost awareness:** model usage is capped and depends on the API provider's current quotas and terms.

## Project structure

```text
config/
  company_boards.yaml       # public job-board sources
  profile.example.yaml      # generic example; copy and customise locally
src/job_agent/              # application source
tests/                      # automated tests
.env.example                # environment-variable template
```

The public release intentionally does **not** include: `config/profile.yaml`, `data/`, SQLite databases, tracker exports, private GitHub Actions workflows, personal CVs, or API keys.

## Local setup

Requirements: Python 3.11 or later.

1. Clone the repository.
2. Create a virtual environment and install dependencies:

   ```bash
   python -m venv .venv
   source .venv/bin/activate  # Windows: .venv\Scripts\activate
   pip install -r requirements.txt .
   ```

3. Copy `config/profile.example.yaml` to `config/profile.yaml` and edit it with your own verified professional evidence. Keep `config/profile.yaml` private; it is excluded by `.gitignore`.
4. Copy `.env.example` to `.env` and set the API key for your chosen model provider. Never commit `.env`.
5. Run the agent locally:

   ```bash
   python -m job_agent --dry-run
   ```

The dry-run option prints the digest instead of publishing it.

## Privacy and safe operation

- Do not add a real job-history database, tracker CSV, CV, email address, phone number, salary preferences or personal application notes to this public repository.
- Do not commit API keys, GitHub tokens, `.env` files or credentials.
- The configured Gemini provider receives the professional evidence profile and public job-posting content for matching. Review the provider's current data-use terms before sending any personal information.
- GitHub notification output is designed for a **private repository only**. The notifier includes a visibility check and refuses to publish a personal job digest to a public repository.
- The scheduled GitHub Actions workflow used in the personal setup is deliberately omitted from this public portfolio edition. If you build a private deployment, configure its workflow and secrets there, not in this public repository.

## Configuration

- `config/company_boards.yaml`: public career-board sources supported by the adapters.
- `config/profile.example.yaml`: schema and examples for role tracks, location, languages and experience evidence.
- `.env.example`: names of environment variables used by the application.

## Run tests

```bash
pytest
```

## Technology

Python · Gemini API integration · GitHub API integration · SQLite · YAML · pytest · GitHub Actions (private deployment only)

## Development notes

This is an iterative personal project developed with AI-assisted coding. The product direction, requirements, configuration priorities, testing and iterative refinements were shaped through hands-on use of the job-search workflow.

## Licence

MIT. See [LICENSE](LICENSE).
