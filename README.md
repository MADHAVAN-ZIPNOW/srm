# Private Remote Desktop

View, control and record a friend's Windows laptop from your own, with their permission.

| Phase | What | State |
|---|---|---|
| 1 | Server, database, login, pairing, permissions | Built, tested |
| 2 | Windows app: screen capture, Allow prompt, tray, indicator | Built, tested on one laptop |
| 3 | Live video in the browser dashboard | Built, tested on one laptop |
| 4 | Remote mouse and keyboard | Built, tested on one laptop |
| 5 | Recording from the dashboard | Built, tested on one laptop |
| 6 | Security hardening and review | Done; open limits in docs/security.md |
| 7 | `.exe` and deployment files | Built. **Not deployed. Not yet tested across two laptops.** |

"One laptop" means the server, the Windows app and the browser all ran on the same computer.

## Start here

```powershell
cd d:\dtek\projects\remote-desktop-system
.\scripts\setup-env.ps1
docker compose up -d --build --wait
```

Open http://localhost:8100.

- [docs/installation.md](docs/installation.md): use it, test it, fix problems
- [docs/deployment.md](docs/deployment.md): put it online and run the two-laptop test
- [docs/architecture.md](docs/architecture.md): how it works, and what it cannot do
- [docs/security.md](docs/security.md): the safety rules

## Folders

| Folder | Contents |
|---|---|
| `backend/` | FastAPI server and tests |
| `frontend/` | React dashboard |
| `windows-client/` | The app your friend runs; the built `.exe` is in `dist/` |
| `infrastructure/turn/` | Relay server for difficult networks |
