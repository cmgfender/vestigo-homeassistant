# Vestigo for Home Assistant

Your games in [Home Assistant](https://www.home-assistant.io), from your [Vestigo](https://github.com/cmgfender/playtracker) server or the Vestigo iPhone app: what you are playing, your hours, trophies and releases, and automations that know when a game starts.

## Install

[![Open Vestigo in HACS](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=cmgfender&repository=vestigo-homeassistant&category=integration)

Vestigo is in the [HACS](https://hacs.xyz) store.

1. Press the button above, or open HACS and search for **Vestigo**.
2. Choose **Download**, then restart Home Assistant. It needs Home Assistant 2026.7 or later.

### With a Vestigo server

1. Go to **Settings › Devices & services**. A Vestigo on your network is often already there under **Discovered**. If not, choose **Add integration**, then **Vestigo**, and type its address, such as `http://192.168.1.10:7720`.
2. Home Assistant shows a code. Type it in Vestigo under **Settings › Home Assistant**, or follow the link next to the code.
3. Turn on **Let Home Assistant make changes** there if you want to start the timer, log play or change a status from Home Assistant.

A server older than this integration says so. Update it, or use the private link below, which works with Vestigo 1.1 too.

### With the iPhone app alone

Choose **Add integration**, **Vestigo**, then **A private link**. In Vestigo, open **Settings › Home Assistant** (in older versions **Report to other apps › Home Assistant**), paste the link, and turn it on. Use the link at home when your phone stays there, and the one from anywhere for a phone that leaves the house. The iPhone sends only while the app is open or iOS lets it refresh, and Home Assistant can change nothing.

## What you get

| Entity | What it says | Link |
| --- | --- | :-: |
| `media_player.vestigo_player` | The game, its cover and how long you have played. With the play timer: pause, go on, stop | ✓ |
| `binary_sensor.vestigo_playing` | On while a game is being played | ✓ |
| `sensor.vestigo_now_playing` | The game. "Nothing" when none is | ✓ |
| `sensor.vestigo_played_today`, `_in_the_last_7_days`, `_in_all` | Hours | ✓ |
| `sensor.vestigo_streak`, `sensor.vestigo_last_played` | Days in a row, and the last game | ✓ |
| `event.vestigo_session`, `event.vestigo_trophy`, `event.vestigo_news` | The latest start or end, trophy, and finished game, milestone or release | ✓ |
| `sensor.vestigo_time_left_in_this_game` | Hours to the end, once Vestigo can tell | |
| `sensor.vestigo_up_next`, `sensor.vestigo_next_release` | What to play, and what comes out next on your wishlist | |
| `sensor.vestigo_played_this_year`, `_finished_this_year`, `_trophies_in_the_last_7_days`, `_backlog` | Your year | |
| `binary_sensor.vestigo_streak_kept_today` | Whether you played today, so a reminder knows | |
| `binary_sensor.vestigo_accounts` | On when a linked account no longer syncs | |
| `event.vestigo_question` | A console was on, and Vestigo asks which game it was | |
| `calendar.vestigo_games` | Releases on your wishlist, and your sessions if you turn them on under **Configure** | |
| `button.vestigo_sync_now` | Sync every account | |

The last column marks what also works with a private link (trophies and news need a Vestigo newer than 1.1). There is one more sensor of hours for each platform, turned off at first.

With a server you also get:

- **Your history.** Every tracked day goes to Home Assistant's long-term statistics as `vestigo:hours_played`, also those from before you installed this.
- **Your captures** under **Media**, by game.
- **Repairs.** A sign-in that ended, or a question about a console, shows up under **Settings › Repairs**.

## Automations

### Ready-made

| | |
| --- | --- |
| Lights for a game, and back as they were after | [![Import](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Fcmgfender%2Fvestigo-homeassistant%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fvestigo%2Fgame_lights.yaml) |
| Flash for a trophy, or only for a rare one | [![Import](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Fcmgfender%2Fvestigo-homeassistant%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fvestigo%2Ftrophy_flash.yaml) |
| That's enough for today | [![Import](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Fcmgfender%2Fvestigo-homeassistant%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fvestigo%2Flong_enough.yaml) |
| Which game was that? Asked and answered on your phone | [![Import](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Fcmgfender%2Fvestigo-homeassistant%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fvestigo%2Fwhich_game.yaml) |

### Your own

Triggers: `vestigo.game_started`, `vestigo.session_ended`, `vestigo.trophy_unlocked`, `vestigo.game_finished`, `vestigo.milestone_reached`, `vestigo.game_released`, `vestigo.play_waiting`. Conditions: `vestigo.is_playing`, `vestigo.played_at_least`. All of them are in the automation editor under **Vestigo**.

```yaml
alias: Do not disturb during Hades
triggers:
  - trigger: vestigo.game_started
    options:
      game: hades
actions:
  - action: input_boolean.turn_on
    target:
      entity_id: input_boolean.quiet
```

`trigger.title`, `trigger.platform`, `trigger.cover` and more can be used in templates. A session that ended also has `trigger.minutes`, and `trigger.energy_kwh` when its console has a meter.

Actions: `vestigo.start_timer`, `pause_timer`, `resume_timer`, `stop_timer`, `discard_timer`, `log_play`, `update_game`, `answer_play`, `sync`, `find_game`. They need a server, and all but `find_game` and `sync` need **Let Home Assistant make changes**.

### Two people playing together

Look at the `players` attribute on `sensor.vestigo_now_playing` to see everyone playing. Each person has their own start and end event, even on the same game. Use `trigger.account_id` for a particular account, `trigger.player` for its display name when available, and `trigger.session_key` to match the start to the end. One shared console meter contributes its energy once, when the last player leaves that game.

Use **Queued** mode for automations that should run for every player. Home Assistant's default **Single** mode can skip a second trigger while the first action is running. For lights that should stay on until everyone stops, use `binary_sensor.vestigo_playing`. If a platform already shows the same game, Vestigo can omit the timer from the `players` list. The sensor's `timer_id` and the timer's own events still work. Assist counts each account once and leaves the timer out of the player count.

If you have several Vestigo libraries, use `{{ trigger.config_entry_id }}` for the action's `config_entry_id` alongside the timer ID. Account numbers belong to one library, so match players by both library and account. A private link can report a game but cannot control timers.

Older servers can show more than one player. Update the server for account names and reliable identification when the games and start times are identical.

### Protect a timer in a delayed action

Pause, resume, stop and discard use the timer shown when the action runs. If your automation waits before acting, pass `{{ trigger.timer_id }}` as **Timer ID** from the original timer start event. Only use this on a timer event. If you start a different timer during the wait, the old action will be refused. Update the server before using discard. An older server cannot safely discard a selected timer.

### By voice

In English: "How long did I play today?", "What am I playing?", "What game should I play?", "What game comes out next?", "Start the game timer for Hades", "Stop the game timer". Voice assistants that use a language model get the same as tools.

## A console no service reports

A Nintendo 64, a GameCube or a friend's PlayStation tells nobody what it plays. If it is on a smart plug, or is any other device in Home Assistant, choose **Add console** on the integration, pick the device, and for a power sensor say above how many watts it counts as on.

- When it was on and no linked account covers that console, Vestigo asks which game it was. Answer in a repair, on your phone, or in Vestigo. **It adds no hours until you do.**
- When a linked account does cover it, it adds nothing. It only makes Vestigo look right away, so the game shows up sooner.
- Add its energy meter and each session tells what it used, with a total in `sensor.vestigo_gaming_energy`.

## Dashboard

[dashboards/vestigo.yaml](dashboards/vestigo.yaml) is a page made of Home Assistant's own cards. The first lines say how to add it.

## Good to know

- **How quickly it notices a game:** the play timer shows up at once. For the rest, a server checks every few minutes, on the platforms that say what is being played. Nintendo doesn't.
- **A game ends without news too:** after 25 minutes without an update, it counts as over.
- **Privacy:** Vestigo and Home Assistant talk to each other and to nobody else. Games you hid in Vestigo are not named. The key opens only what this page describes, and you can end it in Vestigo under **Settings › Home Assistant**.

## When something is wrong

- **It asks to sign in again.** The key was ended in Vestigo. Follow the steps and type the new code.
- **Nothing arrives until some minutes later.** Vestigo can't reach Home Assistant, so Home Assistant asks instead. Check **Settings › System › Network** in Home Assistant: the address there must work from the server.
- **Vestigo is not discovered.** Discovery needs Vestigo's container on the host network. Type the address instead.
- **It moved.** Choose **Reconfigure** on the integration.
- **Anything else.** Choose **Download diagnostics** and add the file to [an issue](https://github.com/cmgfender/vestigo-homeassistant/issues). It has no names, addresses or keys in it.

## Remove

Delete the entry under **Settings › Devices & services › Vestigo**. For a Vestigo server, that also ends its key in Vestigo and removes its statistics. Removing a private link leaves a server's statistics alone. Then remove Vestigo in HACS and restart.
