# muse SNS queue

- queue/*.json: one post per file. Fields: id, platform (instagram|threads), media_type (post|reel), text, media (path under muse/, optional for Threads text), scheduled_at (ISO, KST), approved (bool), status (queued|posted|failed).
- Only approved=true and status=queued items scheduled today are posted. Daily limits: 3 muse posts, 1 reel.
- posted/*.json: results with permalink or error, written by the muse-sns workflow.
- Secrets are referenced only inside .github/workflows/muse-sns.yml.
