# Architecture

```
 FRIEND'S LAPTOP                     SERVER                        YOUR LAPTOP
 Windows app                    FastAPI + PostgreSQL            Browser dashboard
        |<=== WebSocket: setup ========>|<==== WebSocket: setup ========>|
        |<================ WebRTC, encrypted, direct ===================>|
                  video ->                      <- mouse and keyboard
                      (through a TURN relay only if direct fails)
```

The server checks who is allowed and passes setup messages. Video and input never go through it.

## A connection

1. The app registers the laptop and receives a device secret.
2. It shows a pairing code (10 minutes, one use). You type it into the dashboard.
3. Friend ticks what you may do. You click Connect; friend clicks Allow (60 s).
4. The app sends a WebRTC offer, the browser answers, and video starts.
5. Mouse and keyboard travel on an encrypted data channel; the app checks every event.

## Recording

The browser records the video it receives, after the server says `recording-started` (which also
turns on the friend's indicator). Pieces are saved in the browser each second, so a closed tab
loses about a second. On stop, an MP4 (or WebM) downloads to your computer. The server keeps only
time, length, name and size.

## Code map

| File | Job |
|---|---|
| `backend/app/routes/` | REST API |
| `backend/app/services/` | Sessions, permissions, recordings |
| `backend/app/websocket/` | Signaling |
| `frontend/src/services/remoteSession.ts` | The browser side of a session |
| `frontend/src/hooks/useRemoteInput.ts` | Captures your mouse and keyboard |
| `frontend/src/services/recorder.ts` | Recording |
| `windows-client/app/agent.py` | The app's engine |
| `windows-client/app/consent_manager.py` | What is allowed right now |
| `windows-client/app/screen_capture.py` | Windows Graphics Capture |
| `windows-client/app/webrtc_client.py` | Video sending and bitrate |
| `windows-client/app/remote_mouse.py`, `remote_keyboard.py`, `windows_api.py` | Windows input |
| `windows-client/app/ui.py`, `tray.py`, `hotkey.py` | Window, tray, emergency stop |

## Signaling messages (`/ws/signaling`)

The first message authenticates (`role` is `viewer` or `device`).

| From | Messages |
|---|---|
| Either | `ping`, `ice-candidate`, `stop-session`, `stop-recording` |
| Device | `consent-response`, `offer` |
| Viewer | `answer`, `request-offer`, `quality-request`, `control`, `start-recording` |
| Server | `auth-ok`, `viewer-request`, `consent-request`, `session-started`, `session-resumed`, `session-ended`, `permissions-changed`, `recording-started`, `recording-stopped`, `peer-disconnected`, `pong`, `error` |

## Implementation notes

- `aiortc` defaults blur text, so its H.264 rate is raised (3 Mbps start, 8 Mbps maximum) and the
  resolution is lowered when the browser reports less bandwidth.
- The app runs WebRTC on `asyncio.SelectorEventLoop`. Windows' default loop could hang forever
  when closing a connection that had an unreachable network path.
- Switching monitors swaps the picture source without reconnecting, so recording continues.

## Limits

- Lock screen, UAC prompts and Ctrl+Alt+Del cannot be seen or controlled; programs running as
  administrator ignore input; protected video is black; a sleeping laptop stops the stream.
- Alt+Tab and the Windows key need fullscreen in Chrome or Edge, or the on-screen buttons.
- No system sound, clipboard sync or file transfer.
- Video is encoded on the processor at up to 20 FPS (change `frames_per_second` in settings,
  30 maximum). Sharp 1080p or higher needs a capable laptop and good upload speed.
- The server is a single process; restarting it ends all sessions.
- Tested with one monitor. Multi-monitor coordinate math has unit tests only.

See [security.md](security.md) for security limits.
