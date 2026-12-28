# Daily play graphs after a correction

A player moved an hour from May 1 to May 2. Home Assistant kept both days on the graph. Deleting the last session left the old graph in place. If the recorder rejected a submission, the integration could also skip the retry.

Keep the first date submitted for each entry across restarts. A full response now replaces those days, including zeroes for days that lost their play. An empty list clears known history. Reject malformed rows and duplicate dates together. Do not queue future dates. Remember a reading only after the recorder accepts the submission.

- On the parent, 22 of 26 simulated cases failed. All 26 passed after the change, both alone and with the reconnect changes. The cases covered edits, restarts, empty history, invalid dates, duplicate rows, bad minutes and retrying an unavailable recorder.
- A second run compared daily and cumulative values after 1,000 randomized edits over 62 days. All 62,000 comparisons passed across 142 restarts, 91 malformed responses and 77 retries.
- With the reconnect changes included, the shared session checks also passed, including 720 timer and player sequences, 216 disconnect scenarios and 12 power meter cases. These runs used simulated services, no household data.
- Run `python -m pytest tests/test_server.py -k history` for the recorder and correction tests in the integration environment.

The earliest known date starts with the first successful submission on this version. Dates that vanished before the first update cannot be inferred from the current server response. Submission here means that the recorder accepted the request. A later failure inside the recorder is outside this check.
