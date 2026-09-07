# HA voice-control layer (小爱 → 美的空调)

Deployable overlay for the HA install on the CI mini
(`/Users/sharedmini/ha-config/` on `minici32g`). This is **not** a standalone
package — it mounts on top of an existing Home Assistant where a 巴法(bemfa) →
米家 → 小爱 voice chain is already working.

## The two control paths (read this first)

| Path | Handles | Route |
|---|---|---|
| **Native 小爱** | 开 / 关 / 调到 X 度 / 好热 / 好冷 (trained plan) | 小爱 → 米家 "巴法" 虚拟空调 → bemfa MQTT → HA `climate.midea_ac_*` entity → cloud |
| **HA automations** | 查询: 温度 / 湿度 / 状态 / 模式风速 / 室外 | 小爱 phrase → `sensor.xiaomi_lx06_51a0_conversation` → automation → shell_command → speak via `text.xiaomi_lx06_51a0_play_text` |

Native 小爱 **refuses queries** ("不支持查询设备"), which is why every query is
a HA automation that talks back through the play_text text entity. The query
automations must **never hijack control phrases** (see condition pitfalls below).

## Full chain

```
小爱音箱 ──▶ 米家 "巴法" 设备 ──bemfa MQTT──▶ HA climate.midea_ac_南卧/北卧
                                                    │  custom_components/midea_ac/climate.py
                                                    │  polls every 60s: shells out
                                                    ▼
                                              /config/midea/midea.py (HOME=/config)
                                                    │  Meiju cloud transparent-send
                                                    ▼
                                              美的空调 (南卧 / 北卧)
```

`climate.midea_ac_*` is a **climate** entity that talks to the cloud directly
through midea.py — it is the entity 米家/巴法 syncs to, so native 小爱 control
(which goes through 米家) lands on the same cloud path.

## Files

| File | Role |
|---|---|
| `custom_components/midea_ac/climate.py` | climate platform: one entity per room (`南卧`, `北卧`). Serializes every midea.py call behind a threading lock (two concurrent Meiju logins fail), polls at 60s. |
| `custom_components/midea_ac/__init__.py` | minimal DOMAIN setup. |
| `custom_components/midea_ac/manifest.json` | `midea_ac` 1.0.0, `cloud_polling`. |
| `midea-run.sh` | wrapper: `export HOME=/config` so midea.py finds `~/.midea-session`, then exec. |
| `midea-llm.py` | **dormant** DeepSeek intent-parser fallback (匹配不上时的兜底). Reads `/config/.deepseek-key`, calls the LLM, executes via midea.py, speaks. Currently not wired to any active trigger. |
| `automations.yaml` | the 6 voice automations (table below). |
| `configuration.yaml` | `shell_command` bridge, `input_text.voice_last_cmd` + `input_text.test_trigger`, and `climate: - platform: midea_ac`. |

## Voice automations

All trigger on `sensor.xiaomi_lx06_51a0_conversation` (every phrase 小爱 hears)
plus the `input_text.test_trigger` debug hook, and reply through
`text.xiaomi_lx06_51a0_play_text`.

| id | alias | Phrases that hit | Replies |
|---|---|---|---|
| `voice_ac_query` | 温度查询 | 几度 / 多少度 / 温度多少 (with room, but not 湿度/室外/状态/模式) | 当前室温 X 度，设定 Y 度 |
| `voice_ac_humidity` | 湿度查询 | 湿度多少 / 湿度几 / 现在湿度 | 当前湿度 N% (via `midea_humidity`) |
| `voice_ac_status` | 状态查询 | 状态 / 怎么样 / 看看 (room + 空调) | 开着/关着，模式，设定温度，风速，当前室温，湿度，室外温度 |
| `voice_ac_mode` | 模式风速查询 | 模式 / 风速 / 风量 | 现在是 X 模式，Y 度，风速 Z |
| `voice_ac_outdoor` | 室外温度查询 | 室外 | 室外 X 度 (via `midea_outdoor`) |
| `voice_ac_hybrid` | LLM 兜底 | (everything else) | **disabled** (`initial_state: false`) — leave it off |

### Condition pitfalls (all reproduced and fixed)

- **Mode lives in the entity STATE.** The bemfa climate entity's `hvac_mode`
  attribute is `None`; its state is the real mode (`dry`/`cool`/`heat`/
  `fan_only`/`auto`/`off`). On/off check = `states(e) != 'off'`; mode name = map
  `states(e)` directly. Value templates use single-line Jinja — YAML folded
  `>-` strings join lines with spaces and pollute spoken text.
- **`'调' in s` also matches `空调`.** Every phrase containing the word 空调 was
  silently excluded. Exclude adjust commands by keyword only:
  `调到 / 调高 / 调低 / 调至 / 调一下 / 调成`.
- **play_text self-clears immediately.** Verify speech by subscribing to WS
  `call_service` events and matching `domain=text, service=set_value` →
  `service_data.value`. The `service` field of a call_service event is the bare
  action name (`set_value`), not `text.set_value`.

## Test hook

`input_text.test_trigger` (调试触发) is a second trigger on every automation.
To test one phrase: set `input_text.test_trigger` to `reset`, then to the phrase.
Watch each automation's `last_triggered` (only updates when conditions **pass**)
or capture the reply via the WS call_service subscription.

`automation.reload` does **not** re-enable `initial_state: false` automations —
keep `voice_ac_hybrid` off.

## Deploy notes

- Copy `custom_components/midea_ac/`, `midea-run.sh`, `midea-llm.py` under
  `/config/`, and merge `configuration.yaml` / `automations.yaml` with the live
  ones. The component expects midea.py at `/config/midea/midea.py` with
  `~/.midea-session` (→ `/config/.midea-session`) holding Meiju creds.
- Third-party sync that must exist for native 小爱 control: 巴法云 MQTT device in
  米家, trained as an air conditioner. Not part of this repo.
