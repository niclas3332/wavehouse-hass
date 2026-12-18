# wavehouse für Home Assistant

[English](README.md)

Steuere [wavehouse](https://github.com/niclas3332/wavehouse), den selbst gehosteten Musik-Player, aus Home Assistant.
Jeder wavehouse-Nutzer, den du hinzufügst, wird in Home Assistant ein Media-Player, der dem Player des Nutzers live folgt.

## Was du bekommst

- **Media-Player** pro wavehouse-Nutzer: Song, Künstler, Album, Cover, Position, Play/Pause, Weiter, Zurück,
  Springen, Lautstärke, Shuffle und Wiederholen. Die Attribute `next_title` und `next_artist` zeigen den nächsten Song.
- **Ausgabe als Quelle**: die Browser-Tabs und Lautsprecher (AirPlay, Chromecast), die wavehouse kennt. Eine Quelle
  zu wählen holt den Ton dorthin.
- **Schalter „Song geliked“**: liked den Song, der gerade läuft, oder nimmt das Like zurück.
- **Medien-Browser**: Lieblingssongs, Playlists, Alben und Künstler. Spiele eine ganze Liste, ab einem Song, oder
  hänge sie nach dem aktuellen Song oder ans Ende der Warteschlange.

Home Assistant spielt selbst keinen Ton, es steuert den wavehouse-Player. Spielt gerade keine Ausgabe, startet Play
auf der Ausgabe, die du zuletzt in Home Assistant gewählt hast. Gibt es keine, wähle zuerst eine Quelle.

## Installieren

1. In HACS das Menü → **Benutzerdefinierte Repositories** öffnen, `https://github.com/niclas3332/wavehouse-hass`
   als Typ **Integration** hinzufügen, dann **wavehouse** installieren und Home Assistant neu starten.
2. In wavehouse **Einstellungen → API-Schlüssel** öffnen, einen Schlüssel erstellen (z. B. „Home Assistant“) und
   kopieren. Er wird nur einmal angezeigt.
3. In Home Assistant **Einstellungen → Geräte & Dienste → Integration hinzufügen → wavehouse** öffnen und die Adresse
   von wavehouse (z. B. `https://musik.example.com`) und den Schlüssel eintragen.

Braucht wavehouse mit API-Schlüsseln und Home Assistant 2026.3 oder neuer. Ein gelöschter Schlüssel geht nicht mehr;
Home Assistant fragt dann nach einem neuen.

## Beispiel-Automation

```yaml
actions:
  - action: media_player.select_source
    target: { entity_id: media_player.wavehouse_niclas }
    data: { source: Küche }
  - action: media_player.play_media
    target: { entity_id: media_player.wavehouse_niclas }
    data:
      media_content_type: music
      media_content_id: wavehouse://liked
```

## Unterstützen

Wenn dir wavehouse gefällt, kannst du das Projekt über [GitHub Sponsors](https://github.com/sponsors/niclas3332) oder
per [PayPal](https://www.paypal.com/paypalme/niclas3332) unterstützen.

## Lizenz

[GPL-3.0](LICENSE)
