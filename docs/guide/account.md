# Your account

## Second factor

Tachyon asks for a second factor at every sign-in. You set it up at the first sign-in, and later under
**Account › Security**:

- **Authenticator app**, for example Microsoft Authenticator, Google Authenticator, Aegis or 2FAS: scan the QR code and
  enter the six digits.
- **Security key**, for example a YubiKey: give it a name, click **Register security key** and touch it when it blinks.
  This needs a name in the address bar; browsers do not allow it with an IP address.

Register two factors if you can. Then a lost phone is no problem.

**Recovery codes** are for emergencies. Each one works once. Print them or keep them in a password manager, not on the
phone with the app. Lost everything? An administrator can reset the second factor.

## Password

**Account › Security › Change password**. Do this after your first sign-in if someone else gave you the password. All other
sign-ins of your account end. With single sign-on or LDAP you change the password there, not in Tachyon.

**Recent sign-ins** shows when and from where your account was used. If you do not recognize one, change your password and
tell your administrator.

## API tokens

**Account › API tokens** creates tokens for scripts and pipelines. A token has your rights, or only **Read only**. It is
shown once. All calls are described in [api.md](../api.md).

## Make it comfortable

- **Language**: in the bar at the bottom, eight languages.
- **Light or dark**: the moon or sun at the top right.
- **Pin pages**: move the mouse over an entry in the navigation and click the pin. Up to eight stay at the top.
- **Groups of the navigation** stay open or closed the way you leave them, on every page and device.
- **Small navigation**: `Ctrl+B`.
