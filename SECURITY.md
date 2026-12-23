# Security policy

GIU MCP holds students' encrypted university credentials and reads their courses and grades, so security reports matter a lot to us. Thank you for taking the time.

## Reporting a vulnerability

**Please don't open a public issue.** Report it privately:

1. On GitHub: [Report a vulnerability](https://github.com/pierreofficial/mcp-giu/security/advisories/new) (private vulnerability reporting), or
2. By email to pierre.remon.raafat@gmail.com with "Security" in the subject.

Include what you found, the steps to reproduce it and the impact you expect. Don't include anyone's password, student ID or grades. If you need an account to show the problem, use your own.

We'll reply as soon as we can and keep you updated until it is fixed. We're happy to credit you once the fix is live, if you want.

## Scope

In scope:

- The MCP server and its sign-in page at `https://connect.giu.unimcp.online`, including OAuth, the encrypted credential vault and per-student isolation
- Anything that lets GIU MCP change something in the GIU CMS or student portal (it must be read-only)
- Anything that could lock a student's university account
- The Telegram notifications (GIU Alerts, [@mcpuni_bot](https://t.me/mcpuni_bot))
- The code in this repository, and the website at `https://giu.unimcp.online`

Out of scope:

- The GIU CMS and student portal themselves. Report those to the university
- Attacks that need a compromised device or AI app account of the student
- Denial of service by heavy traffic, and automated scanner output without a working impact

## Testing rules

- Only test with your own GIU account. Never try other students' usernames or passwords: a few failed logins lock their university account.
- Don't send write requests to the CMS or portal, and keep request rates low.
- Stop and report as soon as you can show the problem. Don't keep, share or change other people's data.

Only the latest version (the `main` branch, which is what runs in production) gets security fixes. How the system protects students is described in [docs/engineering/security.md](docs/engineering/security.md).
