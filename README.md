# EcoNet Recovery for iPhone (iSH)

An experimental, unofficial recovery utility for **your own legacy Rheem EcoNet water heater and account** when the official app cannot complete setup. It runs entirely on your iPhone in [iSH](https://ish.app/), so no PC, Mac, Android phone, jailbreak, or Python coding experience is needed.

## Scope and limitations

The original manual process successfully connected a legacy Marvell Wi-Fi module (RH-WIFI-02-01-05) to the EcoNet cloud. The cloud returned `connected: true` after activation. This combined script follows that process, but has not been end-to-end tested on other heaters or with a fresh iSH installation. A successful cloud check is not itself proof the product appears in the official app; verify the dashboard afterward.

- Only legacy Marvell Wi-Fi modules with a known firmware below the cloud's legacy cutoff are supported. Newer BLE devices and other firmware are out of scope.
- This is not affiliated with or endorsed by Rheem. It depends on an undocumented cloud API and may stop working without notice. Check applicable service terms before use.
- Account registration changes cloud state. An unsuccessful attempt could leave a provisional record. **Do not repeatedly create or delete cloud records.**
- The script does not operate the water heater or change temperatures, modes, schedules, or safety settings.
- Credentials are prompted for locally, not included in the repository and not printed. Cloud requests use certificate-verified HTTPS. The legacy module uses local HTTP; use only your own trusted network and verified module. The script does not collect analytics or send credentials to the repository author.

## Step 1 — Get ready

1. Install the free **iSH Shell** app from the iPhone App Store.
2. Open iSH while connected to your ordinary home Wi-Fi (with internet access).
3. Have your EcoNet email/password, 2.4 GHz Wi-Fi name/password, heater MAC address, and Wi-Fi firmware version ready. You will need to look up the heater's LAN IP in your router app after it connects.
4. If the heater is already visible and online in EcoNet, **stop**; there is no need to register it again.

## Step 2 — One copy-and-paste command

Paste the following entire command into iSH. It installs Python and the download tools, downloads the recovery script from this repository over HTTPS, installs Python dependencies in a private directory, and starts the guided Wi-Fi and account recovery flow.

```sh
apk update && apk add python3 py3-pip ca-certificates curl && curl -fsSL https://raw.githubusercontent.com/shenoyvvarun/econet-recovery/main/econet_recover.py -o ~/econet_recover.py && python3 ~/econet_recover.py --wifi
```

Review [the source](econet_recover.py) before running it. The command does not include anyone's password or activation key.

The first installation may take several minutes, especially on iSH. If `apk update` fails with a DNS/repository error, resolve iSH's package-repository connectivity first using [iSH's documentation](https://github.com/ish-app/ish/wiki); do not disable certificate checks. If you already have Python, pip, curl and CA certificates, skip the `apk` portion:

```sh
curl -fsSL https://raw.githubusercontent.com/shenoyvvarun/econet-recovery/main/econet_recover.py -o ~/econet_recover.py && python3 ~/econet_recover.py --wifi
```

## Step 3 — Follow the prompts

1. When instructed, put the heater in **Ready to Connect** mode.
2. In iPhone Settings → Wi-Fi, join the heater's temporary EcoNet setup network. Return to iSH and press Enter.
3. Confirm the detected MAC matches your heater's MAC (from its label or setup network name). Enter your home network name exactly as shown in your router and its password.
4. Wait for the temporary setup network to disappear. This may indicate the module has joined your home Wi-Fi. **Do not reset the heater or re-enter pairing mode.**
5. Reconnect your iPhone to your ordinary home Wi-Fi. Open your router's device list (e.g. eero) and find the heater by MAC. Enter its private IPv4 address in iSH.
6. Enter the Wi-Fi firmware shown by your heater when requested. The script verifies Marvell hardware and that the firmware is below the legacy cutoff.
7. Enter your EcoNet email and password when prompted. Select your location if you have more than one.
8. Read and confirm the prompt to create one provisional registration record and activate your verified heater. The script polls the cloud for up to roughly two minutes.
9. If you see **CLOUD CONNECTION SUCCESSFUL**, force-close and reopen EcoNet and check if the heater shows up in your account. Do not re-run registration after this message.

If the heater is already joined to your home Wi-Fi but is missing from your EcoNet account, skip the temporary setup-network step by running:

```sh
python3 ~/econet_recover.py
```

For read-only local diagnostics without modifying the heater or creating any registration:

```sh
python3 ~/econet_recover.py --diagnose
```

## Troubleshooting

| Symptom | What to do |
|---|---|
| Cannot reach the module | Confirm iSH has local-network permission, the iPhone is on the appropriate network, and the IP matches the heater in your router. |
| Home Wi-Fi not found | Confirm the exact SSID and compatible 2.4 GHz coverage. |
| Setup Wi-Fi disappears | Switch back to home Wi-Fi and check the router for a new DHCP lease; do not immediately reset the heater. |
| Cloud login fails | Confirm the account works in the official app. Do not disable TLS or share passwords. |
| Firmware unsupported | Stop; use the official app or Rheem support. |
| Local activation response is non-JSON | The legacy module may return an unexpected local body. Wait for the independent cloud status check. |
| Cloud connection not confirmed | Do not create a second provisional record. The tool retains the existing registration for an explicitly confirmed resume. |
| Previous registration is unresolved | Do not delete the local state file merely to retry; contact Rheem to check whether a provisional cloud record exists. |
| Cloud true, equipment missing | Cloud transport is working, but the equipment association may still be incomplete. Reopen the app and contact Rheem if it remains missing. |

## Implementation notes

- Uses the publicly available `pyeconet==0.3.3` Python package with the ordinary authenticated client. No vendor key values or personal account information are checked into this project.
- On Python 3.9, a compatibility patch postpones evaluation of a type annotation in the isolated installed package. Dependencies use a private `~/.econet-recovery/runtime` directory; the system Python library is left unchanged.
- The verified workflow uses the module's local Wi-Fi scan, Wi-Fi configuration, and legacy activation interfaces, then independently checks the cloud connection.
- A per-MAC record in `~/.econet-recovery/` prevents an ambiguous creation request from being repeated. The directory is mode 0700 and files are mode 0600. The provisional record may contain a one-time activation key; do not upload that directory or share its contents. The activation key is removed from the state record after confirmed cloud connection.
- Source syntax and offline safeguards have been tested. Do not consider this a certified or production-tested recovery utility.

**If setup fails, don't keep resetting the appliance or generating new cloud records.** Keep the private recovery state and report only non-secret status messages.
