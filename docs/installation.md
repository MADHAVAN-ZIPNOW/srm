# Using and testing it

## Server and dashboard (needs Docker Desktop)

```powershell
cd d:\dtek\projects\remote-desktop-system
.\scripts\setup-env.ps1                  # once: writes backend\.env with random secrets
docker compose up -d --build --wait
```

Dashboard: http://localhost:8100 · API pages: http://localhost:8100/docs

`docker compose down` stops it and keeps data; `docker compose down -v` deletes the data too.

## Try the whole thing on one laptop

1. Open the dashboard and create **two accounts** (yours and a "friend").
2. Run `windows-client\dist\RemoteDesktopClient.exe`. Server address `http://localhost:8100`;
   sign in as the friend.
3. In the app, click **Show a pairing code**.
4. In the dashboard, signed in as yourself, enter the code and click **Request access**.
5. In the app, tick **See my screen** (and **Record it**, **Control mouse and keyboard** if wanted).
6. In the dashboard click **Open**, then **Connect**. Click **Allow** in the app.

You will see the screen inside itself, which is expected on one laptop. Moving your real mouse
pauses remote control for 2 seconds, so control is best tried with two laptops.

## Install on your friend's laptop

Give them `RemoteDesktopClient.exe` and `install.ps1` from `windows-client\dist`. They can just
run the `.exe`, or run `install.ps1` to add it to the Start menu. Python is not needed.

The file is not code-signed, so Windows SmartScreen will warn: **More info → Run anyway**.
Some antivirus programs distrust unsigned remote-access tools.

To remove it: **Uninstall from this laptop** in the app, then `uninstall.ps1`.

## The friend's controls

- Red bar at the top of the screen with **STOP** while anyone is connected.
- **Ctrl+Alt+Shift+Q** stops immediately from anywhere.
- Moving their own mouse pauses your control.
- Untick a permission or click **Remove** at any time.
- Closing the window keeps the app in the tray. Right-click the tray icon to quit.

## Build the `.exe` yourself

Needs Python 3.12 (`winget install Python.Python.3.12`).

```powershell
cd windows-client
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m PyInstaller build.spec --noconfirm
.\dist\RemoteDesktopClient.exe --self-test     # result in %LOCALAPPDATA%\RemoteDesktopClient\self-test.txt
```

## Tests

```powershell
docker compose --profile test run --rm --build tests        # server
docker compose --profile test rm -sf db-test

cd frontend; npm ci; npm test; npm run typecheck             # dashboard

cd ..\windows-client                                          # app + real browser (needs the server running)
.\.venv\Scripts\python.exe -m pytest
```

The app tests capture your screen in memory only, send input to a recorder (nothing is typed or
clicked), and briefly open small windows. Run `docker compose restart api` if they report
`429 Too Many Requests`: sign-up is limited to 10 an hour.

## Troubleshooting

| Problem | Fix |
|---|---|
| `error during connect` | Start Docker Desktop. |
| `env file backend/.env not found` | Run `.\scripts\setup-env.ps1`. |
| `running scripts is disabled` | `powershell -ExecutionPolicy Bypass -File .\scripts\setup-env.ps1` |
| Port 8100 already in use | Change `8100` in `docker-compose.yml` and `ALLOWED_ORIGINS` in `backend\.env`. |
| `password authentication failed` | `.env` was recreated after the database: `docker compose down -v`, start again. |
| Device stays offline | Check the app window's status line and `%LOCALAPPDATA%\RemoteDesktopClient\client.log`. |
| "Waiting for video", never connects | The networks block direct connections. Set up TURN (deployment.md). |
| Picture is blurry | Choose a higher resolution; on a slow network it is lowered automatically. |
| Black picture | The friend's screen is locked, showing a UAC prompt, or playing protected video. |
| Clicks do nothing in one program | It runs as administrator; Windows blocks input to it. |
