# Cider Media Player Integration for Home Assistant

This custom component integrates the Cider Music Player with Home Assistant, allowing you to control and monitor your Cider player through the Home Assistant interface.

## Features

- Media playback control (play, pause, stop, next, previous, seek)
- Volume control and mute (restores the last known nonzero level)
- Track information display
- Player status monitoring
- Cider v2: shuffle, repeat, library browsing, library playback and current-track favorites

## Installation

### Manual Installation

1. Copy the `cider_player` folder to your Home Assistant's `custom_components` directory
2. Restart Home Assistant
3. Add the integration through the Home Assistant UI: **Settings** → **Devices & Services** → **+ ADD INTEGRATION** → Search for "Cider Media Player"

## Configuration

This integration supports config flow, which means you can configure it entirely through the Home Assistant UI. No manual YAML configuration is required.

### Required Information

- Cider player's IP address or local hostname (e.g. `192.168.1.100` or `cider.local`)
- Port number (default `10767`)
- Cider API token with `playback` for status and controls, plus `audio` for volume and mute. Add `library` for browsing and changing favorites. Neither `account` nor `queue` is required.

The integration uses [Cider API v2](https://taproom.cider.sh/docs/api/) by default. Existing configurations are reused. If `GET /api/v2/playback` returns 404 or 405, it automatically uses v1 on that host. Authentication and permission errors do not trigger a downgrade. If needed, reconfigure the integration with a new token. Setup checks playback access without changing the volume.

### Media browser and favorites (API v2)

Select the Cider player in Home Assistant and open **Browse media**. Choose Playlists, Albums, Artists, Songs or Recently added. Open an artist to see their albums, or open a playlist or album to see its tracks. Albums and playlists can also be played as a whole. Lists load on demand, 50 items at a time.

For automations use `media_player.play_media` with the browser's `media_content_type` and `media_content_id` (for example `playlist` and `playlists/p.EXAMPLE`, `album` and `albums/l.EXAMPLE`, or `track` and `songs/i.EXAMPLE`). Replace the example ID with the actual Apple Music **library** ID, not a catalog ID.

The player exposes `in_favorites` and `in_library` for the current track when available. To mark the currently playing track as a favorite:

```yaml
action: cider_player.set_favorite
target:
  entity_id: media_player.cider
data:
  favorite: true
```

Set `favorite: false` to clear the current rating without disliking or skipping the song. Shuffle and repeat use Home Assistant's standard media player controls.

### Multiple Hosts / Fallback

You can enter multiple hosts separated by commas (e.g. `192.168.1.100, 192.168.2.100`). This is useful when the machine running Cider has several addresses (e.g. both a WiFi and a LAN IP): the integration tries the last working host first and automatically falls back to the next one if it becomes unreachable.

## Requirements

- Home Assistant Core
- Cider Music Player running on your network
- `aiohttp` Python package (automatically installed)

## Support

For bugs, feature requests, or support questions, please create an issue on the [GitHub repository](https://github.com/chrispycode/cider_player).

## License

This project is licensed under the MIT License

## Contributors

- [@chrispycode](https://github.com/chrispycode) - Maintainer

