# wavehouse for Home Assistant

[Deutsch](README.de.md)

Control [wavehouse](https://github.com/niclas3332/wavehouse), the self-hosted music player, from Home Assistant.
Each wavehouse user you add becomes a media player in Home Assistant that follows the user's player live.

## What you get

- **Media player** per wavehouse user: song, artist, album, cover, position, play/pause, next, previous, seek,
  volume, shuffle and repeat. The attributes `next_title` and `next_artist` show the song that comes next.
- **Output as source**: the browser tabs and speakers (AirPlay, Chromecast) that wavehouse knows. Choosing a
  source moves the sound there.
- **Switch "Song liked"**: likes or unlikes the song that plays now.
- **Media browser**: liked songs, playlists, albums and artists. Play a whole list, play it from one song, or add
  it after the current song or at the end of the queue.

Home Assistant itself plays no sound: it controls the wavehouse player. When no output plays the sound, Play starts
on the output you chose last in Home Assistant. If there is none, choose a source first.

## Install

1. In HACS open the menu → **Custom repositories**, add `https://github.com/niclas3332/wavehouse-hass` as type
   **Integration**, then install **wavehouse** and restart Home Assistant.
2. In wavehouse open **Settings → API keys**, create a key (e.g. "Home Assistant") and copy it. It is shown only once.
3. In Home Assistant open **Settings → Devices & services → Add integration → wavehouse** and enter the address of
   wavehouse (e.g. `https://music.example.com`) and the key.

Needs wavehouse with API keys and Home Assistant 2026.3 or newer. A deleted key stops working; Home Assistant then
asks for a new one.

## Example automation

```yaml
actions:
  - action: media_player.select_source
    target: { entity_id: media_player.wavehouse_niclas }
    data: { source: Kitchen }
  - action: media_player.play_media
    target: { entity_id: media_player.wavehouse_niclas }
    data:
      media_content_type: music
      media_content_id: wavehouse://liked
```

## Support

If you like wavehouse, you can support the project on [GitHub Sponsors](https://github.com/sponsors/niclas3332) or via
[PayPal](https://www.paypal.com/paypalme/niclas3332).

## License

[GPL-3.0](LICENSE)
