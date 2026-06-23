# midea-cli

Control Midea (美的美居 / Meiju) air conditioners from the command line.

Uses the Meiju cloud **transparent-send** API — no LAN device token needed, and
it works from anywhere with internet (control is relayed through the cloud, the
same way the official app does it remotely).

## Install

```sh
pip install -r requirements.txt
chmod +x midea.py
```

Requires Python 3.11+ and a **Meiju (Chinese cloud)** account.

## Credentials

Provide them any of these ways (checked in order):

1. flags: `midea.py <cmd> -a <account> -p <password>`
2. env: `MIDEA_ACCOUNT` / `MIDEA_PASSWORD`
3. session file `~/.midea-session` (chmod 600), written by `login`:

```sh
./midea.py login -a 139xxxxxxxx -p 'your-password'
```

The session file is the only place the password is stored, locally, on the
machine you run this on. Nothing secret lives in this repo.

## Usage

```sh
./midea.py list                  # list devices: id, name, online
./midea.py status                # status of all ACs
./midea.py status 南             # status of devices whose name contains 南
./midea.py on 北卧               # power on
./midea.py off all               # power off everything
./midea.py temp 25 南卧          # set 25°C (powers on)
./midea.py mode cool 北卧        # set cool mode (powers on)
```

`target` (optional, default `all`) is a device **id**, a **substring of its
name**, or `all`.

## How it works

The control command is the standard 0xAA Midea appliance frame (built via the
[`midea-local`](https://github.com/midealocal/midea-local) message classes),
encoded and POSTed to the Meiju gateway:

```
POST https://mp-prod.smartmidea.net/mas/v5/app/proxy?alias=/v1/appliance/transparent/send
body: { applianceCode, order, timestamp, isFull }
```

- `order` = uppercase hex of AES-CBC(PKCS7) of `bytesToDecString(frame)`, where
  `bytesToDecString` joins each byte as a **signed** decimal (`0xAA → "-86"`),
  encrypted with the dynamic data key/iv set at login.
- The alias **must keep its leading slash** (`/v1/...`) or the gateway returns
  `40404 访问地址不存在`.
- The device's reply is AES-decrypted back into an appliance response frame and
  parsed for power/mode/temperature/fan.

Currently supports AC (device type `0xAC`).
