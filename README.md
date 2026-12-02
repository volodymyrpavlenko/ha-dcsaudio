# dCS Audio for Home Assistant

<img src="custom_components/dcsaudio/brand/icon.png" alt="dCS Audio" width="64" align="right">

Monitor and control a network-connected **dCS DAC** from Home Assistant. The integration communicates directly with the DAC over its local HTTP API. Setup requires the DAC's network address and no cloud credentials.

[Installation](#installation) · [Configuration](#configuration) · [Entities and controls](#entities-and-controls) · [Radio stations](#radio-stations) · [Help](#help) · [Contributing](#contributing)

## Compatibility

| Requirement | Details |
| --- | --- |
| Home Assistant | 2026.11.2 or newer |
| DAC | A network-enabled dCS DAC exposing the StreamUnlimited NSDK API. Controls vary by model and firmware. |
| Connection | The DAC's HTTP port must be reachable from Home Assistant. The default port is `80`. |

## Installation

### Marketplace

Once the repository is public, go to **Settings → Marketplace → Add from link**, enter `volodymyrpavlenko/ha-dcsaudio`, and select **Integration** if prompted. Open the listing and select **Install**. Restart Home Assistant if prompted. [Home Assistant Marketplace guide](https://www.home-assistant.io/integrations/marketplace/#custom-repositories)

[![Open dCS Audio in Home Assistant Marketplace](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=volodymyrpavlenko&repository=ha-dcsaudio&category=integration)

### Manual installation

1. Copy the entire [`custom_components/dcsaudio`](custom_components/dcsaudio/) folder into your Home Assistant configuration directory. The manifest should end up at `<config>/custom_components/dcsaudio/manifest.json`.
2. Restart Home Assistant.
3. Add the integration using the steps below.

## Configuration

Go to **Settings → Devices & services → Add integration** and search for **dCS Audio DAC**. Home Assistant reads device information from the DAC when you submit the form.

| Field | Value |
| --- | --- |
| Host | The DAC's IP address or hostname |
| Port | `80` by default |

## Entities and controls

| Where | What you can do |
| --- | --- |
| **Media player** | Control power, playback, volume, mute, and source. Play Airable favorites, custom radios, or direct stream URLs. |
| **Audio settings** | Change upsampling, PCM and DSD filters, mapper, sync mode, output settings, and balance where supported. |
| **Device controls** | Adjust display brightness, display state, logo illumination, phase, channel swap, and buffer mode where supported. |
| **Sensors** | Read the model name, software version, and control-board version in the **Model** sensor. Other sensors show input sample rate, bit depth, and device temperature. |

Open the DAC's device page to find its configuration and diagnostic entities. Some entities are disabled by default and can be enabled from the device page.

## Radio stations

- **Airable favorites** are stations saved to Radio Favorites in Mosaic. Their names appear in the media player's `favorite_radios` attribute.
- **Custom radios** are stations saved by stream URL. Their names appear in `custom_radios`, and you can browse them in Home Assistant's media browser.

Pass a station name from either list to `media_player.play_media`. If both lists contain the same name, the custom station takes precedence. You can also pass a direct HTTP or HTTPS stream URL.

While playing Airable radio, **Next** and **Previous** cycle through Airable favorites. From a station outside Favorites, they enter the list at the first or last station. While playing a saved custom radio, they cycle through custom stations. Both lists wrap and need at least two stations to enable these controls. Albums and playlists use the DAC's native track controls.

### Play a saved radio station from a script

Use `dcsaudio:resume-radio` in the start branch of a radio toggle script. It resumes the last saved station from its original list during the current integration session. If the station is gone or there is no history, it tries the first Airable favorite, then the first custom station. Replace `media_player.dcs_dac` with your DAC entity ID.

```yaml
- action: media_player.play_media
  target:
    entity_id: media_player.dcs_dac
  data:
    media_content_type: music
    media_content_id: "dcsaudio:resume-radio"
```

On Bartók and Rossini with control-board firmware 3.00 or newer, the integration checks for Map4, Map5, DSDx4 upsampling, and the PCM Peak Control switch. Turning PCM Peak Control on clips intersample peaks in PCM audio. Firmware 3.00 also makes the existing PCM Filters 5 and 6 available at 48, 88.2, and 96 kHz. Older devices keep their existing controls and option lists. [dCS firmware release notes](https://dcs.community/t/introducing-v3-0-firmware-for-bartok-rossini/9266)

## Help

- **Setup cannot connect.** Check the host and port from Home Assistant's network and confirm the DAC is online.
- **A control is missing.** Check the entity's enabled state and whether your model and firmware expose the setting.
- **A station does not play.** For favorites and custom radios, use the exact name from the corresponding media player attribute. For a direct stream, confirm the DAC can reach its URL.

For a bug report, include the Home Assistant and integration versions, DAC model and firmware, steps to reproduce, and relevant `custom_components.dcsaudio` logs with personal and network details removed. [Report an issue](https://github.com/volodymyrpavlenko/ha-dcsaudio/issues)

## Contributing

Describe the Home Assistant version and DAC model and firmware used to verify a change. For protocol changes, include sanitized evidence for the affected NSDK paths or values. The repository runs hassfest and Marketplace validation on pull requests. [Contributor instructions](AGENTS.md)

## License

[Apache License 2.0](LICENSE.md)
