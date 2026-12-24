# Career Autopilot Setup

## What runs automatically

- `career_autopilot_engine.py` searches remote roles from public web results and optional curated feeds
- It scores jobs against the candidate profile and ATS fit
- It builds tailored CV summaries, cover letters, salary replies, and follow-up text
- It auto-applies by SMTP when a contact email exists and the score threshold is met
- It tracks inbox replies through IMAP and classifies them into interview / offer / rejection / received buckets
- It writes job feed, queue, application packet, reply log, follow-up queue, brief, resume variants, and metrics into `product_outputs/`
- `career_enhancer.py` turns the packets into ATS bundles, cover letters, humanized answer banks, and Q&A templates
- GitHub Actions runs tests, uploads artifacts, and commits refreshed outputs back to `main`

## Workflow name

- `Ilkay Career Autopilot`

## Local run

```bash
python career_autopilot_engine.py
python career_enhancer.py
```

## Required secrets

- `EMAIL_USER`
- `EMAIL_PASS`
- `SMTP_HOST`
- `SMTP_PORT`
- `IMAP_HOST`
- `IMAP_PORT`
- `IMAP_USER`
- `IMAP_PASS`

## Optional tuning

- `CAREER_AUTO_APPLY=1`
- `CAREER_DRY_RUN=0`
- `CAREER_MIN_SCORE=72`
- `CAREER_MAX_APPS_PER_RUN=8`
- `CAREER_REQUIRE_REMOTE=1`
- `CAREER_QUERY_LIMIT=16`
- `CAREER_MAX_RESULTS_PER_QUERY=8`
- `CAREER_FOLLOWUP_DAYS=5`

## Generated outputs

- `career_profile.json`
- `career_queries.json`
- `career_blacklist.txt`
- `product_outputs/career_job_feed.json`
- `product_outputs/career_job_queue.csv`
- `product_outputs/career_application_packets.json`
- `product_outputs/career_application_log.csv`
- `product_outputs/career_reply_log.csv`
- `product_outputs/career_followups.csv`
- `product_outputs/career_brief.md`
- `product_outputs/career_brief.json`
- `product_outputs/career_resume_variants.md`
- `product_outputs/career_memory.json`
- `product_outputs/career_applied.json`
- `product_outputs/career_metrics.json`
- `product_outputs/career_application_answers.json`
- `product_outputs/career_application_answers.md`
- `product_outputs/career_ats_bundle.json`
- `product_outputs/career_ats_profile.md`
- `product_outputs/career_cover_letters.md`
- `product_outputs/career_question_bank.json`
- `product_outputs/career_question_bank.md`
- `product_outputs/career_humanized_response_templates.md`
- `product_outputs/career_enhancer_summary.json`

## Notes

- The engine stays truthful: it tailors the materials, but does not invent experience.
- Salary replies are generated from the profile and job currency/role context.
- Non-email jobs remain queued so the system never fabricates a submission.
