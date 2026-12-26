"""The WebRTC side of one session: video out, input commands in."""

import asyncio
import fractions
import json
import logging
import time

import av
import numpy as np
from aiortc import (
    RTCConfiguration,
    RTCIceServer,
    RTCPeerConnection,
    RTCRtpSender,
    RTCSessionDescription,
    VideoStreamTrack,
)
from aiortc.codecs import h264
from aiortc.sdp import candidate_from_sdp

log = logging.getLogger(__name__)

# aiortc's defaults (1 to 3 Mbps) blur desktop text. It reads these values at run time.
h264.DEFAULT_BITRATE = 3_000_000
h264.MAX_BITRATE = 8_000_000

CLOCK = 90_000
CLOSE_TIMEOUT = 5


def new_event_loop() -> asyncio.AbstractEventLoop:
    """WebRTC must run on this loop. Windows' default (proactor) loop can wait forever when
    closing a connection that had an unreachable network path, such as a virtual adapter."""
    return asyncio.SelectorEventLoop()


def height_for_bitrate(bitrate: int | None) -> int:
    """Lower the resolution when the network cannot carry the full picture sharply."""
    if bitrate is None:
        return 2160
    if bitrate < 900_000:
        return 480
    if bitrate < 1_800_000:
        return 720
    if bitrate < 3_500_000:
        return 1080
    return 2160


def scaled_size(width: int, height: int, max_height: int) -> tuple[int, int]:
    """Same aspect ratio, never enlarged, both sides even (the encoder requires it)."""
    if height > max_height:
        width, height = round(width * max_height / height), max_height
    return max(width - width % 2, 2), max(height - height % 2, 2)


class ScreenTrack(VideoStreamTrack):
    def __init__(self, capture, frames_per_second: int, fallback_size: tuple[int, int]):
        super().__init__()
        self.capture = capture
        self.max_height = 1080  # chosen by the viewer
        self.network_height = 2160  # chosen by bandwidth
        self._step = 1 / frames_per_second
        self._fallback_size = fallback_size
        self._started: float | None = None
        self._count = 0
        self.halted = False
        self._cache: tuple[tuple[int, int], np.ndarray] | None = None
        self.size = (0, 0)

    def set_capture(self, capture, fallback_size: tuple[int, int]) -> None:
        self.capture = capture
        self._fallback_size = fallback_size
        self._cache = None

    async def recv(self) -> av.VideoFrame:
        if self.readyState != "live":
            from aiortc.mediastreams import MediaStreamError

            raise MediaStreamError
        if self._started is None:
            self._started = time.monotonic()
        else:
            self._count += 1
            wait = self._started + self._count * self._step - time.monotonic()
            if wait > 0:
                await asyncio.sleep(wait)
            elif wait < -1:  # fell far behind (sleep, heavy load): do not burst to catch up
                self._started -= wait
        frame = self._render()
        frame.pts = int(self._count * self._step * CLOCK)
        frame.time_base = fractions.Fraction(1, CLOCK)
        return frame

    def _render(self) -> av.VideoFrame:
        image, sequence = self.capture.latest()
        if self.halted:  # Stop was pressed: blank, not a frozen last picture
            image, sequence = None, -1
        max_height = min(self.max_height, self.network_height)
        key = (sequence, max_height)
        if self._cache is None or self._cache[0] != key:
            if image is None:
                width, height = self._fallback_size
                image = np.zeros((height, width, 4), dtype=np.uint8)
            raw = av.VideoFrame.from_ndarray(np.ascontiguousarray(image), format="bgra")
            width, height = scaled_size(raw.width, raw.height, max_height)
            self._cache = (key, raw.reformat(width=width, height=height, format="yuv420p").to_ndarray())
        # A new object each time: the encoder may still hold the previous one and its timestamp.
        frame = av.VideoFrame.from_ndarray(self._cache[1], format="yuv420p")
        self.size = (frame.width, frame.height)
        return frame


def _h264_only() -> list:
    codecs = RTCRtpSender.getCapabilities("video").codecs
    return [c for c in codecs if c.mimeType.lower() in ("video/h264", "video/rtx")]


class PeerSession:
    def __init__(self, track: ScreenTrack, ice_servers: list[dict], on_message, on_state=None, on_open=None):
        servers = [
            RTCIceServer(urls=s["urls"], username=s.get("username"), credential=s.get("credential"))
            for s in ice_servers
        ]
        self.pc = RTCPeerConnection(RTCConfiguration(iceServers=servers))
        self.track = track
        self.sender = self.pc.addTrack(track)
        self.pc.getTransceivers()[0].setCodecPreferences(_h264_only())
        self.channel = self.pc.createDataChannel("input", ordered=True)
        self.channel.on("message", lambda data: on_message(data) if isinstance(data, str) else None)
        if on_open:
            self.channel.on("open", on_open)
        self._pending_candidates: list = []
        if on_state:
            self.pc.on("connectionstatechange", lambda: on_state(self.pc.connectionState))

    async def create_offer(self) -> str:
        await self.pc.setLocalDescription(await self.pc.createOffer())  # also gathers candidates
        return self.pc.localDescription.sdp

    async def accept_answer(self, sdp: str) -> None:
        await self.pc.setRemoteDescription(RTCSessionDescription(sdp=sdp, type="answer"))
        for candidate in self._pending_candidates:
            await self.pc.addIceCandidate(candidate)
        self._pending_candidates.clear()

    async def add_candidate(self, data: dict | None) -> None:
        if not data or not data.get("candidate"):
            candidate = None
        else:
            try:
                candidate = candidate_from_sdp(data["candidate"].split(":", 1)[1])
            except (IndexError, ValueError, AssertionError):
                return
            candidate.sdpMid = data.get("sdpMid")
            candidate.sdpMLineIndex = data.get("sdpMLineIndex")
        if self.pc.remoteDescription is None:
            self._pending_candidates.append(candidate)
        else:
            await self.pc.addIceCandidate(candidate)

    def send(self, message: dict) -> None:
        if self.channel.readyState == "open":
            self.channel.send(json.dumps(message))

    def adapt(self) -> None:
        # aiortc keeps the viewer's bandwidth estimate in a private attribute.
        bitrate = getattr(self.sender, "_RTCRtpSender__target_bitrate", None)
        self.track.network_height = height_for_bitrate(bitrate)

    async def close(self) -> None:
        self.track.stop()  # no more frames, whatever happens next
        try:
            await asyncio.wait_for(self.pc.close(), CLOSE_TIMEOUT)
        except TimeoutError:
            log.warning("The video connection did not close cleanly")
