# Ilkay Career Autopilot

Private career automation repo for remote job discovery, ATS scoring, tailored application packets, salary replies, inbox follow-up tracking, and run-level metrics.

## What it does

- Searches remote-friendly roles from public web results and optional curated feeds
- Scores jobs against the candidate profile and ATS fit
- Builds tailored CV summaries, cover letters, salary replies, and humanized answer banks
- Sends applications by SMTP when a contact email exists and the score threshold is met
- Tracks inbox replies through IMAP and classifies them into interview / offer / rejection / received buckets
- Writes queue, packet, answer-bank, ATS, cover-letter, follow-up, brief, and metrics files into `product_outputs/`
- Uploads artifacts and commits refreshed outputs through GitHub Actions

## Safety and quality

- The engine stays truthful: it tailors the materials, but does not invent experience
- Non-email jobs stay queued for later review
- Unit tests cover scoring, reply classification, and enhancer output generation

## Main files

- `career_autopilot_engine.py`
- `career_enhancer.py`
- `career_profile.json`
- `career_queries.json`
- `career_blacklist.txt`
- `CAREER_AUTOPILOT_SETUP.md`
- `.github/workflows/ilkay_career_autopilot.yml`
