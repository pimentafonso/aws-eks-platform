# Security

This is a portfolio project, deployed for short sessions and destroyed after
each one. Nothing is left running between sessions except the account root
(state bucket, a read-only GitHub role, a budget and the reaper).

- No AWS keys in GitHub: CI plans through OIDC with a read-only role.
- No account IDs, email addresses or domain names are committed.
- If you find a security problem, open an issue without the details and I
  will get in touch.
