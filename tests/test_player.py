"""Exercise the integration against a local HTTP server, not a real player."""

import unittest
from unittest.mock import patch

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from homeassistant.components.media_player import (
    BrowseError,
    MediaPlayerEntityFeature,
    RepeatMode,
)
from homeassistant.exceptions import HomeAssistantError

from .. import config_flow
from ..api import CiderClient
from ..media_player import CiderMediaPlayer


class PlayerTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.calls = []
        self.responses = {}
        app = web.Application()
        app.router.add_route("*", "/api/{path:.*}", self.respond)
        client = TestClient(TestServer(app))
        await client.start_server()
        self.addAsyncCleanup(client.close)
        self.session = client.session
        self.port = str(client.port)
        self.api = CiderClient(self.session, ["127.0.0.1"], self.port, "test", False)
        self.player = CiderMediaPlayer(self.api, "Test")

    async def respond(self, request):
        if request.headers.get("apptoken") != "test":
            return web.Response(status=401)
        path = request.match_info["path"]
        self.query = dict(request.query)
        body = await request.json() if request.can_read_body else None
        self.calls.append((request.method, path, body))
        result = self.responses.get(path, 204 if request.method != "GET" else 404)
        if isinstance(result, int):
            return web.Response(status=result)
        return web.json_response(result)

    async def test_library_browser(self):
        root = await self.player.async_browse_media()
        self.assertEqual(len(root.children), 5)
        self.assertEqual(self.calls, [])
        self.responses["v2/library/artists"] = {
            "data": {"items": [{"name": "Artist", "id": "r.1"}]}
        }
        self.responses["v2/library/artists/r.1/albums"] = {
            "data": {"items": [{"name": "Album", "id": "l.1"}]}
        }
        self.responses["v2/library/albums/l.1/songs"] = {
            "data": {"items": [{"name": "Track", "id": "i.1", "artistName": "Artist"}]},
            "meta": {"total": 2},
        }

        async def open_node(node):
            return await self.player.async_browse_media(
                node.media_content_type, node.media_content_id
            )

        artists = await open_node(root.children[2])
        self.assertFalse(artists.children[0].can_play)
        albums = await open_node(artists.children[0])
        album = albums.children[0]
        self.assertTrue(album.can_play and album.can_expand)
        tracks = await open_node(album)
        track, more = tracks.children
        self.assertEqual(track.title, "Track — Artist")
        self.assertFalse(track.can_expand)
        page = await open_node(more)
        self.assertEqual(self.query, {"offset": "1", "limit": "50"})
        self.assertEqual(len(page.children), 1)
        for item in (album, track):
            await self.player.async_play_media(
                item.media_content_type, item.media_content_id
            )
        self.assertEqual(
            self.calls[-2:],
            [
                (
                    "POST",
                    "v2/playback/play-collection",
                    {"type": "library-albums", "id": "l.1"},
                ),
                ("POST", "v2/playback/play-href", {"href": "/v1/me/library/songs/i.1"}),
            ],
        )

    async def test_recently_added_and_permissions(self):
        self.responses["v2/library/recently-added"] = {
            "data": {
                "items": [
                    {"id": "p.1", "type": "library-playlists", "name": "List"},
                    {"id": "a", "type": "unknown"},
                ]
            }
        }
        page = await self.player.async_browse_media("library", "recently-added")
        self.assertEqual(len(page.children), 1)
        playlist = page.children[0]
        self.assertEqual(playlist.media_content_id, "playlists/p.1")
        self.responses["v2/library/playlists/p.1/songs"] = 403
        with self.assertRaisesRegex(BrowseError, "library permission"):
            await self.player.async_browse_media("playlist", playlist.media_content_id)
        with self.assertRaises(BrowseError):
            await self.player.async_browse_media("library", "albums/../account")
        with self.assertRaises(HomeAssistantError):
            await self.player.async_play_media("track", "songs/../account")
        self.assertEqual(len(self.calls), 2)

    async def test_extended_controls(self):
        self.responses["v2/playback"] = {
            "data": {
                "state": "playing",
                "shuffleMode": False,
                "repeatMode": "one",
                "nowPlaying": {"inFavorites": True},
            }
        }
        await self.player.async_update()
        self.assertTrue(
            self.player.supported_features & MediaPlayerEntityFeature.BROWSE_MEDIA
        )
        self.assertFalse(self.player.shuffle)
        self.assertEqual(self.player.repeat, RepeatMode.ONE)
        self.assertTrue(self.player.extra_state_attributes["in_favorites"])
        await self.player.async_set_shuffle(True)
        await self.player.async_set_repeat(RepeatMode.OFF)
        await self.player.async_set_favorite(False)
        self.assertEqual(
            self.calls[1:],
            [
                ("PUT", "v2/playback/shuffle", {"enabled": True}),
                ("PUT", "v2/playback/repeat", {"mode": "none"}),
                ("PUT", "v2/library/now-playing/rating", {"rating": 0}),
            ],
        )
        self.assertFalse(self.player.extra_state_attributes["in_favorites"])

    async def test_v2_snapshot_and_controls(self):
        self.responses["v2/playback"] = {
            "data": {
                "state": "playing",
                "volume": 0.4,
                "nowPlaying": {
                    "name": "Title",
                    "artistName": "Artist",
                    "artwork": {"url": "https://example.org/a"},
                },
                "time": {"currentTime": 23.5, "duration": 180},
            }
        }
        await self.player.async_update()
        self.assertEqual(self.player.state, "playing")
        self.assertEqual(self.player.media_title, "Title")
        self.assertEqual(self.player.media_position, 23.5)
        self.assertEqual(self.player.media_duration, 180)
        await self.player.async_mute_volume(True)
        self.assertTrue(self.player.is_volume_muted)
        await self.player.async_mute_volume(False)
        await self.player.async_media_seek(50.5)
        await self.player.async_media_next_track()
        self.assertEqual(
            self.calls,
            [
                ("GET", "v2/playback", None),
                ("PATCH", "v2/audio/volume", {"volume": 0}),
                ("PATCH", "v2/audio/volume", {"volume": 0.4}),
                ("POST", "v2/playback/seek", {"position": 50.5}),
                ("POST", "v2/playback/next", {}),
            ],
        )
        self.responses["v2/playback"] = {
            "data": {"state": "stopped", "nowPlaying": None}
        }
        await self.player.async_update()
        self.assertEqual(self.player.state, "idle")
        self.assertIsNone(self.player.media_title)
        self.assertIsNone(self.player.media_position)

    async def test_legacy_config_and_polling(self):
        self.responses.update(
            {
                "v1/playback/is-playing": {"is_playing": False},
                "v1/playback/volume": {"volume": 0.3},
                "v1/playback/now-playing": {"info": {"durationInMillis": 201000}},
            }
        )
        with patch.object(
            config_flow, "async_get_clientsession", return_value=self.session
        ):
            self.assertTrue(
                await config_flow.validate_input(
                    None, ["127.0.0.1"], "test", self.port, False
                )
            )
        self.calls.clear()
        await self.player.async_update()
        await self.player.async_update()
        self.assertEqual(self.calls.count(("GET", "v2/playback", None)), 1)
        self.assertEqual(self.player.state, "paused")
        self.assertEqual(self.player.media_duration, 201)
        self.assertFalse(
            self.player.supported_features & MediaPlayerEntityFeature.BROWSE_MEDIA
        )
        with self.assertRaises(HomeAssistantError):
            await self.player.async_set_favorite(True)
        with self.assertRaises(BrowseError):
            await self.player.async_browse_media()
        await self.player.async_set_volume_level(0.7)
        await self.player.async_media_play()
        self.assertEqual(
            self.calls[-2:],
            [
                ("POST", "v1/playback/volume", {"volume": 0.7}),
                ("POST", "v1/playback/play", {}),
            ],
        )

    async def test_no_downgrade_on_errors(self):
        for response in (401, 403, 500, {"data": {}}):
            self.responses["v2/playback"] = response
            self.calls.clear()
            await self.player.async_update()
            self.assertFalse(self.player.available)
            self.assertEqual(self.calls, [("GET", "v2/playback", None)])
        self.responses["v2/audio/volume"] = 403
        with self.assertRaises(HomeAssistantError):
            await self.player.async_set_volume_level(0.3)

    async def test_unreachable_first_host(self):
        self.responses["v2/playback"] = {"data": {"state": "playing"}}
        api = CiderClient(
            self.session, ["127.0.0.2", "127.0.0.1"], self.port, "test", False
        )
        await api.snapshot()
        await api.command("pause")
        self.assertEqual(self.calls[-1], ("POST", "v2/playback/pause", {}))
