# Terra Station for Home Assistant

[![CI: HACS, hassfest, and tests](https://github.com/n00tz/ha-terra-station/actions/workflows/validate.yml/badge.svg?branch=main&event=push)](https://github.com/n00tz/ha-terra-station/actions/workflows/validate.yml?query=branch%3Amain)
[![Latest GitHub release](https://img.shields.io/github/v/release/n00tz/ha-terra-station?label=Release)](https://github.com/n00tz/ha-terra-station/releases/latest)
[![Home Assistant 2026.3 or later](https://img.shields.io/badge/Home%20Assistant-2026.3%2B-18BCF2?logo=home-assistant&logoColor=white)](#install-with-hacs)
[![Listed in the HACS default catalog](https://img.shields.io/badge/HACS-Default%20catalog-41BDF5?logo=home-assistant-community-store&logoColor=white)](#install-with-hacs)
[![MIT license](https://img.shields.io/badge/License-MIT-green)](LICENSE)

An unofficial, read-only integration for the Terra Station local portal. It
polls the station directly over your network; it does not use Terra's cloud.

**Supported device:** Terra Station with Local Portal enabled and a configured
portal password. Other products and firmware without the local JSON API are
not supported. An internet connection is not required for polling.

## Install with HACS

Requires Home Assistant 2026.3 or later.

1. Open HACS and search for **Terra Station**. No custom repository is needed.
2. Download **Terra Station** and restart Home Assistant.
3. Open **Settings → Devices & services → Add integration → Terra Station**.
4. Enter the station's local portal URL (for example `http://terra.local`) and
   the password you set when enabling **Local Portal**.

On the same network, Home Assistant can also discover stations that announce
themselves over mDNS and serve Local Portal over standard HTTP. Open the
discovered **Terra Station** card and enter the portal password to confirm.
Discovery itself does not send a password. For entries set up this way,
Home Assistant can follow an address change when the same advertised MAC
appears at a verified Terra portal. Keep this discovery on a trusted LAN;
standard HTTP and mDNS are not authenticated transports.

Use the full URL you use to open Local Portal, including `http://` or
`https://` and a port if one is needed. Use the station's local portal
password, not your Terra cloud account password.

Home Assistant must be able to reach the station. A DHCP reservation is useful
if you configure the integration by IP address. For a manual install, download
the source archive from the [latest release](https://github.com/n00tz/ha-terra-station/releases/latest).
Copy `custom_components/terra` into the `custom_components` directory next to
Home Assistant's `configuration.yaml`, then restart and follow steps 3–4.

## Sensors

| Portal endpoint | Sensors |
| --- | --- |
| Overview | Overall station health |
| BirdNET | Status, latest bird and its timestamp, scientific name and confidence, plus detection history and detection and unique species counts for the past 24 hours |
| Hardware | Status, CPU temperature and usage, memory usage, uptime |
| Storage | Status, free space, used space |
| Audio | Status, left and right RMS levels (dBFS), clipping percentage |
| GPS | Fix status, satellite count, altitude, horizontal accuracy |
| Radio | Receiver status and valid frame counts for 2.4 GHz and 434 MHz |
| Network | Network status, internet reachability, Wi-Fi signal and link speed |

Every 30 seconds, the integration fetches the overview and polls BirdNET and
each telemetry endpoint once. If an optional endpoint fails, only its sensors
become unavailable. Missing readings, such as a GPS sample without a fix, appear
as unknown. The integration does not expose GPS coordinates or Wi-Fi network
names as entities. It renews the portal session when it expires and prompts
for a new password if authentication fails.

Uptime and the two valid radio frame counters are disabled by default on new
installations. Enable them from the device's entity list if you need them.
Existing entity preferences are unchanged.

Free and used storage default to gigabytes (GB) with two decimal places. If
existing storage sensors still show bytes, open each sensor's settings in
Home Assistant and change its **Unit of measurement** to **GB**.

### Bird confidence filter

The default minimum is **50%**, inclusive. To change it, open **Settings →
Devices & services → Terra Station → Configure** and set **Minimum detection
confidence** to a percentage from 0 to 100. This filters both the latest-bird
sensors and BirdNET's rolling 24-hour counts without changing the station's
recording or detection settings. If no detections qualify, the counts are
zero and the latest-bird sensors are unknown. BirdNET status is not filtered.

### Detection history

**BirdNET detection history** lists the station's qualifying detections for the
rolling 24-hour window, newest first, including repeated detections of the same
species. The sensor's state counts the loaded rows; the existing **BirdNET
detections (24 h)** sensor still reports the station's total. Use the history
sensor's `detections` attribute in a Markdown card. Each row contains `name`,
`scientific_name`, `detected_at` (the original station time as ISO 8601), and
`confidence` (percent).
Rows also include `clip_ref`, an opaque playback reference or `null` when the
station does not report a playable clip.

`history_complete` is false if pagination fails, reaches the 20-page or
eight-second history limit, or cannot reconcile the rows with the station's
total. The integration keeps the rows it could read and does not change how the
latest detection or counters are reported. A successful empty window has zero
rows. The history is fetched from the station, so it includes detections made
before Home Assistant started; rows are not stored in Recorder or exported in
diagnostics. This is not a long-term archive.

For an Observation Notebook, place the two 24-hour count sensors above a
Markdown card like this. Replace the example entity ID with your history sensor:

```yaml
type: markdown
title: Recent detections (24 h)
content: |-
  {% set entity = 'sensor.backyard_birdnet_detection_history' -%}
  {% set rows = state_attr(entity, 'detections') or [] -%}
  {% if not has_value(entity) -%}
  Detection history is unavailable.
  {% else -%}
  {% if not state_attr(entity, 'history_complete') -%}
  **Partial history:** The station's total may be higher.

  {% endif -%}
  {% if rows -%}
  | Heard | Bird | Confidence |
  | --- | --- | ---: |
  {% for row in rows -%}
  | {{ as_local(as_datetime(row.detected_at)).strftime('%b %d %H:%M:%S') }} | {{ row.name | e | replace('|', '&#124;') }} | {{ row.confidence }}% |
  {% endfor -%}
  {% elif state_attr(entity, 'history_complete') -%}
  No detections met your confidence filter.
  {% endif -%}
  {% endif %}
```

### Audio clips on a dashboard

The optional **Terra detections card** lists the same rolling history and
adds a **Play** button for detections with a clip. No extra Terra setup is
needed beyond Local Portal access and existing clips on the station. The
regular Markdown card still works without installing the playback card.

1. Install or upgrade Terra Station to 1.3.0 or later and restart Home Assistant.
2. In an administrator's Home Assistant profile, enable **Advanced mode** if
   needed. In **Settings → Dashboards → ⋮ → Resources**, add
   `/terra/terra-detections-card.js` as a **JavaScript module**. If you manage
   dashboard resources in YAML, add the equivalent `url` and `type: module`
   entry under `lovelace: resources:` instead. Reload the dashboard.
3. Open **Edit dashboard → Add card → Manual**, then paste the YAML below,
   replacing `entity` with your **BirdNET detection history** sensor. To replace
   the Markdown logbook, paste this into that card's code editor instead.

```yaml
type: custom:terra-detections-card
entity: sensor.backyard_birdnet_detection_history
title: Recent detections (24 h)
```

Select **Play** to listen in your browser. Home Assistant streams the FLAC
clip from Terra on demand; it does not copy recordings to its filesystem or
Recorder. The browser must support FLAC playback. Home Assistant uses the
existing portal session server-side and a short-lived, signed playback URL
for the browser. Users who can read the history sensor can play its clips;
only add this card to dashboards where that is appropriate. The Terra portal
does not need to be exposed to the browser or the internet.

**No clip** means the station did not report one. If it has since removed a
clip, playback may show **Clip unavailable** without removing the detection.
If a paused clip stops working after several minutes, select **Play** again.
Removing the card and its JavaScript resource stops dashboard playback
without affecting the sensors.

### Wikipedia search links

The **Latest bird** sensor exposes a `wikipedia_url` attribute for the latest
qualifying detection. It opens an English Wikipedia search by scientific name
(or common name if the scientific name is missing). Home Assistant builds the
link locally and does not contact Wikipedia; your browser does so only when
you open the link. No Inky Bird setup is needed for this feature.

To put a clickable link on your dashboard, add a Markdown card. Replace the
example entity ID with your **Latest bird** sensor ID:

```yaml
type: markdown
content: >-
  {% set url = state_attr('sensor.backyard_latest_bird', 'wikipedia_url') %}
  {% if url %}
    [Search Wikipedia for this bird]({{ url }})
  {% else %}
    No qualifying detection.
  {% endif %}
```

### Optional Inky Bird artwork

If you already run a private [Inky Bird controller](https://github.com/veteranbv/inky-bird),
open **Settings → Devices & services → Terra Station → Configure** and enter
its base HTTP(S) address, including any port, in **Inky Bird controller URL**.
Do not enter an owner login, token, or dashboard path. Leave the field blank
to disable artwork. For installing or managing the controller and approving
plates, follow the maintainer's [setup documentation](https://github.com/veteranbv/inky-bird/blob/main/docs/README.md)
and [catalog API reference](https://github.com/veteranbv/inky-bird/blob/main/docs/reference.md#browser-applications).
Keep the controller on a trusted private network reachable by Home Assistant;
there is no need to expose it publicly or enable browser CORS or framing.

Terra matches the detection's scientific name against Inky Bird's active
catalog, refreshed at most every five minutes. The **Latest bird illustration**
image entity serves the matching approved portrait through Home Assistant when
requested. If no detection qualifies, Inky is unreachable, or the catalog has
no matching plate, the image may be unavailable; the detection sensors and
Wikipedia link do not depend on artwork. This does not import detections into
Inky Bird or control its physical display.

Add the image entity to a [Picture entity card](https://www.home-assistant.io/dashboards/picture-entity/).
Replace the entity ID as needed:

```yaml
type: picture-entity
entity: image.backyard_latest_bird_illustration
name: "Latest bird · Illustration by Inky Bird"
fit_mode: contain
show_state: false
```

**Illustration credit:** All artwork served by this feature comes from
[Inky Bird by Henry Sowell (veteranbv)](https://github.com/veteranbv/inky-bird).
Terra Station does not bundle, generate, or save the illustrations. See Inky
Bird's [artwork and licensing notes](https://github.com/veteranbv/inky-bird#one-plate-several-ways-to-see-it).

## Automation example

Notify when a qualifying detection arrives. Trigger on the timestamp, not the
bird name, so back-to-back detections of the same species can both notify.
Replace the example entity IDs with those on your Terra Station device.

```yaml
alias: Announce a new Terra bird detection
triggers:
  - trigger: state
    entity_id: sensor.backyard_latest_bird_detected_at
    not_from: [unknown, unavailable]
    not_to: [unknown, unavailable]
actions:
  - action: persistent_notification.create
    data:
      title: Terra Station
      message: "{{ states('sensor.backyard_latest_bird') }} detected."
```

The timestamp sensor reports the latest qualifying detection on each poll, not
every detection as an event. Use [detection history](#detection-history) to view
multiple detections between polls. Changing the confidence threshold can change the
latest qualifying detection. Clip playback is on demand and does not change
station settings.

## Troubleshooting

- **Cannot connect:** Check that Local Portal is enabled and reachable on the
  same URL from Home Assistant's network. If a manually configured address
  changed, open the Terra Station entry menu and choose **Reconfigure**.
  Enter the new URL and portal password. Home Assistant verifies that it is
  the same station and keeps your entities and BirdNET options. A manual
  reconfiguration replaces any previous automatic address binding.
- **Portal points to a different station:** Follow the issue in **Settings →
  System → Repairs** to reconfigure the original station. Do not enter a
  different device's address to replace it; add the other station separately.
- **Invalid password:** Use the Local Portal password. If you changed it on
  the station, follow Home Assistant's reauthentication prompt.
- **No latest bird:** Check that the station has recent BirdNET detections
  and that your confidence threshold does not exclude them.
- **Some sensors unavailable:** Open the Local Portal to check the affected
  subsystem. In Home Assistant, download diagnostics from Terra Station's
  integration menu to check the firmware version, portal version, and endpoint
  availability. The versions are also shown together in **Device info** when
  the station reports both. Diagnostics exclude credentials, addresses,
  identifiers and raw station data.
- **Checking logs:** Home Assistant logs station-wide failures and recovery
  once per outage. To see outages and recovery for individual endpoints, set
  `custom_components.terra.coordinator` to `info` in the Home Assistant logger
  configuration. An optional endpoint that is absent from the first poll is
  treated as an initial baseline, not a new outage.

**Network security:** On a plain HTTP portal, the password and session cookie
are sent without transport encryption. Use only a trusted LAN and do not
expose the portal to the internet. Home Assistant stores the portal password
in its config entry; protect your configuration and backups.

If troubleshooting doesn't resolve the problem, [open a GitHub issue](https://github.com/n00tz/ha-terra-station/issues).

## Uninstall

In **Settings → Devices & services → Terra Station**, use the entry's menu to
delete each configured station. Then remove Terra Station in HACS and restart
Home Assistant. For a manual install, remove `custom_components/terra` from
your configuration directory and restart instead.

## Integration quality

[`quality_scale.yaml`](custom_components/terra/quality_scale.yaml) tracks the
[Home Assistant integration quality rules](https://developers.home-assistant.io/docs/core/integration-quality-scale/rules).
This is a self-assessment for a custom integration, not an official tier.
CI runs the HACS and hassfest validators and publishes a per-module coverage
report in the test log. It requires **100% branch-aware coverage** of the
config flow and **more than 95% in every integration module**.

| Bronze rules | Evidence |
| --- | --- |
| `brands` | Home Assistant 2026.3+ [loads custom integration images locally](https://contributors.home-assistant.io/blog/2026/02/24/brands-proxy-api/). The [brand test](tests/test_brand.py) checks that Home Assistant serves the packaged 256 px and 512 px icons and uses the square icon as the logo fallback. The artwork is unofficial; no Core brands submission is claimed. |
| `config-flow`, `config-flow-test-coverage`, `test-before-configure`, `test-before-setup`, `unique-config-entry` | The [flow tests](tests/test_config_flow.py) use a real Home Assistant config flow and a test portal. They cover connection and password failures, invalid URLs, recovery in the same form, station identity, duplicate entries, offline setup retries, and reauthentication. The [setup test](tests/test_setup.py) changes the BirdNET option in the UI flow and checks the resulting sensor values. |
| `appropriate-polling`, `common-modules`, `entity-event-setup`, `entity-unique-id`, `has-entity-name`, `runtime-data` | A shared [coordinator](custom_components/terra/coordinator.py) polls once per endpoint every 30 seconds; entities use Home Assistant's coordinator listener lifecycle. The shared [entity base](custom_components/terra/entity.py) uses station-scoped IDs and device-relative names. The [setup test](tests/test_setup.py) verifies the request count, entity identity, refresh, and unload through the config entry's runtime coordinator. |
| `dependency-transparency` | The [manifest](custom_components/terra/manifest.json) declares no additional packages; runtime code uses Home Assistant's installed dependencies. CI tests against the minimum supported Home Assistant release. |
| `docs-high-level-description`, `docs-installation-instructions`, `docs-removal-instructions` | See the overview, [installation](#install-with-hacs), and [uninstall](#uninstall) sections above. |

Terra Station is read-only and registers no custom actions, conditions, or
triggers. Its sensors can still be used with Home Assistant's standard
automation triggers and conditions.

| Silver rules | Evidence |
| --- | --- |
| `config-entry-unloading`, `entity-unavailable`, `log-when-unavailable`, `reauthentication-flow` | The [setup](tests/test_setup.py) and [config-flow](tests/test_config_flow.py) tests verify unload/reload, sensor availability, one log per outage and recovery, and password replacement. An optional endpoint outage affects only that endpoint's sensors. |
| `docs-configuration-parameters`, `docs-installation-parameters` | See the [BirdNET filter](#bird-confidence-filter) and [setup fields](#install-with-hacs) above. |
| `integration-owner`, `parallel-updates` | The [manifest](custom_components/terra/manifest.json) names the maintainer. The [read-only sensor platform](custom_components/terra/sensor.py) declares `PARALLEL_UPDATES = 0` because the coordinator handles polling. |
| `test-coverage` | [CI](.github/workflows/validate.yml) checks the branch-aware coverage of each module, rather than only the overall average. |
| `action-exceptions` | Exempt: the integration registers no actions. |

| Gold rules | Evidence |
| --- | --- |
| `discovery`, `discovery-update-info`, `reconfiguration-flow` | The [config-flow tests](tests/test_config_flow.py) verify password-free portal discovery, authenticated setup, address updates only for a matching enrolled MAC, and reconfiguration that preserves the station ID and options. |
| `repair-issues`, `exception-translations`, `icon-translations` | The [config-flow tests](tests/test_config_flow.py) verify repair creation and clearing, translated error and repair text, and Home Assistant loading the packaged entity icons. |
| `entity-disabled-by-default`, `entity-category`, `entity-device-class`, `entity-translations`, `devices` | The [sensor platform](custom_components/terra/sensor.py) defines diagnostics, device classes, translation keys, and opt-in defaults. The [setup test](tests/test_setup.py) checks entity registration and the default-disabled diagnostics. |
| `diagnostics` | The [setup test](tests/test_setup.py) checks the diagnostic export's allowlist; it contains no raw response data, credentials, addresses, or station identifiers. |
| `docs-data-update`, `docs-examples`, `docs-known-limitations`, `docs-supported-devices`, `docs-supported-functions`, `docs-troubleshooting`, `docs-use-cases` | See [sensors](#sensors), [the automation example](#automation-example), and [troubleshooting](#troubleshooting). |
| `dynamic-devices`, `stale-devices` | Exempt: each entry owns one station and no child devices; removing the entry removes its device. |

| Platinum rules | Evidence |
| --- | --- |
| `async-dependency`, `inject-websession` | The [in-tree client](custom_components/terra/api.py) awaits `aiohttp` requests on Home Assistant's event loop. Home Assistant supplies the session and connector, with one cookie jar per station and no cookie storage for discovery probes. The [flow tests](tests/test_config_flow.py) verify that two stations on the same host do not share cookies. |
| `strict-typing` | [Strict mypy](mypy.ini) checks every integration module in [CI](.github/workflows/validate.yml), including the bundled client. Home Assistant's config entry runtime data is typed, and the client narrows decoded portal data before using it. To run locally with the CI dependencies installed, run `python -m mypy` from the repository root. |
