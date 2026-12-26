# Security

## Read this first

**Granting "Control mouse and keyboard" is the same as handing someone the laptop.** A controller
can open files, install programs and change settings as that user. The protections below stop
accidents and simple tricks, not a determined person who has been given control. Friends should
grant it only to someone they fully trust.

## Who can do what

| Action | You (signed in) | Friend's app |
|---|---|---|
| Grant viewing, recording, control | **No** | Yes |
| Revoke | All at once (device owner) | Each one |
| Allow or reject a connection | **No** | Yes |
| Stop a session | Yes | Yes |
| Start a recording | With permission | |

## Server

- Argon2id passwords; 15-minute access tokens that die on logout; rotating refresh tokens where
  reuse ends the login.
- Browser refresh token in an HttpOnly, SameSite=Strict cookie with an origin check.
- Device secrets, refresh tokens and pairing codes stored only as hashes.
- Nothing relayed before Allow; a session belongs to the login that requested it.
- Permissions re-read from the database for each recording and control request.
- Rate limits, including a per-account login limit that does not depend on the caller's address.
- Security headers (CSP, frame blocking, nosniff, HSTS on HTTPS), audit log, closable
  registration.

## Windows app

- Captures only after **Allow**, which expires if not used within 60 seconds.
- Keeps its own record of the ticks. The server cannot add permissions to it.
- Input is checked one event at a time; held keys are released when control ends.
- The friend's own mouse takes priority. (Only the mouse is watched; no keys are read or stored.)
- STOP, tray and Ctrl+Alt+Shift+Q stop the picture at once, even if the network is stuck.
- While someone is controlling, the app refuses to grant permissions or change sharing settings.
- Device secret in Windows Credential Manager; the account password is never saved.
- No hidden mode: always a tray icon, and a red bar while anyone is connected.

## Known limits

- A compromised **server** could show a false name in the Allow prompt, or place itself between
  the two laptops after Allow. The laptops do not verify each other independently of the server.
- A controller can read the device secret and use it from elsewhere.
- Recording permission governs the dashboard button. A viewer can always record their own screen.
- Login limits by IP address may be avoidable behind a proxy; the per-account limit still
  applies, which also means someone who knows your email can lock you out for 15 minutes.
- Rate limits are kept in memory and reset on restart.
- No email verification, password reset or two-factor login. Use a long, unique password.
- The `.exe` is not code-signed.
- `pillow` 13.0.0 has an advisory (CVE-2026-137940) with no fixed release listed. It only draws
  the tray icon here and never opens outside images. Recheck with `pip-audit`.

## Reviews done

A separate review of the code found six problems (stalling or blocking Stop, self-granting
permissions, trusting the server's permissions, unexpired consent, forgeable login limits).
All were fixed. This is not a professional penetration test.
