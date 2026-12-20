# Home Assistant HEAVN One

Custom [Home Assistant](https://www.home-assistant.io) integration for the
[HEAVN One](https://heavn-lights.com) smart lamp, connected directly over
Bluetooth Low Energy (Nordic UART service). Installable via the built-in
marketplace as a custom repository.

> **Experimental** — the BLE protocol is reverse-engineered; some entity
> behaviors are best-guess and need verification on real hardware (see
> [Known limitations](#known-limitations)).

## Requirements

- Home Assistant **2026.9.0** or newer (uses `probatio`, which replaced
  `voluptuous` in HA 2026.9)
- A working Bluetooth adapter (or ESPHome Bluetooth proxy) in range of the lamp
- HEAVN One lamp powered on

## Installation

1. Open the marketplace, choose **Custom repositories** (⋮ menu), add this
   repository URL, type *Integration*.
2. Install **HEAVN One** and restart Home Assistant.
3. The lamp should be discovered automatically (Settings → Devices & Services
   → Discovered). If not, add the integration manually and pick the lamp from
   the device list.

Discovery matches advertisements for the NUS service UUID
`6e400001-b5a3-f393-e0a9-e50e24dcca9e`, service data on the same UUID, or a
`HEAVN*` local name.

## Features

The integration keeps a persistent BLE connection to the lamp and reconnects
automatically on disconnect. Metrics are polled every 10 seconds; lamp-side
notifications update entities live.

### Lights — per zone

The lamp has three independently controllable zones, each with **brightness**
and **color temperature** (tunable white — the lamp has no RGB):

| Entity | Zone |
|---|---|
| `light.*_up` | Up |
| `light.*_bio` | Bio (middle, visual comfort) |
| `light.*_down` | Down |

### Buttons

Simulate a physical button press on the lamp: **Power**, **Coffee**, **Relax**,
**Left**, **Right**, **Bio**, plus **Sync clock** — pushes Home Assistant's
current UTC time, timezone offset and date into the lamp's clock and sun cycle.

### Sensors

- Temperature, humidity, pressure, CO₂, CO₂ accuracy (diagnostic), illuminance
- Motion (PIR) — binary sensor
- Sun dawn / dusk times, lamp clock (UTC)
- Light on-time, powered on-time (diagnostic)
- Loaded preset, coffee/relax activity steps

### Switches

- **Manual mode** — lamp uses manual light settings instead of the sun cycle
- **Air quality LED** (config) — CO₂ indicator LED on the lamp
- **Gesture sensors** (config)
- **Bluetooth auto-off** (config)
- **Coworking mode** (config)
- **Presence detection** (config) — auto-off when nobody is present

### Number

- **UTC offset** (config) — lamp timezone offset, −12…+14 h

## Known limitations

- Protocol values that are guessed rather than confirmed:
  - Color temperature is a 0–100 value mapped to 2700–6500 K
    (`MIN/MAX_COLOR_TEMP_KELVIN` in `light.py`)
  - `^d` zone-state responses, `gL`/`gP` on-time formats, presence set format
  - `$P` frames may be either motion events or preset-load echoes
- Enable debug logging to see raw protocol frames:
  ```yaml
  # configuration.yaml
  logger:
    logs:
      custom_components.ha_heavn_one: debug
      heavn: debug
  ```

## Development

```
custom_components/ha_heavn_one/
├── heavn/handler.py   # BLE protocol: command builders + response parsers
├── heavn/models.py    # persistent connection, send queue, callbacks
├── light.py           # zone lights (brightness + color temp)
├── sensor.py          # metrics + info sensors
├── binary_sensor.py   # motion
├── switch.py          # config toggles
├── number.py          # UTC offset
├── button.py          # physical-button simulation + clock sync
└── config_flow.py     # bluetooth discovery + user step
```

Brand assets for the [home-assistant/brands](https://github.com/home-assistant/brands)
repository are in `brand/` (copy to `custom_integrations/ha_heavn_one/` there).
