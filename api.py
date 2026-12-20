"""Local Cider API. Normalize legacy responses to the v2 playback snapshot."""

import logging

import aiohttp

_LOGGER = logging.getLogger(__name__)


class CiderError(Exception):
    """A Cider request failed."""


class CiderClient:
    def __init__(
        self,
        session: aiohttp.ClientSession,
        hosts: list[str],
        port: str,
        token: str,
        use_ssl: bool,
    ):
        protocol = "https" if use_ssl else "http"
        self._urls = [f"{protocol}://{host}:{port}/api" for host in hosts]
        self._session = session
        self._headers = {"apptoken": token}
        self._legacy: set[str] = set()

    async def _request(self, url: str, method: str = "GET", body=None) -> dict:
        # Library lookups and starting collections can require Apple Music requests.
        slow_request = "/v2/library/" in url or url.endswith("/play-collection")
        async with self._session.request(
            method,
            url,
            json=body,
            headers=self._headers,
            timeout=aiohttp.ClientTimeout(total=30 if slow_request else 5),
            allow_redirects=False,
        ) as response:
            if response.status == 403 and "/v2/library/" in url:
                raise CiderError("Check the Cider token's library permission")
            response.raise_for_status()
            if not 200 <= response.status < 300:
                raise CiderError(f"Unexpected HTTP {response.status}")
            if method != "GET":
                return {}
            result = await response.json()
            if not isinstance(result, dict):
                raise CiderError("Expected a JSON object")
            return result

    async def _snapshot(self, url: str) -> dict:
        if url not in self._legacy:
            try:
                response = await self._request(f"{url}/v2/playback")
            except aiohttp.ClientResponseError as err:
                if err.status not in (404, 405):
                    raise
            else:
                data = response.get("data")
                if not isinstance(data, dict) or data.get("state") not in (
                    "playing",
                    "paused",
                    "stopped",
                ):
                    raise CiderError("Invalid Cider playback snapshot")
                return data

        base = f"{url}/v1/playback"
        state = await self._request(f"{base}/is-playing")
        if not isinstance(state.get("is_playing"), bool):
            raise CiderError("Invalid Cider v1 playback state")
        volume = await self._request(f"{base}/volume")
        track = await self._request(f"{base}/now-playing")
        info = track.get("info") or {}
        self._legacy.add(url)
        return {
            "state": "playing" if state["is_playing"] else "paused",
            "volume": volume.get("volume"),
            "nowPlaying": info,
            "time": {"currentTime": info.get("currentPlaybackTime")},
        }

    async def snapshot(self) -> dict:
        """Prefer the last reachable host. Never downgrade on auth errors."""
        for url in self._urls:
            try:
                data = await self._snapshot(url)
            except (TimeoutError, aiohttp.ClientConnectionError) as err:
                _LOGGER.debug("Cider unavailable at %s: %s", url, err)
                self._legacy.discard(url)
                continue
            except (aiohttp.ClientError, ValueError) as err:
                raise CiderError(str(err)) from err
            if url != self._urls[0]:
                self._urls.remove(url)
                self._urls.insert(0, url)
            return data
        raise CiderError("No Cider host reachable")

    @property
    def supports_v2(self) -> bool:
        return self._urls[0] not in self._legacy

    async def library(self, path: str, offset: int, limit: int) -> dict:
        """Fetch one library page on demand, separate from playback polling."""
        if not self.supports_v2:
            raise CiderError("Library browsing requires Cider API v2")
        url = f"{self._urls[0]}/v2/library/{path}?offset={offset}&limit={limit}"
        try:
            return await self._request(url)
        except (TimeoutError, aiohttp.ClientError, ValueError) as err:
            raise CiderError(str(err)) from err

    async def command(self, action: str, **body) -> None:
        """Only retry connection failures, not commands that may have executed."""
        for attempt in range(2):
            url = self._urls[0]
            if not self.supports_v2:
                if action not in {
                    "play",
                    "pause",
                    "stop",
                    "next",
                    "previous",
                    "seek",
                    "volume",
                }:
                    raise CiderError(f"{action} requires Cider API v2")
                method, path = "POST", f"v1/playback/{action}"
            elif action == "volume":
                method, path = "PATCH", "v2/audio/volume"
            elif action == "favorite":
                method, path = "PUT", "v2/library/now-playing/rating"
            else:
                method = "PUT" if action in ("repeat", "shuffle") else "POST"
                path = f"v2/playback/{action}"
            try:
                await self._request(f"{url}/{path}", method, body)
                return
            except aiohttp.ClientConnectorError as err:
                if attempt or len(self._urls) == 1:
                    raise CiderError(str(err)) from err
                await self.snapshot()
            except (TimeoutError, aiohttp.ClientError) as err:
                raise CiderError(str(err)) from err
