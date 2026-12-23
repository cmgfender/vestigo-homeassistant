# Vestigo for Home Assistant

See what you are playing and your hours in [Home Assistant](https://www.home-assistant.io), sent by your [Vestigo](https://github.com/cmgfender/playtracker) server or the Vestigo iPhone app.

## Install

[![Open Vestigo in HACS](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=cmgfender&repository=vestigo-homeassistant&category=integration)

1. Press the button above. Or in HACS, open the menu, choose **Custom repositories**, and add `https://github.com/cmgfender/vestigo-homeassistant` as an **Integration**.
2. Install **Vestigo** and restart Home Assistant.
3. Go to **Settings › Devices & services › Add integration** and choose **Vestigo**. It shows a private link.
4. In Vestigo, open **Settings › Report to other apps › Home Assistant**, paste the link, and turn it on.

Use the link at home when Vestigo runs in the same network. Use the one from anywhere for an iPhone that leaves the house. To see the links again, choose **Reconfigure** on the integration.

## What you get

| Entity | What it says |
| --- | --- |
| `binary_sensor.vestigo_playing` | On while a game is being played |
| `sensor.vestigo_now_playing` | The game, with its cover, platform and start time. "Nothing" when none is |
| `sensor.vestigo_played_today` | Hours today |
| `sensor.vestigo_played_in_the_last_7_days` | Hours in the last 7 days |
| `sensor.vestigo_played_in_all` | All your hours |
| `sensor.vestigo_streak` | Days in a row |
| `sensor.vestigo_last_played` | The last game you played |

### An automation

```yaml
alias: Dim the lights when a game starts
triggers:
  - trigger: state
    entity_id: binary_sensor.vestigo_playing
    to: "on"
actions:
  - action: light.turn_on
    target:
      area_id: living_room
    data:
      brightness_pct: 30
```

## Good to know

- **How quickly it notices a game:** a Vestigo server checks what you are playing every few minutes, on the platforms that say so. The iPhone sends only while the app is open or iOS lets it refresh.
- **A game ends without news too:** after 25 minutes without an update, it counts as over.
- **One sender per link:** use a server or an iPhone, not both. The last one to send wins.
- **Privacy:** Vestigo sends straight to your Home Assistant and nowhere else. Games you hid in Vestigo are not named. Anyone who has the link can send to these sensors, so keep it private.
