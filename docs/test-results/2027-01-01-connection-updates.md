# Home Assistant connection updates

January 1, with the server 1.3.3 review. Tested the integration at 26919f7.

| Scenario | Before | After |
| --- | --- | --- |
| Two pushes finish in reverse order | Earlier timer overwrites the newer timer | The most recent valid push wins |
| A push finishes reading after unload | Publishes its state and returns 200 | No state change and a 410 response |
| 50 simultaneous refreshes during a slow response | 50 requests in flight | One in flight and one follow-up |

Local checks used the hub with synthetic Home Assistant callbacks, an asynchronous test client and an isolated event loop. All eight burst sizes from 1 through 500, 19 delivery orders, cancellation recovery and the disconnect checks passed. Added three integration regressions for the Home Assistant test environment. The local harness does not start a full Home Assistant instance.
