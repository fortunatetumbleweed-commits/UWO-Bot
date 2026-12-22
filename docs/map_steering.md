# Steering the world map to a place

**Status:** BUILT 2026-12-21 and used the same day for a whole mission (Holiday Cookie, sold at
Kokkola). Legs beyond the supplies are planned in the route planner instead.
Code: `brain/activities/map_steering.py`, called first by `WorldMapActivity._on_map` for every port
and village (`ChooseDestination`, `RemoteCheck`). Saved routes still come from the Route tab's list.

The request (user): swipe and zoom to find ports and villages, with something like PID control, and
go back to My Location when lost.

## Each step does one of these

1. **Measure.** The port names on the map, against the chart, say where the middle of the screen is.
   The place most names agree on wins. Three are enough, or two at least 200 px apart.
2. **Far** (over 3 swipes): zoom out one level, swipe there 2.8 times as fast, zoom back in.
3. **Out of view:** swipe by the error over the gain. The gain is corrected from what each swipe did.
4. **In view:** tap the place's own name. If it is covered, zoom in one level and tap it there.
5. **Lost:** My Location and start again, twice. Then the port or village list, as before.

It is the P of a PID. The error is measured afresh each step, so there is nothing for I to add up,
and the map does not slide after a swipe, so there is nothing for D to damp.

**Villages are steered to on the Port tab**, since the Explore tab draws about one name a view. The
tab is changed once the village is in view; that does not move the map.

The tap only opens the place's panel. The panel's own check that it is the right place still stands
between that and `Go to City`.

## Measured on recordings (December 2026)

| What | Result |
|---|---|
| Scale | 1.998 px a chart unit on both axes, 15,207 names |
| Port against its predicted place | 15 x 9 px median, 66 x 70 at the 99th percentile |
| Two names well apart | 8,938 fixes, none wrong; none agreed at the wrong zoom level |
| A village's name | about 105 px left of and 20 below where the ports put it |
| Port to Explore tab | the map did not move in 12 of 12 |

## Live, from Portobelo (2026-12-21)

| Place | Steps | Swipes | Seconds |
|---|---|---|---|
| Cartagena | 2 | 0 | 37 |
| Nagasaki | 7 | 2 | 91 |
| Svear Village, first try | not found | | |
| Svear Village, after the fix | 10 | 2 | 141 |
| London | 7 | 2 | 132 |

Steps and seconds include opening the map and closing the last place's panel.

**The first try at Svear ended over Siberia.** Zoomed out, the `1,900` under one port matched the
`1,900` under others, so a swipe that moved the map 1,604 px was measured as 336. Now a move the
swipe cannot have made is not believed (`_fits`), one port name read in full corrects a reckoned
view, and a new start leaves the close zoom before it travels.

## Known limits

- In open sea with no names round the fleet, the list is used.
- So it is for a village that is not in `village_coordinates.json` (Lusitanian Village).
