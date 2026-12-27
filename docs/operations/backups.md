# Backups, retention and logs

<p><img src="../assets/backups.png" alt="Backup targets with their state and number of backups, below them the backups on the server" width="100%"></p>

## At a glance

| What | Where | How long | Set under |
|---|---|---|---|
| Backups on the server | Volume `tachyon-backups` | the latest 10 (1 to 10) | **Administration › Backups › Schedule and retention** |
| Copies at a [backup target](#backup-targets) | S3, Azure, SFTP or SMB | the latest 30 and the last one of each of 12 months | at each target |
| Output of jobs | Database | forever | **Administration › Settings › Jobs** |
| Jobs | Database | forever | **Administration › Settings › Jobs** |
| Audit log | Database | forever, cannot be deleted | – |
| Log of the pods | Server | about 50 MB per container | [Kubernetes](#log-files) |

## What is in a backup

One backup is the **complete database** (`pg_dump`), compressed and encrypted with AES-256-GCM. The file ends in `.tbk`, short
for Tachyon backup. Only Tachyon can open it, with the right key.

| In the backup | Not in the backup |
|---|---|
| Users, teams, roles, second factors, API tokens (hashes) | **`TACHYON_ENCRYPTION_KEYS`** |
| Projects, job templates, inventories, schedules, workflows | `DJANGO_SECRET_KEY` and the database password |
| Credentials, still encrypted | Your Helm settings (`helm get values tachyon -n tachyon`) |
| Jobs with their output, host facts, audit log | The Git repositories: they stay on your Git server |
| Dashboards, Kanban board, settings made in the browser | Running jobs, the queue and caches (Redis) |

> [!IMPORTANT]
> Without `TACHYON_ENCRYPTION_KEYS` nobody can open a backup, not even you. Keep the key in the password vault of the team, in a
> different place than the backups.

## The daily run

1. Tachyon checks every 15 minutes whether a backup is due. The default time is 02:17.
2. It creates the file `tachyon-YYYYMMDD-HHMMSS.tbk` in the backup folder and deletes the oldest ones there.
3. It copies the file to every active target, compares the size and then deletes the oldest copies there.
4. If a target cannot be reached, Tachyon tries again every 15 minutes until the latest backup has arrived.

**Create backup** makes one by hand and copies it as well. Before every restore Tachyon creates a safety backup, which stays on
the server only.

## Backup targets

A backup on the same server does not survive the loss of this server. Add at least one target under
**Administration › Backups › New target**. Saving tests the connection: Tachyon writes, reads and deletes a small file.

The daily backup is copied to every active target. **Create backup** asks where to copy it when there are several targets.

| Type | What you need |
|---|---|
| **AWS S3** | Region, bucket, Access Key ID and Secret Access Key |
| **Cloudflare R2** | Endpoint `https://ACCOUNT-ID.r2.cloudflarestorage.com`, bucket, and an API token with *Object Read & Write* for this bucket |
| **S3-compatible** | Address of MinIO, Wasabi, Backblaze B2 or another storage, bucket and keys. For an internal CA, add its certificate |
| **Azure Blob Storage** | SAS URL of the container, signed with the account key, with the permissions Read, Create, Write, Delete and List. Note its expiry date |
| **SFTP** | Server, user, and a password or private SSH key without passphrase. For Linux servers, NAS devices and most backup servers |
| **SMB** | Server, share (`backups`, not `\\server\backups`), user (`DOMAIN\user`) and password. For Windows shares and NAS devices |

The form shows only the fields of the chosen type, and next to them the steps at the provider. Name, folder, port,
retention and host key have defaults and are under **More options**.

- Use an account of its own that can only reach this one bucket or folder.
- Use a folder of its own for every Tachyon installation. Tachyon only ever deletes files named like its backups, but two
  installations in the same folder would delete each other's.
- **SFTP:** leave the host key empty to read it from the server when saving. Compare the fingerprint shown with the output of
  `ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub` on the server. If the key changes later, Tachyon refuses the connection.
- The files are encrypted before they leave the server. The operator of the storage cannot read them.
- Proxmox Backup Server does not accept single files. Use SFTP to its host or another target, and back up the server itself as
  a virtual machine there.

Tachyon shows its own symbols for the types. How to show the logos of the providers in your installation is described in
[`static/brand/targets`](../../static/brand/targets/README.md).

## Retention at a target

These are upper limits: every new backup adds one file, and only above the limit are the oldest deleted.

| Setting | Default | Effect |
|---|---|---|
| **Newest backups to keep** | 30 | The latest backups, automatic and manual ones |
| **Monthly backups to keep** | 12 | Also the last backup of each month, for this many months |

With one backup a day this gives a month of single days and a year of months, about 41 files. `0` for the number of backups
never deletes anything.

**Against ransomware and a stolen account:** let the storage keep files unchangeable for some time (S3 Object Lock, Azure
immutability policy) or use an account without permission to delete. The copy still counts as successful, the target shows a
note, and old files are removed by a rule of the storage.

## Get told about problems

- **In the browser:** a number next to **Administration › Backups**, and the reason at the target.
- **By message:** in any project under **Notifications**, tick the event **Backup failed**. Only administrators see it.
  Tachyon reports the first failure and then at most once a day.
- **By monitoring:** the [metrics](configuration.md#monitoring-with-prometheus) `tachyon_backup_last_success_seconds`,
  `tachyon_backup_ok` and `tachyon_backup_copy_ok`. This also notices when Tachyon itself does not run any more:

```
time() - tachyon_backup_last_success_seconds > 100000
```

## Restore

**Same server:** **Administration › Backups**, the arrow next to the backup, then your password and the word shown. Everybody
signs in again afterwards.

**New server:**

1. [Install Tachyon](installation-k3s-debian13.md) with the **old** `TACHYON_ENCRYPTION_KEYS`, in the same or a newer version.
2. Create an administrator and add the target again.
3. Click the number of backups at the target and fetch the backup. The page for restoring opens by itself.
4. Sign in with your old account and second factor. Everything is there again, also the targets.

Without a target, copy the file into the pod and use the command line:

```bash
WEB=$(sudo k3s kubectl -n tachyon get pod -l app.kubernetes.io/name=tachyon-web -o jsonpath='{.items[0].metadata.name}')
sudo k3s kubectl -n tachyon cp tachyon-20261224-021700.tbk "$WEB":/var/lib/tachyon/backups/
sudo k3s kubectl -n tachyon exec -it "$WEB" -- python manage.py tachyon_restore tachyon-20261224-021700.tbk
sudo k3s kubectl -n tachyon rollout restart deploy/tachyon-web deploy/tachyon-worker deploy/tachyon-tasks deploy/tachyon-beat
```

A restore replaces everything in the database. A backup of an older version is brought up to date automatically. Practice it
on a test server twice a year: a backup that was never restored is only a hope.

## Old jobs

The output of jobs makes up most of the database, and so of every backup. Under **Administration › Settings › Jobs** you can
delete automatically, every night at 03:37:

| Setting | Default | Effect |
|---|---|---|
| **Delete job output after (days)** | 0 = never | The job stays with its status and result per host, only the text goes |
| **Delete jobs after (days)** | 0 = never | The whole job goes. The last one of every job template and mode stays, and jobs of running workflows |

A good start is 90 days for the output and 365 for jobs, if no rule in your company says otherwise. Tachyon also keeps only the
last 50 calls of each webhook. Entries of the audit log are never deleted; export them under **Administration › Audit log**.

## Log files

| Setup | Where | Rotation |
|---|---|---|
| k3s | `sudo k3s kubectl -n tachyon logs deploy/tachyon-web` (also `-worker`, `-tasks`, `-beat`) | By Kubernetes, by default 5 files of 10 MiB per container ([documentation](https://kubernetes.io/docs/concepts/cluster-administration/logging/#log-rotation)) |
| Test setup in WSL or Linux | `~/.local/state/tachyon/logs/tachyon.log` | By Tachyon: 10 MB per file, 10 older files |

Logs are not part of a backup. To keep them longer, collect them with the tool you use for your other servers. Who did what is
in the audit log, not here.
