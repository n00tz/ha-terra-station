# Terra Station for Home Assistant

An unofficial, read-only integration for the Terra Station local portal. It
polls the station directly over your network; it does not use Terra's cloud.

## Install with HACS

Requires Home Assistant 2026.3 or later.

1. In HACS, open **Custom repositories** from the menu.
2. Add this GitHub repository with the **Integration** type.
3. Download **Terra Station** and restart Home Assistant.
4. Open **Settings → Devices & services → Add integration → Terra Station**.
5. Enter the station's local portal URL (for example `http://terra.local`) and
   the password you set when enabling **Local Portal**.

Home Assistant must be able to reach the station. A DHCP reservation is useful
if you configure the integration by IP address. For a manual install, copy
`custom_components/terra` into the `custom_components` directory next to
Home Assistant's `configuration.yaml`, then restart and follow steps 4–5.

## Sensors

| Portal endpoint | Sensors |
| --- | --- |
| Overview | Overall health, latest bird, detection timestamp |
| Hardware | Status, CPU temperature and usage, memory usage, uptime |
| Storage | Status, free space, used space |
| Audio | Status, left and right RMS levels (dBFS), clipping percentage |
| GPS | Fix status, satellite count, altitude, horizontal accuracy |
| Radio | Receiver status and valid frame counts for 2.4 GHz and 434 MHz |
| Network | Network status, internet reachability, Wi-Fi signal and link speed |

Every 30 seconds, the integration fetches the overview and polls each telemetry
endpoint once. The additional sensors appear under the device's diagnostics.
If an optional endpoint fails, only its sensors become unavailable. Missing
readings, such as a GPS sample without a fix, appear as unknown. The integration
does not expose GPS coordinates or Wi-Fi network names as entities.

The bird sensors are unknown when the overview has no recent detections; they
are not a complete detection history. The integration renews the portal session
when it expires and prompts for a new password if authentication fails.

**Network security:** On a plain HTTP portal, the password and session cookie
are sent without transport encryption. Use only a trusted LAN and do not
expose the portal to the internet. Home Assistant stores the portal password
in its config entry; protect your configuration and backups.

## Publishing

The manifest assumes the public repository will be `n00tz/terra`. If you
publish elsewhere, update `documentation`, `issue_tracker` and `codeowners`
in `custom_components/terra/manifest.json`. Make the GitHub repository public
and add a description and topics (for example `home-assistant` and `hacs`).
Publish a GitHub release matching the manifest version for HACS users to
select. Adding a custom repository does not make it part of HACS's default
catalog; that is a separate submission.
