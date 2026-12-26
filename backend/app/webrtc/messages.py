"""Every message a client may send over the signaling WebSocket."""

import uuid
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter


class Message(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Ping(Message):
    type: Literal["ping"]


class SessionMessage(Message):
    session_id: uuid.UUID


class ConsentResponse(SessionMessage):
    type: Literal["consent-response"]
    allow: bool


class StopSession(SessionMessage):
    type: Literal["stop-session"]


class Offer(SessionMessage):
    type: Literal["offer"]
    sdp: str = Field(max_length=60_000)


class Answer(SessionMessage):
    type: Literal["answer"]
    sdp: str = Field(max_length=60_000)


class IceCandidate(SessionMessage):
    type: Literal["ice-candidate"]
    candidate: dict | None  # None marks the end of candidates


class RequestOffer(SessionMessage):
    """Viewer asks the device to renegotiate (ICE restart after a network change)."""

    type: Literal["request-offer"]


class QualityRequest(SessionMessage):
    """Viewer's resolution selector. The device decides what it can actually deliver."""

    type: Literal["quality-request"]
    max_height: Literal[480, 720, 1080, 1440, 2160]


class Control(SessionMessage):
    """Viewer switches mouse and keyboard control on or off."""

    type: Literal["control"]
    enabled: bool


class StartRecording(SessionMessage):
    type: Literal["start-recording"]


class StopRecording(SessionMessage):
    type: Literal["stop-recording"]


ClientMessage = Annotated[
    Ping
    | ConsentResponse
    | StopSession
    | Offer
    | Answer
    | IceCandidate
    | RequestOffer
    | QualityRequest
    | Control
    | StartRecording
    | StopRecording,
    Field(discriminator="type"),
]
client_message = TypeAdapter(ClientMessage)

# Which side may send which relayed message.
RELAY_SENDERS = {
    "offer": "device",
    "answer": "viewer",
    "ice-candidate": None,  # both
    "request-offer": "viewer",
    "quality-request": "viewer",
}
