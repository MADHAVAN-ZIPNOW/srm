"""Calls to the server's REST API."""

import httpx


class ApiError(Exception):
    pass


class Api:
    def __init__(self, server_url: str, device: tuple[str, str] | None = None):
        self.base = server_url + "/api/v1"
        self.device = device  # (device id, device secret)

    async def _call(self, method: str, path: str, *, token: str | None = None, body: dict | None = None):
        headers = {}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        elif self.device and path.startswith("/device") and not path.startswith("/devices"):
            headers["Authorization"] = f"Device {self.device[0]}:{self.device[1]}"
        try:
            async with httpx.AsyncClient(timeout=20) as client:
                response = await client.request(method, self.base + path, headers=headers, json=body)
        except httpx.HTTPError as error:
            raise ApiError(f"Cannot reach the server: {error.__class__.__name__}") from None
        if response.status_code >= 400:
            try:
                detail = response.json()["detail"]
            except (ValueError, KeyError):
                detail = response.text[:200]
            if isinstance(detail, list):  # validation errors
                detail = "; ".join(f"{d['loc'][-1]}: {d['msg']}" for d in detail)
            raise ApiError(str(detail))
        return response.json() if response.content else None

    async def register_device(self, email: str, password: str, name: str, system: str) -> tuple[str, str]:
        """Signs in just long enough to register this laptop, then signs out again.
        The password and the account token are never stored."""
        login = await self._call(
            "POST", "/auth/login", body={"email": email, "password": password, "client": "desktop"}
        )
        token = login["access_token"]
        try:
            device = await self._call(
                "POST", "/devices", token=token, body={"device_name": name, "operating_system": system}
            )
        finally:
            await self._call("POST", "/auth/logout", token=token)
        self.device = (device["id"], device["device_secret"])
        return self.device

    async def pairing_code(self) -> dict:
        return await self._call("POST", "/device/pairing-codes")

    async def viewers(self) -> list[dict]:
        return await self._call("GET", "/device/viewers")

    async def set_permission(self, viewer_id: str, permission: str, granted: bool) -> None:
        method = "PUT" if granted else "DELETE"
        await self._call(method, f"/device/viewers/{viewer_id}/permissions/{permission}")

    async def reject_viewer(self, viewer_id: str) -> None:
        await self._call("POST", f"/device/viewers/{viewer_id}/reject")

    async def revoke_viewer(self, viewer_id: str) -> None:
        await self._call("POST", f"/device/viewers/{viewer_id}/revoke")

    async def stop_sharing(self) -> None:
        await self._call("POST", "/device/stop-sharing")

    async def remove_device(self) -> None:
        await self._call("DELETE", "/device")
