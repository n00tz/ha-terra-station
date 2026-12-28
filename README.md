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

| Sensor | What it reports |
| --- | --- |
| Health | The station's overall status as reported by its portal |
| Latest bird | Name of the most recent detection shown by the overview |
| Latest bird detected at | Timestamp of that detection |

The integration fetches one overview every 30 seconds. The bird sensors are
unknown when the overview has no recent detections; they are not a complete
detection history. The integration renews the portal session when it expires
and prompts for a new password if authentication fails.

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
