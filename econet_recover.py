#!/usr/bin/env python3
"""Experimental, owner-authorized recovery of legacy EcoNet Wi-Fi modules."""
from __future__ import annotations

import argparse
import asyncio
import getpass
import ipaddress
import json
import logging
import os
from pathlib import Path
import re
import subprocess
import sys
import warnings

ROOT = Path.home() / ".econet-recovery"
AP = "http://192.168.10.1"

class RecoveryError(Exception):
    pass

def require(condition, message):
    if not condition:
        raise RecoveryError(message)

def consent(prompt):
    require(input(prompt + " [y/N] ").strip().lower() == "y", "Cancelled.")

def hidden(prompt):
    require(sys.stdin.isatty(), "Run the script in an interactive iSH terminal.")
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        return getpass.getpass(prompt)

def mac_id(value):
    value = re.sub(r"[:-]", "", str(value)).upper()
    require(bool(re.fullmatch(r"[0-9A-F]{12}", value)), "Invalid MAC address.")
    return value

def private_ip(value):
    try:
        addr = ipaddress.IPv4Address(value)
    except ValueError:
        raise RecoveryError("Enter a valid IPv4 address from your router.")
    require(any(addr in ipaddress.IPv4Network(net) for net in
                ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")),
            "Only a private home-network IPv4 address is accepted.")
    return str(addr)

def version(value):
    match = re.fullmatch(r"RH-(?:WIFI|WF)-(\d+)-(\d+)-(\d+)", str(value).upper())
    require(match is not None, "A known RH-WIFI firmware version is required.")
    return tuple(map(int, match.groups()))

def walk_strings(value):
    if isinstance(value, dict):
        for v in value.values():
            yield from walk_strings(v)
    elif isinstance(value, list):
        for v in value:
            yield from walk_strings(v)
    elif isinstance(value, str):
        yield value

def contains_mac(obj, target):
    return any(re.sub(r"[:-]", "", v).upper() == target for v in walk_strings(obj))

def save_new(path, value):
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(value, f)
        f.flush()
        os.fsync(f.fileno())

def save_state(path, value):
    tmp = path.with_suffix(".tmp")
    save_new(tmp, value)
    os.replace(tmp, path)

def setup_runtime():
    # Install into an isolated per-tool directory, not the system Python.
    require(sys.version_info >= (3, 9), "Python 3.9 or newer is required.")
    ROOT.mkdir(mode=0o700, exist_ok=True)
    os.chmod(ROOT, 0o700)
    runtime = ROOT / "runtime"
    complete = runtime / ".ready"
    if not complete.exists():
        print("Installing pyeconet and dependencies (may take several minutes)...")
        runtime.mkdir(mode=0o700, exist_ok=True)
        env = dict(os.environ, AIOHTTP_NO_EXTENSIONS="1", YARL_NO_EXTENSIONS="1",
                   MULTIDICT_NO_EXTENSIONS="1", FROZENLIST_NO_EXTENSIONS="1")
        subprocess.check_call([sys.executable, "-m", "pip", "install", "--upgrade",
                               "--target", str(runtime), "pyeconet==0.3.3", "certifi"],
                              env=env)
        # v0.3.3 evaluates a Python 3.10 type annotation under Python 3.9.
        if sys.version_info[:2] == (3, 9):
            file = runtime / "pyeconet" / "equipment" / "thermostat.py"
            source = file.read_text()
            if "from __future__ import annotations" not in source:
                file.write_text("from __future__ import annotations\n" + source)
        complete.touch()
    sys.path.insert(0, str(runtime))
    import certifi
    os.environ["SSL_CERT_FILE"] = certifi.where()

async def request(session, method, url, **kwargs):
    async with session.request(method, url, allow_redirects=False, **kwargs) as response:
        body = await response.read()
        try:
            data = json.loads(body)
        except (ValueError, UnicodeError):
            data = None
        return response.status, data

async def get_module(session, base, expected=None):
    status, data = await request(session, "GET", base + "/sys")
    require(status == 200 and isinstance(data, dict), "No valid module response at /sys.")
    require("marvell" in (data.get("prov") or {}).get("types", []),
            "Only legacy Marvell Wi-Fi modules are supported by this tool.")
    station = (data.get("connection") or {}).get("station") or {}
    mac = mac_id(station.get("mac_addr"))
    if expected:
        require(mac == expected, "MAC address differs from your confirmed heater. Stopping.")
    return data, station, mac

async def connect_wifi(session):
    import aiohttp
    print("\nPut your heater in Ready to Connect mode. In iPhone Settings > Wi-Fi, join its EcoNet setup network.")
    input("Return to iSH and press Enter. ")
    info, station, mac = await get_module(session, AP)
    print("Module MAC:", mac)
    require(mac_id(input("Confirm MAC using heater label or EcoNet Wi-Fi name: ").strip()) == mac,
            "MAC mismatch. Stopping.")
    consent("This is my own heater and I want to configure its Wi-Fi")
    code, data = await request(session, "GET", AP + "/sys/scan")
    require(code == 200 and isinstance(data, dict), "Network scan failed.")
    networks = data.get("networks", [])
    ssid = input("Your home Wi-Fi network name (SSID, case-sensitive): ").strip()
    matches = [n for n in networks if isinstance(n, list) and len(n) >= 5 and n[0] == ssid]
    require(matches, "Your Wi-Fi network was not found. Confirm 2.4 GHz coverage.")
    best = max(matches, key=lambda n: int(n[4]))
    password = hidden("Home Wi-Fi password (hidden): ")
    require(password, "A Wi-Fi password is required for this tested workflow.")
    try:
        code, data = await request(session, "POST", AP + "/sys/network",
                                   json={"ssid": ssid, "key": password, "security": int(best[2])})
        print("Wi-Fi provisioning HTTP:", code)
        require(200 <= code < 300, "Module rejected Wi-Fi configuration.")
        if isinstance(data, dict):
            print("Module response code:", data.get("success"))
    except (asyncio.TimeoutError, OSError, aiohttp.ClientError) as exc:
        print("Setup network may have disconnected:", type(exc).__name__)
    finally:
        del password
    print("Wait for the setup network to disappear. Do NOT reset or re-enter pairing mode.")
    print("Reconnect your iPhone to the home network and find the heater's LAN IP in your router app.")
    input("Press Enter when ready. ")
    return mac, info.get("uuid")

async def verify_cloud(session, base, headers, reg, mac):
    import aiohttp
    payload = {"device_name": reg["name"], "mac_address": mac,
               "is_legacy_wifi": True, "sil": []}
    for attempt in range(1, 13):
        await asyncio.sleep(10)
        try:
            code, data = await request(session, "POST", base + "/getConnectedDevices",
                                       headers=headers, json=payload)
        except (OSError, asyncio.TimeoutError, aiohttp.ClientError):
            print("Cloud check timed out; continuing.")
            continue
        result = (data.get("results") or {}) if isinstance(data, dict) else {}
        if not isinstance(result, dict):
            result = {}
        connected = result.get("connected")
        print("Cloud check", attempt, "HTTP", code, "connected:", connected)
        if code == 200 and connected is True:
            return True
    return False

async def main(args):
    import aiohttp
    import pyeconet.api as lib
    from pyeconet import EcoNetApiInterface
    logging.disable(logging.CRITICAL)
    print("Experimental legacy EcoNet recovery. Use only on your own equipment and account.")
    print("No raw credentials or activation keys are printed. Cloud calls use HTTPS.")
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=30), trust_env=False) as session:
        if args.wifi:
            expected, uuid = await connect_wifi(session)
        else:
            expected = mac_id(input("Heater MAC from its label or router: ").strip())
            uuid = None
        base = "http://" + private_ip(input("Heater LAN IP from your router: ").strip())
        info, station, mac = await get_module(session, base, expected)
        require(not uuid or uuid == info.get("uuid"), "Device UUID changed. Stopping.")
        require(station.get("configured") == 1 and station.get("status") == 2,
                "The heater is not connected to home Wi-Fi.")
        print("Verified heater on home Wi-Fi.")
        if args.diagnose:
            print("Signal:", station.get("rssi"), "Connection status:", station.get("status"))
            return
        require(not (Path.home() / "econet_registration.json").exists(),
                "An earlier one-off registration file exists. Do not create another cloud record; finish that earlier recovery first.")
        software = (info.get("connection") or {}).get("sys-ver") or input(
            "Heater Wi-Fi firmware (RH-WIFI-xx-xx-xx; see heater settings): ").strip()
        actual = version(software)
        email = input("EcoNet email: ").strip()
        password = hidden("EcoNet password (hidden): ")
        try:
            api = await asyncio.wait_for(EcoNetApiInterface.login(email, password), 45)
        finally:
            del password
        locations = await asyncio.wait_for(api._get_location(), 45)
        require(isinstance(locations, list) and locations, "No account locations returned.")
        if len(locations) == 1:
            loc = locations[0]
        else:
            for i, item in enumerate(locations, 1):
                print(i, item.get("name") or item.get("location_name") or "Location")
            choice = input("Choose location number: ").strip()
            require(choice.isdigit() and 1 <= int(choice) <= len(locations), "Invalid location.")
            loc = locations[int(choice)-1]
        require(bool(loc.get("location_id")), "Location ID unavailable.")
        require(not any(contains_mac(item, mac) for item in locations),
                "This MAC is already in your account data; no new record will be created.")
        headers = dict(lib.HEADERS)
        headers["ClearBlade-UserToken"] = api.user_token
        cloud = api._rest_url.rstrip("/") + "/code/" + lib.CLEAR_BLADE_SYSTEM_KEY
        require(cloud.startswith("https://"), "Cloud HTTPS required.")
        secret = next((v for k, v in headers.items()
                       if k.lower() == "clearblade-systemsecret"), None)
        secret = secret or getattr(lib, "CLEAR_BLADE_SYSTEM_SECRET", None)
        require(bool(secret), "Required client configuration unavailable.")
        code, data = await request(session, "POST", cloud + "/provisioningConfig",
                                   headers=headers, json={"provisioning_type": "WIFI",
                                                          "software_version": software})
        require(code == 200 and isinstance(data, dict) and data.get("success") is True,
                "Could not obtain cloud provisioning configuration.")
        config = data["results"]
        require(actual < version(config.get("legacy_domain_cutoff_version")),
                "This firmware is not below the legacy cutoff. No registration attempted.")
        legacy = config.get("legacy_domain") or {}
        needed = ("auth_url", "cloud_url", "auth_port", "cloud_port")
        require(all(legacy.get(k) for k in needed), "Incomplete legacy cloud configuration.")
        require(all(isinstance(legacy[p], int) and 1 <= legacy[p] <= 65535
                    for p in ("auth_port", "cloud_port")), "Invalid cloud port.")
        path = ROOT / ("registration-" + mac + ".json")
        if path.exists():
            state = json.loads(path.read_text())
            require(state.get("location_id") == loc["location_id"],
                    "Saved registration belongs to a different location.")
            require(state.get("phase") in ("created", "activated"),
                    "A previous registration attempt is unresolved. Do not retry or delete it blindly.")
            reg = state["record"]
            require(reg.get("location_id") == loc["location_id"], "Saved record location mismatch.")
            require(state["phase"] != "activated",
                    "Cloud connection was already confirmed. Reopen the EcoNet app.")
            consent("Resume this device's existing registration without creating a duplicate")
        else:
            consent("Create ONE cloud device record under the selected location and activate this heater")
            state = {"phase": "requested", "location_id": loc["location_id"]}
            save_new(path, state)  # A failed/ambiguous POST must not be silently retried.
            code, data = await request(session, "POST", cloud + "/createNewDevice",
                                       headers=headers, json={"location_id": loc["location_id"]})
            print("Cloud registration HTTP:", code)
            require(code == 200 and isinstance(data, dict) and data.get("success") is True,
                    "Registration not confirmed. A local attempt marker was kept; do not retry.")
            reg = data.get("results") or {}
            require(all(reg.get(k) for k in ("name", "active_key", "location_id")),
                    "Activation fields missing. Do not create another record.")
            state.update(phase="created", record=reg)
            save_state(path, state)
            require(reg["location_id"] == loc["location_id"], "Registration location mismatch.")
            print("Cloud record created.")
        # Re-check the physical module immediately before writing. Never follow redirects.
        _, station, _ = await get_module(session, base, mac)
        require(station.get("status") == 2, "Module disconnected before activation.")
        payload = {
            "SYSTEM-KEY": lib.CLEAR_BLADE_SYSTEM_KEY, "SYSTEM-SECRET": secret,
            "ACTIVE-KEY": reg["active_key"], "DEVICE-NAME": reg["name"],
            "IDENTITY": reg["location_id"], "AUTH_URL": legacy["auth_url"],
            "CLOUDURL": legacy["cloud_url"], "SAUTHPOR": legacy["auth_port"],
            "SCLODPOR": legacy["cloud_port"],
        }
        print("Sending activation to verified local module...")
        try:
            code, data = await request(session, "POST", base + "/cred", json=payload)
            print("Activation HTTP:", code)
            print("Activation response:", data.get("success") if isinstance(data, dict)
                  else "non-JSON; verifying with cloud")
        except (OSError, asyncio.TimeoutError, aiohttp.ClientError) as exc:
            print("Local response unavailable:", type(exc).__name__, "- verifying with cloud")
        if await verify_cloud(session, cloud, headers, reg, station["mac_addr"]):
            state.update(phase="activated")
            # Retain a non-secret marker instead of the one-time activation key.
            state["record"] = {"name": reg["name"], "location_id": reg["location_id"]}
            save_state(path, state)
            print("CLOUD CONNECTION SUCCESSFUL. Force-close and reopen EcoNet to check your equipment.")
        else:
            print("Cloud connection not confirmed. Existing registration saved; do not create another.")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wifi", action="store_true", help="First provision Wi-Fi via the heater's setup network.")
    parser.add_argument("--diagnose", action="store_true", help="Local status only; no cloud registration.")
    args = parser.parse_args()
    if args.wifi and args.diagnose:
        parser.error("--diagnose is read-only and cannot be used with --wifi")
    try:
        setup_runtime()
        asyncio.run(main(args))
    except (RecoveryError, KeyboardInterrupt) as exc:
        print("Stopped:", str(exc) or "cancelled")
        sys.exit(1)
    except Exception as exc:
        # Exception messages from third-party clients can contain sensitive request data.
        print("Stopped:", type(exc).__name__, "- check connectivity; do not blindly retry registration.")
        sys.exit(1)
