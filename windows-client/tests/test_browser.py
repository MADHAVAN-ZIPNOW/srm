"""The whole system as a person uses it: the real dashboard in Microsoft Edge, the real agent
with real screen capture, and the running server.

The friend's clicks are simulated, and input goes to a recorder, so nothing is typed or
clicked on this computer. The one screenshot taken blanks out the video.
"""

import asyncio
import os
import secrets
import threading
from pathlib import Path

import httpx
import pytest
from playwright.async_api import async_playwright, expect

from app.agent import Agent
from app.authentication import Api
from app.config import Settings
from app.screen_capture import ScreenCapture
from app.webrtc_client import new_event_loop
from app.windows_api import enable_dpi_awareness, list_monitors, virtual_desktop
from test_end_to_end import SERVER, AutoUi, Everything, until
from test_safety_and_input import FakeInjector

pytestmark = pytest.mark.e2e


class AgentThread:
    """The agent on its own thread and loop, as in the real app. (Playwright needs the other loop.)"""

    def __init__(self, agent: Agent):
        self.agent = agent
        self.loop = new_event_loop()
        threading.Thread(target=self.loop.run_forever, daemon=True).start()
        self.running = asyncio.run_coroutine_threadsafe(agent.run(), self.loop)

    async def call(self, coroutine):
        return await asyncio.wrap_future(asyncio.run_coroutine_threadsafe(coroutine, self.loop))

    async def close(self):
        await asyncio.wait_for(self.call(self.agent.shutdown()), 20)
        await asyncio.wait_for(asyncio.wrap_future(self.running), 20)
        self.loop.call_soon_threadsafe(self.loop.stop)


async def scenario(tmp_path: Path):
    enable_dpi_awareness()
    name = "ui" + secrets.token_hex(4)
    account = {"username": name, "email": f"{name}@example.com", "password": secrets.token_urlsafe(16)}

    async with httpx.AsyncClient(base_url=SERVER + "/api/v1") as http:
        (await http.post("/auth/register", json=account)).raise_for_status()
    api = Api(SERVER)
    await api.register_device(account["email"], account["password"], "Browser test laptop", "Windows")

    injector = FakeInjector()
    agent = Agent(
        api, Settings(server_url=SERVER), AutoUi(), capture_factory=ScreenCapture,
        injector=injector, monitors=list_monitors, desktop=virtual_desktop, grants=Everything(),
    )  # fmt: skip
    host = AgentThread(agent)
    await until(lambda: agent.gate.server_connected)

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(channel="msedge", headless=True)
        page = await browser.new_page(viewport={"width": 1280, "height": 900}, accept_downloads=True)
        problems: list[str] = []
        page.on("pageerror", lambda error: problems.append(str(error)))
        page.on("console", lambda m: m.type == "error" and "401" not in m.text and problems.append(m.text))
        try:
            await page.goto(SERVER)
            await page.get_by_label("Email").fill(account["email"])
            await page.get_by_label("Password").fill(account["password"])
            await page.get_by_role("button", name="Sign in").click()
            await expect(page.get_by_role("heading", name="Dashboard")).to_be_visible()

            # Pair from the dashboard; grant on the laptop.
            await page.get_by_label("Pairing code from your friend").fill((await api.pairing_code())["code"])
            await page.get_by_role("button", name="Request access").click()
            await expect(page.get_by_role("status")).to_contain_text("Request sent")
            viewer_id = (await api.viewers())[0]["id"]
            for permission in ("viewing", "recording", "remote_control"):
                await api.set_permission(viewer_id, permission, True)

            # A reload must keep us signed in (refresh cookie).
            await page.reload()
            await page.get_by_role("link", name="Open").click()
            await page.get_by_role("button", name="Connect").click()
            await expect(page.get_by_text("Connected", exact=True)).to_be_visible(timeout=30_000)
            video = page.locator("video")
            monitor = list_monitors()[0].rect
            await playing(video)
            picture = await video.evaluate("v => [v.videoWidth, v.videoHeight]")
            assert abs(picture[0] / picture[1] - monitor.width / monitor.height) < 0.02

            # Mouse and keyboard reach the laptop, only after control is on.
            surface = page.get_by_label("Remote desktop")
            await surface.click()
            await page.wait_for_timeout(300)
            assert injector.events == []
            await page.get_by_role("button", name="Control mouse and keyboard").click()
            await expect(page.get_by_role("button", name="Control is on")).to_be_visible()
            await until(lambda: agent.gate.may_inject())  # the laptop has heard it too
            box = await surface.bounding_box()
            await page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
            await until(lambda: any(e[0] == "mouse" and e[1] == 0x0004 for e in injector.events))
            moved = next(e for e in injector.events if e[0] == "mouse" and e[1] & 0x8000)
            assert abs(moved[2] - 32768) < 700 and abs(moved[3] - 32768) < 700  # centre stays centre
            injector.events.clear()
            await page.keyboard.press("h")
            await page.keyboard.press("Control+c")
            await until(lambda: any(e[0] == "key" and e[1] == 0x43 for e in injector.events))
            assert ("key", 0, ord("h"), 0x0004) in injector.events

            # Record for a few seconds; the file downloads and the server gets its details.
            await page.get_by_role("button", name="Start recording").click()
            await until(lambda: agent.gate.recording)
            await page.wait_for_timeout(4000)
            async with page.expect_download(timeout=30_000) as downloading:
                await page.get_by_role("button", name="Stop recording").click()
            download = await downloading.value
            saved = tmp_path / download.suggested_filename
            await download.save_as(saved)
            await until(lambda: not agent.gate.recording)
            check_video(saved)

            if shot := os.environ.get("RD_SCREENSHOT"):
                await video.evaluate("v => v.style.visibility = 'hidden'")
                await page.screenshot(path=shot)
                await video.evaluate("v => v.style.visibility = 'visible'")

            # The friend presses Stop.
            await asyncio.wait_for(host.call(agent.stop_sharing()), 20)
            await expect(page.get_by_text("Your friend stopped sharing.")).to_be_visible()

            await page.get_by_role("link", name="Recordings").click()
            await expect(page.get_by_text(download.suggested_filename)).to_be_visible()
            await page.get_by_role("button", name="Play").click()
            await expect(video).to_be_visible()
            await playing(video)

            for link, heading in (("Devices", "Devices"), ("Live Sessions", "Live Sessions"),
                                  ("Settings", "Settings"), ("Security", "Security")):  # fmt: skip
                await page.get_by_role("link", name=link).click()
                await expect(page.get_by_role("heading", name=heading, exact=True)).to_be_visible()
            await page.set_viewport_size({"width": 375, "height": 800})
            assert await page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            await page.get_by_role("button", name="Sign out").click()
            await expect(page.get_by_role("heading", name="Sign in")).to_be_visible()
            assert problems == [], problems
        finally:
            await browser.close()
            await host.close()
            await api.remove_device()


async def playing(video) -> None:
    """Waits for a picture. (The site's security policy forbids wait_for_function's eval.)"""
    async with asyncio.timeout(30):
        while not await video.evaluate("v => v.videoWidth > 0"):
            await asyncio.sleep(0.2)


def check_video(path: Path) -> None:
    """The downloaded recording really is a playable video of a few seconds."""
    import av

    assert path.stat().st_size > 10_000
    with av.open(str(path)) as container:
        frames = list(container.decode(video=0))
    assert len(frames) > 20, len(frames)
    assert frames[-1].time - frames[0].time > 2


def test_dashboard(tmp_path):
    asyncio.run(scenario(tmp_path))
