# Changelog

## [1.3.0](https://github.com/n00tz/ha-terra-station/releases/tag/1.3.0) - 2026-12-31

- Added an optional [Terra detections dashboard card](README.md#audio-clips-on-a-dashboard) with a **Play** button for detections that have a clip. Home Assistant streams FLAC audio on demand through an authenticated endpoint. Recordings stay on Terra Station and aren't archived by Home Assistant.
- Added an opaque `clip_ref` to playable detection rows. Existing Markdown dashboards continue to work without the new card.
- Categorized Terra Station under **Sensors** in the Home Assistant integration manifest.

## [1.2.0](https://github.com/n00tz/ha-terra-station/releases/tag/1.2.0) - 2026-12-31

- Added the **BirdNET detection history** sensor. It lists individual detections from the rolling 24-hour window, including repeated detections of the same species, with their original timestamps and confidence scores.
- History respects the existing confidence filter and reports when only part of the station's history could be loaded. Existing sensors and entity IDs are unchanged.
- Added a [Markdown dashboard example](README.md#detection-history) for displaying detection history alongside the 24-hour counts.

## [1.1.0](https://github.com/n00tz/ha-terra-station/releases/tag/1.1.0) - 2026-12-30

- Added optional [Inky Bird artwork](README.md#optional-inky-bird-artwork). When connected to an existing private controller, Home Assistant can display its approved portrait for the latest qualifying detection. No images are bundled; artwork is credited to Inky Bird by Henry Sowell (veteranbv).
- Added a `wikipedia_url` attribute to **Latest bird** for opening a [Wikipedia species search](README.md#wikipedia-search-links), even when Inky Bird is not configured.
- Updated installation instructions to use the HACS default catalog without adding a custom repository.

## [1.0.2](https://github.com/n00tz/ha-terra-station/releases/tag/1.0.2) - 2026-12-28

- Free and used storage sensors now default to gigabytes (GB) with two decimal places. Existing Home Assistant unit preferences are preserved.
- Device info now shows the Local Portal version alongside the firmware version when both are available. Diagnostics report the versions separately.

## [1.0.1](https://github.com/n00tz/ha-terra-station/releases/tag/1.0.1) - 2026-12-28

- Added the MIT license for HACS default catalog eligibility. Integration behavior is unchanged from 1.0.0.

## [1.0.0](https://github.com/n00tz/ha-terra-station/releases/tag/1.0.0) - 2026-12-28

- First stable release for Home Assistant 2026.3 or later. Polls the password-protected Local Portal without a Terra cloud dependency.
- Added read-only station health, hardware, storage, audio, GPS, radio, and network sensors.
- Added the latest qualifying BirdNET detection and rolling 24-hour counts, with a configurable confidence threshold that defaults to 50% inclusive.
- Added UI setup and mDNS discovery on the local network.
