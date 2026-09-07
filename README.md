# midea-cli

Control Midea (美的美居 / Meiju) air conditioners from the command line, plus a
full Home Assistant layer that lets XiaoAi (小爱) speakers control them by voice.

Uses the Meiju cloud **transparent-send** API — no LAN device token needed, and
it works from anywhere with internet (control is relayed through the cloud, the
same way the official app does it remotely).

## Command-line usage

```sh
pip install -r requirements.txt
chmod +x midea.py
```

Requires Python 3.11+ and a **Meiju (Chinese cloud)** account.

```sh
midea.py login -a <account> -p <password>          # save creds to ~/.midea-session (chmod 600)
midea.py list                                       # list devices (id, name, online)
midea.py status [target]                            # power/mode/temp/fan/indoor+outdoor temp
midea.py on [target]                                # power on
midea.py off [target]                               # power off
midea.py temp <N> [target]                          # set temperature (implies power on)
midea.py mode <auto|cool|dry|heat|fan> [target]     # set mode (implies power on)
midea.py fan <auto|low|mid|high> [target]           # set fan speed (implies power on)
midea.py humidity [target]                          # show indoor humidity
```

`target` = device id, a substring of its name (e.g. `南`, `north`), or `all`
(default). Two rooms (南卧/北卧) is the expected deployment. Fan speed values are
Midea's percent scale: `102=auto, 20=low, 60=mid, 100=high`.

## Voice control architecture

The command line is the bottom layer of a 小爱 → 美的 chain:

```
小爱音箱
  │  (native, control only)
  ▼
米家 App 里的 "巴法" 虚拟空调 (bemfa→米家 sync)
  │  MQTT (巴法云)
  ▼
HA climate entity = climate.midea_ac_南卧 / 北卧   ── custom component `midea_ac`
  │  every poll/control shells out to /config/midea/midea.py (HOME=/config)
  ▼
midea.py ── Meiju cloud transparent-send ──▶ 美的空调 (南卧 / 北卧)
```

Key design points, learned the hard way:

- **控制 vs 查询分两条路。** 开 / 关 / 调到 X 度 / 好热 / 好冷 go through the
  native 小爱 → 巴法(米家) → HA climate entity path — the trained plan.
  查询 (温度/湿度/模式/状态/室外) goes through HA **automations** that speak
  via `text.xiaomi_lx06_51a0_play_text`, because native 小爱 refuses queries
  ("不支持查询设备").
- **The bemfa climate entity reports mode in its entity STATE** (`dry`/`cool`/
  `heat`/`fan_only`/`auto`/`off`), and `hvac_mode` **attribute is None**. Judge
  on/off with `states(e) != 'off'`, map the state to a Chinese mode name directly.
  Never read `hvac_mode` — it's None.
- **A bare `'调' in s` exclusion also matches `空调`** (空调 contains 调), silently
  killing every query phrase that contains the word 空调. Exclude adjust commands
  with the specific keywords only: `调到 / 调高 / 调低 / 调至 / 调一下 / 调成`.
- `text.xiaomi_lx06_51a0_play_text` self-clears right after speaking — verify
  speech by subscribing to WS `call_service` events (`domain=text, service=set_value`),
  not by polling the entity.
- Two concurrent cloud logins from one account (南卧 + 北卧 polling at the same
  instant) fail transiently → a module-level threading lock serializes every
  midea.py call.
- One cloud status round-trip = full login + query, so the climate entity polls
  at **60s** (`SCAN_INTERVAL`), not the default 30s.

## Repository layout

```
midea-cli/
├── midea.py            # enhanced CLI (status incl. indoor/outdoor, fan, humidity)
├── requirements.txt    # midea-local>=6.8.0, aiohttp
└── ha/                 # the Home Assistant side of the voice setup
    ├── README.md                     # full HA/voice wiring + automation table
    ├── configuration.yaml            # shell_command bridge + midea_ac climate + input_text
    ├── automations.yaml              # 6 voice query automations (温度/湿度/状态/模式/室外)
    ├── midea-run.sh                  # sets HOME=/config, runs midea.py in-container
    ├── midea-llm.py                  # dormant DeepSeek LLM intent fallback layer
    └── custom_components/midea_ac/   # climate.py + __init__.py + manifest.json
```

`ha/` is the deployable overlay for an existing HA install (`/Users/sharedmini/
ha-config/` on the CI mini), **not** a standalone package. See
[`ha/README.md`](ha/README.md) for the wiring and voice automation reference.
