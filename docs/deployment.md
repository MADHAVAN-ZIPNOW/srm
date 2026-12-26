# Deployment and the two-laptop test

Nothing has been deployed. These steps use your own accounts.

`render.yaml` uses Render's **free** plans:

- The server sleeps after 15 minutes without traffic and takes about a minute to wake.
- The database expires 30 days after it is created. Render deletes it, with your accounts and
  pairings, 14 days after that unless you upgrade it.

To upgrade, change the plans to `starter` (server) and `basic-256mb` (database). Both cost money.
A relay server (step 2) may also cost money.

## 1. Server on Render

1. Put this folder in a **private** GitHub repository. `backend\.env` is ignored by Git; check it
   is not in the commit.
2. In Render: **New → Blueprint**, choose the repository. It reads `render.yaml`.
3. Open the `https://...onrender.com` address and create your two accounts.
4. Set `ALLOW_REGISTRATION` to `false` and redeploy, so nobody else can sign up.

Render provides HTTPS. The app refuses plain `http://` for anything but this computer.

## 2. Relay (TURN) server

Many home and mobile networks block direct connections. Render cannot run a relay (no UDP).
Either use a hosted TURN service that supports coturn-style shared secrets, or a small Linux
server with a public IP:

```bash
# copy infrastructure/turn/ to the server, then
export TURN_SHARED_SECRET=$(openssl rand -hex 32)
export PUBLIC_IP=203.0.113.10          # the server's address
docker compose up -d
```

Open ports 3478 (TCP and UDP) and 49160-49200 (UDP). In Render set
`TURN_URLS=turn:203.0.113.10:3478,turn:203.0.113.10:3478?transport=tcp` and the same
`TURN_SHARED_SECRET`.

The configuration starts cleanly in a container, but **relaying has not been tested**.
For networks that allow only HTTPS, add a certificate and `tls-listening-port`.

## 3. The two-laptop acceptance test

Use different internet connections (for example, one laptop on a phone hotspot).

| # | Step | Expected |
|---|---|---|
| 1 | Friend installs the app, registers with the Render address | Status "Connected. Waiting." |
| 2 | Pair, tick all three permissions | Your dashboard shows View, Record, Control |
| 3 | Connect; friend clicks Allow | Their whole screen appears; red bar on theirs |
| 4 | Friend opens Claude Desktop, VS Code, switches apps | You see each |
| 5 | Friend closes Chrome and Edge | Picture continues |
| 6 | Turn control on; move, click, type, drag, scroll | Happens on their laptop |
| 7 | Fullscreen, then Alt+Tab | Switches apps on their laptop |
| 8 | Start recording, wait, stop | MP4 downloads and plays |
| 9 | Friend moves their mouse while you control | Your input pauses |
| 10 | Friend presses Ctrl+Alt+Shift+Q | Your picture ends at once |
| 11 | Friend unticks "See my screen" | You can no longer connect |
| 12 | Turn their Wi-Fi off for 10 s, then on | Picture returns |

Note the line above the picture: `direct` or `relay`, resolution, fps and delay.
