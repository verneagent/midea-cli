#!/usr/bin/env python3
"""midea — control Midea (美的美居/Meiju) air conditioners via the Meiju cloud.

Cloud "transparent-send" control — no LAN token needed, works from anywhere
with internet. Credentials come from (in order): CLI flags, env
MIDEA_ACCOUNT/MIDEA_PASSWORD, or the session file ~/.midea-session
(written by `midea login`).

Commands:
  midea login -a <account> -p <password>   save credentials to ~/.midea-session
  midea list                               list devices (id, name, online)
  midea status [target]                    show power/mode/temp/fan/indoor/outdoor temp
  midea on     [target]                    power on
  midea off    [target]                    power off
  midea temp   <N> [target]                set temperature (implies power on)
  midea mode   <auto|cool|dry|heat|fan> [target]   set mode (implies power on)
  midea fan    <auto|low|mid|high> [target] set fan speed (implies power on)
  midea humidity [target]            show indoor humidity

target = device id, a substring of its name (e.g. 南, north), or "all"
         (default: all). Account must be a Meiju (Chinese cloud) account.
"""
import asyncio
import json
import os
import sys

import aiohttp

from midealocal.cloud import MeijuCloud
from midealocal.devices.ac.message import (
    MessageQuery,
    MessageGeneralSet,
    MessageACResponse,
    MessageHumidityQuery,
)

CLOUD = "美的美居"
SESSION_FILE = os.path.join(os.path.expanduser("~"), ".midea-session")
MODES = {"auto": 1, "cool": 2, "dry": 3, "heat": 4, "fan": 5}
MODE_NAMES = {v: k for k, v in MODES.items()}
# 风量: 102=自动, 20=低, 60=中, 100=高 (Midea 标准百分比刻度)
FAN_SPEEDS = {"auto": 102, "low": 20, "mid": 60, "high": 100}
FAN_NAMES = {v: k for k, v in FAN_SPEEDS.items()}


def _b2dec(b):
    return ",".join(str(x - 256 if x >= 128 else x) for x in b)


def _dec2b(s):
    return bytearray((int(x) & 0xFF) for x in s.split(","))


def load_creds(account=None, password=None):
    if account and password:
        return account, password
    account = account or os.environ.get("MIDEA_ACCOUNT")
    password = password or os.environ.get("MIDEA_PASSWORD")
    if account and password:
        return account, password
    if os.path.exists(SESSION_FILE):
        with open(SESSION_FILE) as f:
            s = json.load(f)
        return s.get("account"), s.get("password")
    raise SystemExit(
        "no credentials. run: midea login -a <account> -p <password> "
        "(or set MIDEA_ACCOUNT / MIDEA_PASSWORD)"
    )


def save_creds(account, password):
    with open(SESSION_FILE, "w") as f:
        json.dump({"account": account, "password": password}, f)
    os.chmod(SESSION_FILE, 0o600)


async def _transparent(cloud, appliance_id, frame):
    sec = cloud._security
    order = sec.aes_encrypt(_b2dec(frame).encode(), sec._aes_key, sec._aes_iv).hex().upper()
    data = cloud._make_general_data()
    data.update(
        {
            "applianceCode": str(appliance_id),
            "order": order,
            "timestamp": "true",
            "isFull": "false",
        }
    )
    # NOTE: the alias MUST keep its leading slash, else the gateway returns 40404.
    r = await cloud._api_request(endpoint="/v1/appliance/transparent/send", data=data)
    if not r or not r.get("reply"):
        raise RuntimeError("transparent/send failed: " + str(r))
    plain = sec.aes_decrypt(r["reply"], sec._aes_key, sec._aes_iv)
    return MessageACResponse(bytearray(_dec2b(plain)))


async def query(cloud, appliance_id):
    return await _transparent(cloud, appliance_id, MessageQuery(3).serialize())


async def do_set(cloud, appliance_id, **changes):
    cur = await query(cloud, appliance_id)
    s = MessageGeneralSet(3)
    s.power = cur.power
    s.mode = getattr(cur, "mode", 2) or 2
    s.target_temperature = getattr(cur, "target_temperature", 26.0) or 26.0
    s.fan_speed = getattr(cur, "fan_speed", 102) or 102
    for k, v in changes.items():
        setattr(s, k, v)
    return await _transparent(cloud, appliance_id, s.serialize())


def fmt(name, m):
    mode = MODE_NAMES.get(getattr(m, "mode", 0), str(getattr(m, "mode", "?")))
    state = "ON" if m.power else "OFF"
    fan = getattr(m, "fan_speed", None)
    fan_name = FAN_NAMES.get(fan, fan)
    indoor = getattr(m, "indoor_temperature", None)
    out = f"{name}: power={state} mode={mode} temp={m.target_temperature} fan={fan_name}"
    if indoor is not None:
        out += f" indoor={indoor}"
    outdoor = getattr(m, "outdoor_temperature", None)
    if outdoor is not None:
        out += f" outdoor={outdoor}"
    return out


async def get_devices(cloud):
    """Return list of (id, name, online) for all AC (0xAC) appliances."""
    out = []
    homes = await cloud.list_home() or {}
    for home_id in homes:
        apps = await cloud.list_appliances(home_id) or {}
        for aid, info in apps.items():
            out.append((aid, info.get("name") or str(aid), bool(info.get("online"))))
    return out


def resolve(devices, target):
    if target in (None, "all"):
        return [(aid, name) for aid, name, _ in devices]
    matches = []
    for aid, name, _ in devices:
        if target == str(aid) or target in name:
            matches.append((aid, name))
    if not matches:
        raise SystemExit(f"no device matches '{target}'. run: midea list")
    return matches


async def run(action, target, value, account, password):
    async with aiohttp.ClientSession() as sess:
        cloud = MeijuCloud(CLOUD, sess, account, password)
        if not await cloud.login():
            raise SystemExit("login failed — check account/password")
        devices = await get_devices(cloud)
        if action == "list":
            for aid, name, online in devices:
                print(f"{aid}  {name}  online={online}")
            return
        for aid, name in resolve(devices, target):
            if action == "status":
                m = await query(cloud, aid)
            elif action == "on":
                m = await do_set(cloud, aid, power=True)
            elif action == "off":
                m = await do_set(cloud, aid, power=False)
            elif action == "temp":
                m = await do_set(cloud, aid, power=True, target_temperature=float(value))
            elif action == "mode":
                if value not in MODES:
                    raise SystemExit(f"mode must be one of {', '.join(MODES)}")
                m = await do_set(cloud, aid, power=True, mode=MODES[value])
            elif action == "fan":
                if value not in FAN_SPEEDS:
                    raise SystemExit(f"fan must be one of {', '.join(FAN_SPEEDS)}")
                m = await do_set(cloud, aid, power=True, fan_speed=FAN_SPEEDS[value])
            elif action == "humidity":
                m = await _transparent(cloud, aid, MessageHumidityQuery(3).serialize())
                h = getattr(m, "indoor_humidity", None)
                if h is None:
                    raise SystemExit(f"{name}: no humidity data")
                print(f"{name}: indoor_humidity={h}")
                continue
            else:
                raise SystemExit(f"unknown action '{action}'")
            print(fmt(name, m))


def parse_flag(args, *names):
    for n in names:
        if n in args:
            i = args.index(n)
            val = args[i + 1]
            del args[i : i + 2]
            return val
    return None


def main():
    args = sys.argv[1:]
    if not args or args[0] in ("-h", "--help", "help"):
        print(__doc__)
        return
    account = parse_flag(args, "-a", "--account")
    password = parse_flag(args, "-p", "--password")
    action = args[0]
    rest = args[1:]
    if action == "login":
        acc, pwd = load_creds(account, password)
        save_creds(acc, pwd)
        print(f"saved credentials for {acc} to {SESSION_FILE}")
        return
    value = None
    target = None
    if action in ("temp", "mode", "fan"):
        if not rest:
            raise SystemExit(f"{action} needs a value")
        value = rest[0]
        target = rest[1] if len(rest) > 1 else None
    elif action in ("status", "on", "off", "list", "humidity"):
        target = rest[0] if rest else None
    else:
        raise SystemExit(f"unknown command '{action}'. run: midea --help")
    acc, pwd = load_creds(account, password)
    asyncio.run(run(action, target, value, acc, pwd))


if __name__ == "__main__":
    main()
