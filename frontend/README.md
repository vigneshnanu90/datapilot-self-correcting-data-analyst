# DataPilot • Courtside

There are two versions of the same interface.

- **Online:** `npm run build` creates dist, which the DataPilot server shows. It runs live analyses.
- **Offline demonstration:** `npm run build:offline` creates offline/dist. Open offline/dist/index.html in Chrome or Edge and choose **Run sample**. It needs no server, backend or key. DataPilot-Final.html forwards to it. To share it, copy the whole offline/dist folder.

## Film Room

Demo plays nine analysis messages and a scoring sequence. The first execution fails once, the Reviewer requests a chart revision, and the final approval leads to the existing September sample report. Use Pause / Play, Space, Restart, or Exit demo. The orange ring switches at the catch. Reduced motion uses possession stills. A hidden tab pauses playback.

## Live events

Serve the folder on the same origin as the DataPilot backend. Choose **Go live** or load /index.html?live=1 to open an EventSource at /api/run/stream. Return HTTP 200 with Content-Type text/event-stream, flush each event and terminate it with a blank line. Disable proxy buffering. Use one event per transition. Example stream follows.

```
data: {"type":"start","from":"planner","to":"planner","message":"Planning","attempt":1}

data: {"type":"handoff","from":"planner","to":"coder","message":"Write the query","attempt":1}

data: {"type":"handoff","from":"coder","to":"executor","message":"Execute","attempt":1}

data: {"type":"error","from":"executor","to":"coder","message":"Missing column","attempt":1}

data: {"type":"handoff","from":"coder","to":"executor","message":"Retry execution","attempt":2}

data: {"type":"handoff","from":"executor","to":"reviewer","message":"Verify totals","attempt":2}

data: {"type":"approved","from":"reviewer","to":"reviewer","message":"Review approved","attempt":2}

```

Alternatively, push plain objects after the page loads. The first direct event opens live playback without opening another stream. Use one transport per run.

```js
window.DataPilot.handleEvent({type:"start",from:"planner",to:"planner",message:"Planning",attempt:1})
window.DataPilot.handleEvent({type:"handoff",from:"planner",to:"coder",message:"Write code",attempt:1})
```

- start begins Planner dribbling in place. No pass occurs before a handoff.
- handoff follows planner → coder → executor → reviewer. Each player holds possession pending the next event.
- error from executor to coder plays the missed shot, and the Coder takes the rebound. Set attempt to the one-based retry number.
- rejected from reviewer to coder plays the return. Repeat coder → executor → reviewer.
- approved from reviewer triggers the dunk, approval and report.
- failed from any role immediately freezes play, clears queued events and displays message. Restart resets local state and reconnects in live mode. The server owns run creation and replay.

Use lowercase role and event names. The stream accepts plain data messages and named events. Messages are plain text. Normal events queue during playback or pause. Send events in order, with no duplicate transitions. The sample report stays fixed. A live approval needs a report object and opens the live report.

The plays are twelve videos in assets/four, controlled by src/courtEngine.js. Two teams of four are on the court. 14 is the Planner, 27 the Coder, 35 the Executor and 07 the Reviewer.

| Play | Video |
|---|---|
| Planner, Coder, Executor and Reviewer hold the ball | point, handle, isolate, post |
| Planner to Coder, Coder to Executor, Executor to Reviewer | pass, swing, inside |
| Failed run and the Coder with the rebound | miss, reset |
| Rejection, back to the Coder | return |
| Approval and celebration | slam, cheer |

Five still pictures in the same folder replace the videos with reduced motion. The floor light follows timed position tracks and is separate from the video.


## Editing

Readable React source is in src. To rebuild after editing, run npm ci, npm run build and npm run build:offline in this folder. Existing media stays in assets. The ready-to-run pages require no installation.

## Claude Code handoff

This folder is the UI project. Edit src/app.jsx, src/Workspace.jsx and the CSS files in src. Keep the Film Room assets and existing sample mode.

Workspace starts a run through src/features/live.js, and the Film Room follows its stream. The approved event can carry a report object with filename, headline, answer, charts (array of objects with title and url), script (download URL), and events (array with from and message). Use trusted local download URLs. Without report the run stops and no report appears. Acceptance and follow-up use the stored run. Keep API keys server-side.

Evaluation will check real agent decisions, reproducible results against unseen CSVs, failure and rejection recovery, a 12-message cap, secure execution, labelled PNGs, downloadable analysis.py, and mobile usability.
