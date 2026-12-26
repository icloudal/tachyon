# Your account

## Second factor

Tachyon asks for a second factor at every sign-in. You set it up at the first sign-in, and later under
**Your name** at the top right **› Security**:

- **Authenticator app**, for example Microsoft Authenticator, Google Authenticator, Aegis or 2FAS: scan the QR code and
  enter the six digits.
- **Security key**, for example a YubiKey: give it a name, click **Register security key** and touch it when it blinks.
  This needs a name in the address bar; browsers do not allow it with an IP address.

Register two factors if you can. Then a lost phone is no problem.

**Recovery codes** are for emergencies. Each one works once. Print them or keep them in a password manager, not on the
phone with the app. Lost everything? An administrator can reset the second factor.

## Sensitive changes

Creating API tokens, changing the second factor, managing users, downloading or deleting backups and changing backup targets
or settings only work up to 15 minutes after you signed in. After that, **Sign in again** at the top of the page brings you
back to the same page. So nobody can use an unlocked computer to get permanent access. Everything else is not affected.

## Password

**Your name › Security › Change password**. Do this after your first sign-in if someone else gave you the password. All other
sign-ins of your account end. With single sign-on or LDAP you change the password there, not in Tachyon.

**Recent sign-ins** shows when and from where your account was used. If you do not recognize one, change your password and
tell your administrator.

## API tokens

**Your name › API tokens** creates tokens for scripts and pipelines. A token has your rights, or only **Read only**. It is
shown once. All calls are described under [REST API](../api.md).

## Make it comfortable

- **Language**: in the bar at the bottom, eight languages.
- **Light or dark**: the moon or sun at the top right.
- **Pin pages**: the pin at the right of the tabs puts the open page at the top of the menu, up to eight pages.
- **Search** (`/`) also opens pages: type `drift` or `backups`.
- **Small navigation**: `Ctrl+B`.
