# Terra Station for Home Assistant

An unofficial, read-only integration for the Terra Station local portal. It
polls the station directly over your network; it does not use Terra's cloud.

**Supported device:** Terra Station with Local Portal enabled and a configured
portal password. Other products and firmware without the local JSON API are
not supported. An internet connection is not required for polling.

## Install with HACS

Requires Home Assistant 2026.3 or later.

1. In HACS, open **Custom repositories** from the menu.
2. Add this GitHub repository with the **Integration** type.
3. Download **Terra Station** and restart Home Assistant.
4. Open **Settings → Devices & services → Add integration → Terra Station**.
5. Enter the station's local portal URL (for example `http://terra.local`) and
   the password you set when enabling **Local Portal**.

Use the full URL you use to open Local Portal, including `http://` or
`https://` and a port if one is needed. Use the station's local portal
password, not your Terra cloud account password.

Home Assistant must be able to reach the station. A DHCP reservation is useful
if you configure the integration by IP address. For a manual install, copy
`custom_components/terra` into the `custom_components` directory next to
Home Assistant's `configuration.yaml`, then restart and follow steps 4–5.

## Sensors

| Portal endpoint | Sensors |
| --- | --- |
| Overview | Overall station health |
| BirdNET | Status, latest bird and its timestamp, scientific name and confidence, plus detection and unique species counts for the past 24 hours |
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

### Bird confidence filter

The default minimum is **50%**, inclusive. To change it, open **Settings →
Devices & services → Terra Station → Configure** and set **Minimum detection
confidence** to a percentage from 0 to 100. This filters both the latest-bird
sensors and BirdNET's rolling 24-hour counts without changing the station's
recording or detection settings. If no detections qualify, the counts are
zero and the latest-bird sensors are unknown. BirdNET status is not filtered.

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

The integration reports the latest qualifying detection on each poll, not
every detection as an event. Multiple birds detected between polls can result
in a single notification. Changing the confidence threshold can also change the
latest qualifying detection. The integration does not download clips or change
station settings.

## Troubleshooting

- **Cannot connect:** Check that Local Portal is enabled and reachable on the
  same URL from Home Assistant's network. If the IP changed, use a DHCP
  reservation; currently a changed URL requires removing and adding the entry.
- **Invalid password:** Use the Local Portal password. If you changed it on
  the station, follow Home Assistant's reauthentication prompt.
- **No latest bird:** Check that the station has recent BirdNET detections
  and that your confidence threshold does not exclude them.
- **Some sensors unavailable:** Open the Local Portal to check the affected
  subsystem. In Home Assistant, download diagnostics from Terra Station's
  integration menu to check firmware and endpoint availability. The file
  excludes credentials, addresses, identifiers and raw station data.

**Network security:** On a plain HTTP portal, the password and session cookie
are sent without transport encryption. Use only a trusted LAN and do not
expose the portal to the internet. Home Assistant stores the portal password
in its config entry; protect your configuration and backups.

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
report in the test log.

## Publishing

The manifest assumes the public repository will be `n00tz/terra`. If you
publish elsewhere, update `documentation`, `issue_tracker` and `codeowners`
in `custom_components/terra/manifest.json`. Make the GitHub repository public
and add a description and topics (for example `home-assistant` and `hacs`).
Publish a GitHub release matching the manifest version for HACS users to
select. Adding a custom repository does not make it part of HACS's default
catalog; that is a separate submission.
