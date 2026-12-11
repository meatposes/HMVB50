---
name: music-video
description: "Make a music video end to end on the user's ComfyUI (one Intel Arc B50): YuE2 song, a written treatment with 2-3 sets, Qwen-Image 2.1 singer + set plates, lip-sync shots (MiniMax-H3 with the song anchored, or InfiniteTalk), MiniMax-H3 scene shots, Demucs vocals, ffmpeg assembly. Use for: music video, lyric video with a singer, animate a song, video for my song."
version: 2.0.0
platforms: [linux]
metadata:
  hermes:
    tags: [music-video, video, comfyui, yue2, lip-sync, minimax-h3, infinitetalk, qwen-image, demucs]
---

# Music video pipeline

Everything renders locally in ComfyUI on ONE Intel Arc B50 (16 GB).
**Required env vars:** `COMFYUI_URL` (e.g. `http://your-comfyui-host:8188`), `COMFYUI_PUBLIC_URL` (the LAN-served
base URL for links you send to the user), optionally `COMFY_MCP_WORKFLOW_DIR` (where the `mv_*.json` workflows live,
default `/opt/data/comfyui-workflows`) and `MV_STT_URL` (OpenAI-compatible speech-to-text, for `mv.py timeline`).
You are the director: you write the treatment, pick the sets and plan the shots. The driver script renders, retries
and assembles: `/opt/data/skills/music-video/scripts/mv.py`. Never hand-build ComfyUI graphs for this.

| Workflow | Model | Use | Time on the B50 |
|---|---|---|---|
| `mv_character` | Qwen-Image 2.1 | singer reference image, and one empty plate per set | ~50 s each |
| `mv_vocals` | Demucs | vocals stem of the song (lip-sync follows the voice, not the drums) | ~15 s |
| `mv_sing_mm` | MiniMax-H3 + anchored song | lip-sync shot, singer + set from references | ~1.5 s per frame (3 s ≈ 2 min, 5 s ≈ 3 min) |
| `mv_keyframe2` + `mv_sing_it` | Qwen + InfiniteTalk | lip-sync shot from an exact first frame | ~40 s + ~4 min per 3 s |
| `mv_perform` | MiniMax-H3 | scene shot with the singer in a set, no lip-sync | ~1.5 s per frame |

## Lip-sync engine (`plan.lipsync`)

- `"minimax"` (default): fast. MiniMax-H3 builds the shot from the singer (`<Picture 1>`) and the set plate
  (`<Picture 2>`), with the vocals anchored so she sings them. Framing comes from your prompt. Shots 1.5-10 s.
- `"infinitetalk"`: about 2x slower. Qwen first composes an exact first frame (singer in the set), then InfiniteTalk
  animates it with very faithful identity and framing. Shots 1-3.2 s (split longer lines).
- Use `infinitetalk` when the user asks for it, or for exact compositions; otherwise `minimax`. Both were validated
  in the 2026-11-21 bake-off; the old Wan S2V path is retired (weak lip-sync at usable speed).

## Steps

1. **Song.** Write style tags + lyrics (with [verse]/[chorus]/[bridge] tags), run the `yue2_song` workflow, listen/verify,
   save under `/opt/data/music/<slug>/`. For a first video aim for ~60 s. If the user supplies a song, use theirs.
   - Multi-genre track (e.g. ballad → metal): never concat two separately rendered songs — different production and
     tempo make the seam obvious and it gets rejected as "two spliced tracks, not one song". Keep the approved part,
     then render the rest as ONE continuation take whose style prompt starts quiet and builds from the splice point
     (e.g. "starts quiet and builds into angry girl rock, 140 BPM") so the join reads as a transition inside one song.
     Before splicing, silencedetect the continuation: its vocals must start near 0 s — a long dead intro widens the seam.
2. **Run dir.** `python3 /opt/data/skills/music-video/scripts/mv.py new /opt/data/music-videos/<slug> <song.mp3>`
3. **Where the vocals are.** `mv.py timeline <run_dir>` transcribes 4 s windows (Whisper) into `timeline.json`.
   Match windows to the lyric lines and section tags. Whisper may invent "Thank you." on instrumentals.
4. **Treatment (write it before any shot).** In `plan.json`:
   - `treatment`: one paragraph. The concept taken from the lyrics (what the song is about, the emotional arc), one
     visual idea per section, the look (palette, lighting, lens, time of day). Put the look in `style` too.
   - `sets`: 2-3 locations (max 4) that serve the concept. Each prompt describes the EMPTY place, wide, with its
     light and palette, "no people". Example: `"Empty retro car interior at night, red leather seats, rain on the
     windows, neon city bokeh outside, no people"`.
   - Map sections to sets: e.g. verse 1 = car, chorus = rooftop, verse 2 = car, bridge = street, last chorus = rooftop.
     A repeated section returns to ITS set. That repetition is what makes it read as a video and not a mashup.
     For a narrative brief (named characters, villains, a story arc), give each ACT its own set and hard-cut at the
     act boundary; a one-room cut loop of the same subject reads as a mashup, not a video. Exception: when the audio is
     spliced at that boundary, a hard location cut on a hard audio seam reads as a channel change — plan a transition
     device there (see `references/seam-repair.md`); the post-hoc repair is a fallback, not the plan.
5. **Shots.** Shots run back to back from `song_start`; their `dur` must add up to the span (within 0.25 s).
   - `type: "sing"` where the timeline has vocals, `type: "perform"` for intros, instrumental breaks, transitions.
   - Every shot names its `set`. MiniMax prompts (all perform shots, and sing shots with `minimax`) must contain
     `<Picture 1>` (the singer) and `<Picture 2>` (the set): "The woman from `<Picture 1>` stands at the railing of
     the rooftop from `<Picture 2>`, medium close-up, she sings the song with clear lip movements, slow push-in".
   - InfiniteTalk sing shots: `prompt` describes the motion; optional `keyframe` overrides the first-frame prompt
     (`<image1>` = singer, `<image2>` = set).
   - Cut on line boundaries from the timeline. Prefer FEWER, LONGER shots: sing 3-6 s (minimax) / 2-3 s
     (infinitetalk), perform 4-8 s. A 60 s song is ~10-14 shots, not 20.
   - Within one set, vary framing (wide, medium, close-up, profile) and camera move; do not jump sets mid-section.
6. **Check.** `mv.py check <run_dir>` validates and prints the timeline + ETA. Fix every error.
7. **Preview gate.** `mv.py preview <run_dir>` renders the singer and the set plates only (~1 min each, detached).
   Poll `mv.py status` until `PREVIEW` shows a URL. Send the user: the treatment, the section -> set map, the shot
   count, the ETA, and the preview link as a markdown link. If the finished song overshoots the requested length,
   flag the overshoot here with the cheap fix (cut the section, `mv.py assemble` — no re-render) so the user can
   decide before the long render. WAIT for approval. If they want changes, edit the plan,
   delete the changed `set_<name>` (or `character`) entries from `state.json` "done", and preview again.
   Skip the gate only if the user said "autopilot" / "don't ask".
8. **Render.** `mv.py start <run_dir>` (detached; survives your tool call ending). Poll `mv.py status` every few
   minutes, report clips done / total and ETA. Do not start a second worker. Keep each poll short.
9. **Deliver.** When status shows FINAL, give the user the URL as a markdown link and the path on disk.

## plan.json

```json
{
  "title": "Neon Rain",
  "song": "song.mp3",
  "song_start": 8.0,
  "song_end": 58.0,
  "lipsync": "minimax",
  "treatment": "A night drive through a rain-soaked city... verse: alone in the car, chorus: release on the rooftop...",
  "style": "cinematic night, neon rim light, wet reflections, shallow depth of field, 35mm film look",
  "character": {"prompt": "Front-facing medium shot of ONE young woman singer, long blue-black hair, red leather jacket, black tee, neutral grey background, soft even light, sharp face, photo", "image": null},
  "sets": {
    "car": "Empty retro car interior at night, red leather seats, rain on the windows, neon city bokeh outside, no people",
    "rooftop": "Empty rain-wet rooftop at night, low railing, glowing city skyline, purple sky, no people"
  },
  "shots": [
    {"type": "perform", "set": "car", "dur": 4.0, "prompt": "The woman from <Picture 1> slides into the driver seat of the car from <Picture 2>, rain on the glass, slow push-in"},
    {"type": "sing", "set": "car", "dur": 5.0, "prompt": "The woman from <Picture 1> in the driver seat of the car from <Picture 2>, close-up from the passenger side, she sings the song with clear lip movements"}
  ]
}
```

- `character.image`: an existing image to use instead of generating one (e.g. the user's photo).
- `style` is appended to every prompt. The singer's look lives in the character image; do not re-describe the
  outfit in every shot beyond "same outfit".

## Rules learned on the B50 (do not skip)

- Character prompt: ONE person, front-facing, neutral background, distinctive outfit. Extra people get cloned.
- Set plates must be EMPTY. A plate with the singer in it makes MiniMax copy that pose.
- Prompt each video shot as ONE continuous shot with one camera move. Never "music video shot", "montage" or
  "cut to": the models then cut inside the clip.
- Lip-sync prompts say "she sings the song with clear lip movements".
- MiniMax-H3 makes its own ambient audio; assembly drops clip audio and lays the song over the cut.
- One GPU: renders queue behind other ComfyUI jobs. If status stalls, check `GET http://<COMFYUI_HOST>:8188/queue`.
- A clip that comes out black is retried once with a new seed; a second black clip stops the worker (status ERROR).
  Report that to the user, it means something is wrong on the server.
- If the user rejects the track or plan after `mv.py start`, kill the worker PID immediately — it is detached and keeps
  burning the one GPU on the rejected material (it was found rendering a rejected track 22 min after the stop).
- If the worker dies, fix the cause and run `mv.py start` again; finished steps are kept.
- To redo a shot: delete its id from `state.json` "done" and run `start`. `mv.py assemble` rebuilds the cut only.
- Output: 832x480 at 24 fps. No upscale stage yet.
- MiniMax returns a fixed frame count per shot (124 frames for a 5.0 s slot = 5.17 s), so clips run a few frames
  longer than their slots. The concat+trim assembly accumulates that: the video cut at an act boundary lands off
  the audio splice point, and the drift grows toward the end of the file. After render, `ffprobe nb_frames` every
  clip against slot dur × 24 fps; if they mismatch and the audio has a splice point, rebuild the assembly with
  exact frame allocation (trim clip tails; put the audio seam and the video cut on the same frame) —
  `references/seam-repair.md`.

## Files

- Run dir `/opt/data/music-videos/<slug>/`: `plan.json`, `timeline.json`, `state.json`, `log.txt`, `worker.out`,
  `character.png`, `sets/`, `preview.jpg`, `vocals.flac`, `keyframes/` (InfiniteTalk only), `clips/`, `segments/`,
  `final.mp4`. The final video and preview are also uploaded to ComfyUI's input dir so the URLs work on the LAN.
Upload any extra deliverable (a re-cut v2) the same way: multipart POST to `http://<COMFYUI_HOST>:8188/upload/image`
(fields subfolder, type=input, overwrite, image). Links use `COMFYUI_PUBLIC_URL` + `/view?filename=...&subfolder=...&type=input`.
