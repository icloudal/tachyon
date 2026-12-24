# For administrators

This page covers the daily work in the browser. Installation, updates and high availability are in the
[operations guide](../operations/installation-k3s-debian13.md).

## People and teams

- **Administration › Users › New user** creates an account. Hand over the password yourself, never by e-mail or chat.
  The person changes it under **Your name › Security**.
- Access to a project is given in the project, under **Members**.
- With many people, use **Teams**: a team gives all its members a role in one or more projects. Members can come from a
  group in Entra ID, Keycloak or Active Directory.
- Users cannot be deleted, so that the audit log stays complete. Lock them instead.
- Someone lost phone and recovery codes: open the user and click **Reset MFA**. Make sure it is really that person.

## Projects

Owners rename a project with the pencil on its **Overview** page. There you also choose a symbol or upload a picture
for the project. The short name can change too: old addresses and API calls go on working, and nobody else can use the
old name.
**Delete project** is on the same page and asks for the name of the project. It removes everything in the project, so make a backup first.

### Copy to another project

The arrow button above the lists of credentials, repositories, inventories, environments and job templates copies entries
to another project. What an entry needs comes along: a job template brings its repository, inventory and credentials. A
preview shows everything first, and nothing is overwritten.

- A copy is independent. If you change a password in the original, change it in the copy too.
- Everyone who may start jobs in the target project can use a copied credential there. Therefore only an **Owner** of both
  projects copies credentials. For everything else **Maintainer** in both is enough.
- Schedules, jobs and the provisioning callback are not copied.

## Settings

**Administration › Settings** holds SMTP for e-mail, single sign-on, LDAP and how long jobs are kept. Changes need a recent
sign-in.

## Backups

**Administration › Backups** shows all backups and holds their schedule. One is created every night and copied to your **backup targets**: AWS S3,
Cloudflare R2 and other S3 storage, Azure, SFTP or a Windows share. A number in the navigation tells you when something failed.

They are encrypted: without `TACHYON_ENCRYPTION_KEYS` nobody can read them, **you neither**. Keep this key in a safe place
outside the server, and try a restore before you need it. All details: [Backups, retention and logs](../operations/backups.md).

## Security

- **Components** checks every day whether an installed package has a known vulnerability. A number in the navigation tells
  you.
- **Audit log** shows who did what and when. It cannot be changed or deleted, not even by administrators.
- **Credential types** define your own kinds of credentials. **Windows (WinRM)** is already there.
- **Secret stores** read passwords from HashiCorp Vault, OpenBao or Azure Key Vault instead of storing them in Tachyon.
- **Runner profiles** decide on which Kubernetes nodes the jobs of a project run.
