# Branches, versions and releases

`main` always works. Every change is made in its own branch and only reaches `main` through a pull request with a
green **CI** check. A version is a tag on `main`.

| Name | Meaning |
| --- | --- |
| `main` | Tested state. The live demo is built from it |
| `feature/<topic>` | New function |
| `fix/<topic>` | Bug fix |
| `release/<version>` | Only the version number and the changelog |
| `v<version>` | Tag of a published version, never moved or reused |

## Set up once on GitHub

**Settings › Rules › Rulesets › New branch ruleset**:

1. Name `main`, **Enforcement status** *Active*, **Target branches › Add target › Include default branch**.
2. Turn on **Restrict deletions**, **Block force pushes**, **Require a pull request before merging** (0 approvals if
   you work alone) and **Require status checks to pass** with the check `check`.

A second one with **New tag ruleset** for the pattern `v*`, with **Restrict updates** and **Restrict deletions**,
keeps published versions unchanged.

Rulesets are available for public repositories, and for private ones with a paid plan
([GitHub documentation](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/about-rulesets)).

## Work on a change

```bash
git switch main && git pull
git switch -c feature/my-topic
# change, test, add a line under "Unreleased" in CHANGELOG.md
git add -A && git commit -m "Short description"
git push -u origin feature/my-topic
```

Then open the pull request on GitHub. Try the branch locally with `scripts/wsl-start.sh`. When **CI** is green and
you are satisfied: **Merge pull request**, then **Delete branch**.

A branch with a new database migration changes your local database. Create a backup under
**Administration › Backups** before you try it.

## Publish a version

Version numbers follow [Semantic Versioning](https://semver.org/). Before 1.0.0: a new function raises the second
number (0.1.0 → 0.2.0), a bug fix the third (0.1.0 → 0.1.1).

```bash
git switch main && git pull
git switch -c release/0.2.0
python3 scripts/release.py 0.2.0     # sets the number everywhere and closes "Unreleased" with today's date
git diff                             # check
git commit -am "Release 0.2.0"
git push -u origin release/0.2.0
```

After the pull request is merged:

```bash
git switch main && git pull
git tag -a v0.2.0 -m "Tachyon 0.2.0"
git push origin v0.2.0
```

The tag starts the workflow **Release**: all checks again, the images `tachyon` and `tachyon-runner` on ghcr.io, and
a GitHub release with the text from the changelog. It stops if the tag and the version in the code differ.

The conditions for version 1.0.0 are listed under [security and maturity](../security.md#version-10).

## Something is wrong

- Published version has a bug: `fix/<topic>`, then the next version (0.2.1). Do not move the tag.
- A merged pull request has to go: **Revert** on the page of the pull request creates one that takes it back.
