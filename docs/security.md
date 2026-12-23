# Security and maturity

Tachyon holds credentials for your servers. This page says what is checked, what is not, and what is missing for
version 1.0, so that you can decide yourself.

## What you should trust, and what not

- Whoever can edit a playbook or its repository controls the target hosts. Protect the repository like the servers.
- Administrators of Tachyon and of the k3s server can use every stored credential.
- Everyone else only reaches the projects they are a member of, with the rights of their role.

The technical boundaries are listed under [Architecture](architecture.md#security-boundaries).

**Recommended:** a separate SSH key for Tachyon with only the rights it needs, a backup outside the server, and check
mode before every apply.

## What is checked

| Check | When | Where to see it |
|---|---|---|
| Automated tests against PostgreSQL, at least 90 percent of the code | every change | **Actions › CI** |
| Every address of the app and the REST API, called without login, by outsiders, by owners of other projects and by guests | every change | [`tests/test_access.py`](../tests/test_access.py) |
| Static analysis and known vulnerabilities in Python packages | every change | **Actions › CI** |
| Installation in a real k3s with a job, backup, restore and network rules | every change on `main` | **Actions › k3s** |
| Known vulnerabilities in the container images | weekly | **Actions › Security** |
| Assessment of the repository by [OpenSSF Scorecard](https://scorecard.dev) | weekly | **Actions › Security** |

## What is missing

- **No independent security test.** All checks above are automatic or done by the project itself.
- **Little experience in production.** No public reference installation yet.
- **One maintainer.** Plan how you would continue without updates: the license allows you to maintain your own version.

## Version 1.0

Version 1.0 is released when all of this is true:

1. At least three installations have run in production for three months, one of them outside the project.
2. An independent person has tested the security, and all serious findings are fixed.
3. Upgrade and restore of a backup have been tested from each version since 0.2.
4. No open bug that can lose data, disclose credentials or start the wrong job.
5. The REST API and the Helm values stay compatible until 2.0.

## Verify a download

Every published image is signed with its origin. With the [GitHub CLI](https://cli.github.com/manual/gh_attestation_verify):

```bash
gh attestation verify oci://ghcr.io/icloudal/tachyon:<version> --owner icloudal
```

## Help

- Run Tachyon with test servers and send a [pilot report](https://github.com/icloudal/tachyon/issues/new?template=pilot_report.yml)
- Report a vulnerability as described in [SECURITY.md](../SECURITY.md)
