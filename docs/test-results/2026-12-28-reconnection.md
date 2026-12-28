# Returning after an outage

The first update after a restart could overwrite the time of the previous reading before ending a missing session. A game running for 30 minutes followed by eight offline hours produced a 510-minute end event for each person. The same fault affected late replies that arrived before the scheduled expiry callback. A meter moving from 10 to 100 kWh during the gap credited the game with all 90 kWh.

Keep the last confirmed time if the earlier report expired. Only missing sessions end. A player who is still present keeps their session. A paused timer retains its recorded duration. The meter cannot separate use during the outage, so no energy is attributed to that expired session. This does not rewrite old events or Vestigo playtime.

## Local checks

- Of 216 scenarios, 128 initially failed. All 216 passed after the change. They cover one, two or five players, a returning player, gaps from five minutes to eight hours, both sides of the expiry boundary, restart or delayed callback, and no timer, running timer or paused timer.
- Of 12 meter checks, eight failed before and all passed afterward. One to four players shared a plug. A timely stop counted half a kWh once. A timeout and an expired first reply added no energy.
- The existing 720 player and timer sequences, 216 routing cases, 51 session and action cases, 47 upgrade and speech cases, nine library cases and nine server round trips passed again. Counts overlap.
- These local checks used the integration methods with simulated Home Assistant services. The full integration suite uses Python 3.14 in CI. The existing 60-minute test now includes a heartbeat before expiry. The new outage tests deliberately omit that heartbeat.

No real libraries, meters or household devices were involved.
