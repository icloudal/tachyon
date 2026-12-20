# Security policy

Tachyon runs code on other people's servers and stores their credentials. We take every report seriously.

## Supported versions

Tachyon is in early development. Only the latest release on the `main` branch receives security fixes.

| Version | Supported |
|---|---|
| 0.1.x (main) | Yes |
| older | No |

## Report a vulnerability

**Please do not open a public issue.** Use GitHub's private vulnerability reporting instead:

1. Open the **Security** tab of this repository.
2. Click **Report a vulnerability**.
3. Describe the problem, the affected version, the steps to reproduce and the possible impact.

What happens next:

- You get a first answer within 7 days.
- We confirm the problem, work on a fix and agree with you on a date for publication.
- If you wish, you are credited in the release notes.

Please give us a reasonable time to fix the problem before you publish details. Do not access data that is not
yours, do not degrade other people's installations, and only test against your own installation.

## Scope

In scope, among others:

- Escaping a job container, reaching the database, Redis or the Kubernetes API from a job
- Reading, decrypting or leaking credentials, vault passwords or tokens (also through the job output), or reading
  secrets from an external vault (Vault, OpenBao, Azure Key Vault) that is not released for the project
- Bypassing sign-in, the second factor, the lockout or project permissions, also through the REST API, API tokens
  or the OpenID Connect and LDAP sign-in (for example a manipulated ID token or an LDAP filter injection)
- Changing or deleting audit log entries
- Cross-site scripting, CSRF, SSRF (for example through Git URLs) or open redirects

Out of scope:

- Problems in playbooks or roles of your own repositories
- Installations that ignore the deployment guide (for example `TACHYON_ENV=dev` on the internet, a public
  Kubernetes API or database)
- Reports from automated scanners without a demonstrated impact

## Hardening notes for operators

- Never run `TACHYON_ENV=dev` or the local executor on a reachable server.
- Keep `TACHYON_ENCRYPTION_KEYS` outside the database backups and rotate keys by adding a new first key.
- Turn on secret encryption in k3s and restrict port 6443 to your admin network.
- Set `TACHYON_TRUSTED_PROXIES` behind a reverse proxy, otherwise the proxy IP counts as the client IP.
