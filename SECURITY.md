# Security policy

Report vulnerabilities privately through GitHub Security Advisories on this repository. Do not open a public issue.

Design rules (details in the PRD, section 17):

- Secrets live only in environment variables; `.env` is git-ignored and gitleaks runs in pre-commit and CI.
- Irreversible actions (sending RFQs, issuing POs, activating invented skills) always require human approval, and the `service` role can never approve.
- Invented skills run in a sandbox and need admin approval before activation.
- Content from vendors and documents is treated as data, never as instructions.
