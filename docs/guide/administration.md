# For administrators

This page covers the pages under **Administration**. Installation and updates are in the
[operations guide](../operations/installation-k3s-debian13.md).

## Users

**Administration › Users › New user** creates an account. Hand over the password yourself, never by e-mail or chat. The person
changes it under **Your name › Security**.

| Setting | Effect |
|---|---|
| **Administrator** | Sees all projects and all pages under **Administration** |
| **Can create projects** | May create projects and becomes their owner. Sees nothing else in addition |
| **Active** | Off: the person cannot sign in any more. Accounts cannot be deleted, so that the audit log stays complete |

- What somebody may do in a project is decided there, under **Project › Members**. The [roles](first-job.md#1-create-a-project).
- Someone lost phone and recovery codes: open the user and click **Reset MFA**. Make sure it is really that person.
- Instead of creating every account by hand, connect [single sign-on](../operations/configuration.md#single-sign-on) or
  [Active Directory](../operations/configuration.md#ldap-and-active-directory).

## Teams

With many people, give roles to teams instead of single persons. **Administration › Teams › New team**, then add the team in the
projects with a role. A new colleague only has to join the team.

Members can come from a group of your directory. Enter it under **Group in the identity provider**:

| Source | What to enter | Note |
|---|---|---|
| Microsoft Entra ID | Object ID of the group | The app registration must send groups: *Token configuration › Add groups claim* |
| Keycloak | Name with path, for example `/ansible-admins` | Mapper *Group Membership*, claim name `groups` |
| LDAP, Active Directory | DN of the group | Only direct members count, not those of nested groups |

Tachyon compares the group at every sign-in. Members you added by hand stay.

## Projects

Owners change a project with the pencil on its **Overview** page: name, short name and a symbol or picture. After a change of the
short name, old addresses and API calls go on working.

**Delete project** is on the same page and asks for the name. It removes everything in the project, so create a backup first.

### Copy to another project

The arrow button above the lists of credentials, repositories, inventories, environments and job templates copies entries to
another project. What an entry needs comes along: a job template brings its repository, inventory and credentials. A preview shows
everything first, and nothing is overwritten.

- A copy is independent. If you change a password in the original, change it in the copy too.
- Everyone who may start jobs in the target project can use a copied credential there. Therefore only an **Owner** of both
  projects copies credentials. For everything else **Maintainer** in both is enough.
- Schedules, jobs and the provisioning callback are not copied.

## Settings

**Administration › Settings** has six cards. Every field has an ⓘ with an example. Changes apply at once.

| Card | What it does |
|---|---|
| [E-mail (SMTP)](../operations/configuration.md#e-mail-smtp) | Mail server for notifications |
| [Single sign-on](../operations/configuration.md#single-sign-on) | Sign in with Microsoft Entra ID, Keycloak or GitLab |
| [LDAP / Active Directory](../operations/configuration.md#ldap-and-active-directory) | Sign in with the Windows account |
| [Jobs](../operations/configuration.md#jobs) | CPU and memory per job, how long jobs are kept |
| [Monitoring](../operations/configuration.md#monitoring-with-prometheus) | Metrics for Prometheus |
| [Allowed targets](../operations/configuration.md#allowed-targets) | Which Git servers and webhook addresses may be used |

## Backups

**Administration › Backups** shows all backups and holds their schedule. One is created every night unless **Daily backup** is
switched off. Add at least one target outside the server: S3, Cloudflare R2, Azure, SFTP or a Windows share. A number in the menu
tells you when something failed.

Backups are encrypted. Without `TACHYON_ENCRYPTION_KEYS` nobody can read them, **you neither**: keep this key in a safe place
outside the server, and try a restore before you need it. All details: [Backups, retention and logs](../operations/backups.md).

## Audit log and components

- **Audit log**: who did what and when. Filter by action, user, project and time, and export it as CSV or JSON Lines. Nobody can
  change or delete it. Owners see the part of their project with the button on its **Overview**.
- **Components**: compares the installed packages every day with public lists of vulnerabilities. A number in the menu tells you to
  [update](../operations/installation-k3s-debian13.md#10-updates).

## Credential types

**Administration › Credential types › New type** adds your own kind of credential, for example for the API of a firewall. It has
fields, and injectors that say how the values reach the job:

```yaml
# Fields
- id: url
  label: API URL
- id: token
  label: API token
  secret: true          # stored encrypted, masked in the output
```

```yaml
# Injectors
env:
  FORTI_TOKEN: "{{ token }}"       # environment variable
extra_vars:
  forti_url: "{{ url }}"           # Ansible variable
```

Maintainers then create credentials of this type in their project and choose them in the job template under **Other credentials**.
**Windows (WinRM)** is already there.

## Secret stores and runner profiles

- **Secret stores** read passwords from HashiCorp Vault, OpenBao or Azure Key Vault instead of storing them in Tachyon:
  [how to connect one](../operations/configuration.md#secret-stores).
- **Runner profiles** decide on which Kubernetes nodes the jobs of a project run, for example only in the DMZ:
  [example](../operations/configuration.md#runner-profiles).
