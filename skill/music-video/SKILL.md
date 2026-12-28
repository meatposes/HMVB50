---
name: music-video
description: "Make a music video end to end on the user's ComfyUI (one Intel Arc B50): YuE2 song, a written treatment with 2-3 sets, Qwen-Image 2.1 singer + set plates, lip-sync shots (MiniMax-H3 with the song anchored, or InfiniteTalk), MiniMax-H3 scene shots, Demucs vocals, ffmpeg assembly. Also builds short TTS-dialogue/sketch clips. Use for: music video, lyric video with a singer, animate a song, video for my song, sketch clip, dialogue clip."
version: 2.3.0
platforms: [linux]
metadata:
  hermes:
    tags: [music-video, video, comfyui, yue2, lip-sync, minimax-h3, infinitetalk, qwen-image, demucs, tts-dialogue, sketch-clip]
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
| `mv_sing_mm3` / `mv_perform3` | MiniMax-H3 + third reference | the same shots with an optional second character (`<Picture 3>`) | same as the 2-ref versions |
| `mv_keyframe2` + `mv_sing_it` | Qwen + InfiniteTalk | lip-sync shot from an exact first frame | ~40 s + ~4 min per 3 s |
| `mv_perform` | MiniMax-H3 | scene shot with the singer in a set, no lip-sync | ~1.5 s per frame |

## Lip-sync engine (`plan.lipsync`)

- `"minimax"` (default): fast. MiniMax-H3 builds the shot from the singer (`<Picture 1>`) and the set plate
  (`<Picture 2>`), with the vocals anchored so she sings them. Framing comes from your prompt. Shots 1.5-10 s.
- `"infinitetalk"`: about 2x slower. Qwen first composes an exact first frame (singer in the set), then InfiniteTalk
  animates it with very faithful identity and framing. Shots 1-3.2 s (split longer lines).
- Use `infinitetalk` when the user asks for it, for exact compositions, or for spoken-dialogue clips that run
  through the mv.py shot pipeline — MiniMax-H3's ANCHORED ReferenceToVideo path does not track spoken words
  (mouth frozen through speech). Otherwise `minimax`. Both were validated in the 2026-11-21 bake-off; the old
  Wan S2V path is retired (weak lip-sync at usable speed).
- Third path for spoken comedy (the one sanctioned ad-hoc graph): MiniMaxH3ImageToVideo with the character
  plate as `first_frame` speaks the prompt's quoted dialogue natively (audio VAE decode) — no TTS, no lip-sync
  engine, one continuous take, which is what the user wants for comedy arcs. Recipe: `references/tts-dialogue-clips.md`
  §8 (the validated graph skeleton is described inline there; no template file ships).

## Second character (extra references)

`plan.character2` (optional) gives a recurring second character their own reference plate, generated through the same
path as the singer and tracked under the `character2` done key. A shot opts in by naming the third reference token in
its prompt; the driver routes that shot to the 3-reference variants `mv_sing_mm3` / `mv_perform3` and leaves every
other shot on the untouched 2-reference `mv_sing_mm` / `mv_perform`.

Why it works: MiniMax-H3's `ref_images` is an autogrow input with slots `ref_image_0`..`ref_image_9`, each bound to
a `<Picture N>` token (slot 0 = `<Picture 1>`). The 3-ref workflows add a third `LoadImage` wired to `ref_image_2`.
For a fourth reference, copy the workflow, add a `LoadImage` with a new PARAM name, wire it to `ref_image_3`
(`<Picture 4>`); confirm slot capacity with `GET $COMFYUI_URL/object_info/MiniMaxH3ReferenceToVideo` (the autogrow
`ref_images` template lists prefix/min/max).

- Route per shot. A reference that is loaded but not named in the prompt can still bleed into the shot (the same
  mechanism that makes a populated set plate get copied), so never feed the second reference to shots that do not
  name it.
- Prove the mechanism on ONE shot before a full render: render it detached, confirm `mean_luma` clears the black
  threshold, pull early/mid/late frames, and vision-check that the second character matches their plate and that the
  first character and set are undegraded.
- Keep the shot prompt verbatim. Reordering the second character's clause or adding identity wording ("same face and
  hair as <Picture 3>") can drop the third reference entirely (2026-12-08 bake-off: the reordered variant rendered
  no second character at all). A waist-up plate is enough: a regenerated full-body plate gave no gain and lost the
  first character in one frame.
- Seed-dependent dropout (~1 in 6): the second character appears INSIDE a screen/monitor instead of in the room.
  The luma>18 retry does NOT catch this (the frame is not black). After the render, for every 3-ref shot pull the
  early (~15%) and mid (~50%) frames and vision-check the character is physically in the room. On a dropout: delete
  the shot id from `state.json` "done", re-render with a new seed, then `mv.py assemble` again.
  - Before re-rolling, check the prompt for screen-reflection clauses: a clause describing her as on/in the screen
    ("her figure rimmed and reflected in the screen glass") makes the confinement DETERMINISTIC, not random
    (2026-12-08: 2/2 seed re-rolls failed identically; the same shot passed on the first try after replacing that
    clause with "rimmed in the monitor glow"). Seed re-rolls only fix random dropout. When editing: delete only the
    confining clause; keep the <Picture N> token, clause order, and everything else verbatim; then re-render + re-QA.
  - A walk-past action shot ("walks past the doorway / behind the CRT") can legitimately show her absent from the
    mid frame; judge by physical presence in an early frame, not by presence in every sampled frame.
- When delegating work that quotes these tokens, write them without angle brackets: delegate_task rejects angle
  brackets in goal/context as unexpanded template markers.

## Character appearance variants (wardrobe swaps)

When a re-cut must keep the approved singer but change her appearance, do NOT regenerate the character with
mv_character: t2i is seed-driven, a new seed is a different face, and the user asked for HER. Edit the approved
`character.png` in place with Qwen-Image-Edit (identity-preserving instruction edit) and hand the result to the
pipeline as `plan.character.image`. This asset-prep graph is a sanctioned ad-hoc exception; every shot still
renders through mv.py, and the original plate and final.mp4 are never touched.

- Wardrobe/look is a creative choice: render 2-3 garment variants (~5 min each on B50), vision-QA each (change
  landed? same face? artifacts?), attach a labeled side-by-side strip plus the full-res plates, let the user
  pick. Never auto-pick.
- Edit prompt = preservation prefix + ONE concrete change clause ("Keep this exact woman: same face, ... same
  background. Change only her clothing: <fabric, fit, coverage>").
- Runner + verified model pairing + graph skeleton: `scripts/qwen_image_edit.py`,
  `references/qwen-image-edit.md`.
- Variant run dir reuses the approved cut: copy song/timeline/plan (change only `character.image`), copy
  `sets/*.png` locally, seed the new `state.json` `done` with the original run's uploaded set/vocals/song names
  (HEAD-check each in ComfyUI's input dir first). Do NOT seed `character` or any shot id. Only shots re-render;
  the preview gate then costs seconds.
- QA the re-cut final before delivering: frames across the whole timeline (include the closing shot); vision-check
  the wardrobe held in every shot she appears in and that the original's presence fixes survived. For ANY vision
  flag, pull the same timestamp from the approved original and compare side-by-side before reacting: lighting/color
  identical in both is an established look (the shot prompt's intended lighting language, e.g. 'surrounded by cold
  blue light', is not an artifact); framing/pose drift between renders is inherent to fresh generations - disclose
  it, never chase pixel-identity. True fails: wardrobe leak, presence regression, new artifacts. Compare-before-react
  applies to any re-render of an approved cut.

## Short clips without a song (TTS dialogue)

Triggers: sketch clip, comedy clip, "not a music video", a character speaking lines, TTS dialogue.
mv.py accepts ANY audio as the "song": `mv.py new <run_dir> <dialogue.wav>` works and the file's duration
is the plan's span. Build the audio as TTS beats mixed into one WAV — a voice-clone TTS with per-beat `instruct`
delivery for dialogue that must land; never pitch-shift Kokoro (reads robotic/fake). Full recipe (voice,
beat generation, STT verification, ffmpeg mix, Demucs skip, beat -> shot map, keyframe/QA rules):
`references/tts-dialogue-clips.md`. Two engine paths: (a) TTS beats + lip-sync stitching (the recipe below),
or (b) single-take MiniMaxH3ImageToVideo native voice (§8). Prefer (b) for one-shot comedy: beat-stitched
footage with a TTS voice reads as "random footage with a fake AI voice" (user rejected); the user wants the
whole clip to be ONE continuous performance.

- Set `lipsync: "infinitetalk"` for dialogue clips: MiniMax-H3 is the singing engine — anchored to spoken
  lines it freezes the mouth while the dialogue plays. Spoken beats are `sing` shots (1.0-3.2 s slots;
  trim the pause or split the shot to fit); silence beats (freeze, awkward stare) are `perform` shots.
  Cut every shot boundary on silence, never mid-word; a pause may straddle a cut (the freeze continues).
- Dialogue-shot keyframes: dynamic mid-action first frames (airborne/mid-gesture) in shots under ~2 s —
  a 3.2 s continuous-speech shot froze into a statue twice (wide-grin keyframe, then closed-lips standing
  keyframe); split longer lines into shorter shots. Motion prompts must say "mouth fully articulating every
  word" plus the physical action.
- Pre-delivery QA must prove animation, not just composition: dense sampling inside each speaking window
  (0.4-0.6 s), face-crop montage, per-frame vision check of mouth-openness changing through the line and
  body height changing through motion. Full-frame expression-only QA passes a frozen statue.
- Pure-voice audio skips Demucs: upload the mix, then pre-seed state.json `done.vocals` to the same
  uploaded path with `vocals_offset` 0.0. `mv.py check` still prints "vocals separation: Demucs" —
  informational; the pre-seed wins.
- Round-trip EVERY beat through Whisper STT before mixing: the reading is ground truth, intent is not.
  Skip `mv.py timeline` — the beat map replaces it.
- Preview-gate exception: when the brief is fully prescriptive (exact dialogue, beats, character) and the
  whole render is short (<~20 min), vision-QA the plates against the brief's clauses and proceed; still
  send the preview/delivery link. Keep the approval wait for open-ended briefs, song-driven videos, or
  renders where a wrong direction is expensive.

## Steps

1. **Song.** Write style tags + lyrics (with [verse]/[chorus]/[bridge] tags), run the `yue2_song` workflow, verify,
   save under `/opt/data/music/<slug>/`. For a first video aim for ~60 s. If the user supplies a song, use theirs.
   - Multi-genre track (e.g. ballad → metal): never concat two separately rendered songs — different production and
     tempo make the seam obvious and it gets rejected as "two spliced tracks, not one song". Keep the approved part,
     then render the rest as ONE continuation take whose style prompt starts quiet and builds from the splice point
     (e.g. "starts quiet and builds into angry girl rock, 140 BPM") so the join reads as a transition inside one song.
     Before splicing, silencedetect the continuation: its vocals must start near 0 s — a long dead intro widens the seam.
2. **Run dir.** `python3 /opt/data/skills/music-video/scripts/mv.py new /opt/data/music-videos/<slug> <song.mp3>`
3. **Where the vocals are.** `mv.py timeline <run_dir>` transcribes 4 s windows (Whisper, via `MV_STT_URL`) into
   `timeline.json`. Match windows to the lyric lines and section tags. Whisper may invent "Thank you." on instrumentals.
4. **Treatment (write it before any shot).** In `plan.json`:
   - `treatment`: one paragraph. The concept taken from the lyrics (what the song is about, the emotional arc), one
     visual idea per section, the look (palette, lighting, lens, time of day). Put the look in `style` too.
   - `sets`: 2-3 locations (max 4) that serve the concept. Each prompt describes the EMPTY place, wide, with its
     light and palette, "no people" — POSITIVE-ONLY: inventory what the room holds; banned-object phrasing ("no
     monitors, no screens") plants the object in the plate. When the user supplies a scene spec (props, color rules
     like "the only color is X"), encode every clause in the set prompt and QA the plate against the clauses. Example: `"Empty retro car interior at night, red leather seats, rain on the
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
     A shot that names `<Picture 3>` gets the second character and routes to the 3-ref workflow (see above).
   - InfiniteTalk sing shots: `prompt` describes the motion; optional `keyframe` overrides the first-frame prompt
     (`<image1>` = singer, `<image2>` = set).
   - Cut on line boundaries from the timeline. Prefer FEWER, LONGER shots: sing 3-6 s (minimax) / 2-3 s
     (infinitetalk), perform 4-8 s. A 60 s song is ~10-14 shots, not 20.
   - Within one set, vary framing (wide, medium, close-up, profile) and camera move; do not jump sets mid-section.
6. **Check.** `mv.py check <run_dir>` validates and prints the timeline + ETA. Fix every error.
7. **Preview gate.** `mv.py preview <run_dir>` renders the singer and the set plates only (~1 min each, detached).
   Poll `mv.py status` until `PREVIEW` shows a URL. Vision-QA every plate against the brief's clauses (palette rules,
   props, forbidden objects) and re-roll offenders BEFORE sending — the sheet reaches the user as-is. Send the user:
   the treatment, the section -> set map, the shot count, the ETA, and the preview link as a markdown link. If the
   finished song overshoots the requested length, flag the overshoot here with the cheap fix (cut the section,
   `mv.py assemble` — no re-render) so the user can decide before the long render. WAIT for approval. If they want
   changes, edit the plan, delete the changed `set_<name>` (or `character`) entries from `state.json` "done", and
   preview again. Skip the gate only if the user said "autopilot" / "don't ask", or the fully-prescriptive
   short-clip exception in "Short clips without a song" above.
8. **Render.** `mv.py start <run_dir>` (detached; survives your tool call ending). Do not start a second worker, and do not poll in-turn (verbose, burns context): arm the
   watcher `bash /opt/data/skills/music-video/scripts/render_watch.sh <run_dir>` as a background terminal process
   with notify=true, then end your turn. It polls every 2 min and exits (notifying you) on FINAL, ERROR, a 16-min
   worker-death alarm, or a 60-min no-progress alarm (worker alive but no new clip for an hour = hung GPU job); on
   the notification, run `mv.py status` once and report. Quote every ETA/timestamp in the user's local time (the
   container clock is usually UTC - convert it; the user will not do timezone math). A WORKER_NOT_RUNNING alarm
   can mean status-output format drift: verify the watcher's grep patterns against real `mv.py status` output
   before concluding the worker died.
9. **Deliver.** When status shows FINAL, vision-QA the cut before handing it over: labeled 2x2 frame montages across
   the timeline with blunt pass/fail questions, and dense sampling (~1.5 s) of the closing shot and any
   full-body/lying/complex-pose shot — anatomy defects concentrate mid-shot and pass sparse sampling. Then give the
   user the URL as a markdown link and the path on disk. For a full-length song, also produce a ~20 MB
   messaging-sized companion proactively (finished cuts get shared); the master stays the canonical deliverable.
   - Size cap (user wants the file under N MB): re-encode, never re-render. Keep audio `-c:a copy` (zero song
     degradation; the song is the one asset in a run that cannot be re-rendered, so never silently trade it for video
     bits: if the target is too tight for copied audio at an acceptable video bitrate, show the user the trade (lower
     video bitrate vs. re-encoded audio) and let them choose; a trade the user already approved for a prior copy of
     the same song needs no re-asking - reuse it and state it (e.g. 192k AAC under a 20 MB cap). State any deviation
     from this recipe (preset, peak cap, QA, upload) in the delivery message); video bitrate = (target − audio_bitrate
     × duration / 8) × 8 / duration with ~3% headroom; two-pass x264 `-preset slow` at that bitrate,
     `-maxrate`/`-bufsize` peak cap, `-movflags +faststart`. QA before delivery: side-by-side montage of
     master-vs-capped frames at ~3 timestamps, chosen from the darkest scenes (banding shows there first),
     vision-checked. Keep the master on disk; upload the capped file to the ComfyUI input dir like final.mp4 so the
     LAN link works.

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
- `character2`: optional second character, `{"prompt": ...}` or `{"image": ...}`; only shots naming `<Picture 3>` use it.
- `style` is appended to EVERY prompt, including every set plate — keep it set-neutral: set-specific color or light
  language leaks across sets (a "cold blue server glow" style grew a server rack into a grey bedroom plate). The
  singer's look lives in the character image; do not re-describe the outfit in every shot beyond "same outfit".

## Rules learned on the B50 (do not skip)

- Character prompt: ONE person, front-facing, neutral background, distinctive outfit. Extra people get cloned.
- Set plates must be EMPTY. A plate with the singer in it makes MiniMax copy that pose.
- Prompt each video shot as ONE continuous shot with one camera move. Never "music video shot", "montage" or
  "cut to": the models then cut inside the clip.
- Lip-sync prompts say "she sings the song with clear lip movements".
- MiniMax-H3 makes its own ambient audio; assembly drops clip audio and lays the song over the cut.
- One GPU: renders queue behind other ComfyUI jobs. If status stalls, check `GET $COMFYUI_URL/queue`.
- A clip that comes out black is retried once with a new seed; a second black clip stops the worker (status ERROR).
  Report that to the user, it means something is wrong on the server.
- When the user flags a fine-detail artifact in a rendered clip (teeth, hands, small props), triage before
  re-rendering: extract 3-4 frames spanning the clip plus a 2x lanczos crop of the region, vision-analyze to
  classify resolution softness vs generation defect (a soft dark mouth cavity is softness OR a closed-mouth source
  plate (check the reference's mouth before blaming resolution); a fused bright blob, gray discoloration, or wrong
  count is a defect). Then price the options with measured data, a same-shot test render at the higher native
  resolution and/or an SR test pass on the flagged clip, and let the user choose from the comparison. Never re-render
  a detail the user merely suspects without frame-level evidence.
- Dark-cavity teeth are often a SOURCE plate issue, not resolution: a closed-mouth reference (zero teeth pixels)
  yields cavity teeth in every output at every resolution, and SR cannot reconstruct what the reference lacks. Fix
  at the source: character prompt "lips slightly parted showing clean white upper teeth, sharp focus, detailed
  natural skin texture, not airbrushed", delete the `character` done key, re-preview. Verified: close-ups then
  resolve teeth at 1024x576; medium/wide shots stay soft from face scale, which is acceptable, not a defect.
- User-reported artifacts arrive as timestamps against final.mp4. Map each timestamp to a shot id: shot i starts at
  `song_start + sum(dur[0..i-1])` (cumulative; `mv.py check` prints the timeline). Extract frames at each flagged
  timestamp — densely across the whole implicated shot (~1.5 s), not one frame at the flagged instant, because
  mid-shot defects hide from endpoint sampling — montage, vision-confirm before touching anything; after re-assembly
  re-verify the same timestamps on the new `final.mp4` before delivering. When the user relaxes a constraint or asks
  for "something usable", deliver the fastest reliable version; a verified alternative beats a second uncertain re-roll.
- `mv.py status` elapsed/remaining derives from state.json `started`, which is not reset across runs: observed
  238 min of phantom elapsed for an 80-min-old worker after a preview→start sequence, with a wrong remaining to
  match. Before quoting an ETA, compute worker age from `ps -o etime` on the pid in state.json and pace from log.txt
  per-shot times (production pace observed at 1024x576: ~7.8 min per 8 s/192-frame sing shot, ~2.4 s/frame).
- If the user rejects the track or plan after `mv.py start`, kill the worker PID immediately — it is detached and keeps
  burning the one GPU on the rejected material (it was found rendering a rejected track 22 min after the stop).
- If the worker dies, fix the cause and run `mv.py start` again; finished steps are kept. A death by
  `ConnectionResetError` seconds after a shot submit means the ComfyUI container likely restarted mid-request: check
  container uptime and that `/queue` is empty (the job never enqueued) before re-running — a still-queued job would
  double-render the shot.
- To redo a shot: delete its id from `state.json` "done" and run `start`. An InfiniteTalk shot caches its
  composed first frame under the `key_<id>` done key — delete that too when the keyframe prompt changed,
  or the stale frame is reused. `mv.py assemble` rebuilds the cut only. `cp -p` the clips you are about to redo
  into `_v1_backup/` first: a new seed can regress a shot, and you want a revert path.
- An artifact that survives one fresh-seed re-roll is prompt/scene-driven, not random (example: a subject dissolving
  into frame over the first ~1 s of a wide shot). Fix it by re-prompting with positive presence anchoring ("the
  woman is already lying on the bed, fully present and solid from the opening frame") or by building the shot from
  the set plate (`references/plate-shots.md`). Never write "no fade / no dissolve / no woman": negative phrasing
  plants the thing, same mechanism as the banned-object plate rule. Do not re-roll seeds a second time for the same
  artifact. For an anatomy defect (extra/fused limbs), the re-prompt must pin every limb ("on her back, one arm bent
  behind her head, the other resting on her torso, legs bent at the knees"), add an "anatomically correct" anchor,
  and move props off the body ("her limbs clear of the strewn computer parts") — an improvised lying pose among
  clutter invites a third arm, and re-rolling the same prompt is a coin flip (seeds are random per attempt). Verify a
  presence-anchored fix by sampling the opening densely (0.0/0.4/0.8/1.2/1.5 s) plus one late frame: a dissolve that
  occupies only the first second hides from sparse early/mid/late sampling.
- Redo-reset gotcha (stale `final` key): `mv.py status` prints its `FINAL:` line from the `final` key in state.json,
  so a redo that leaves the stale key makes any status-grep watcher exit "done" instantly while the worker is still
  rendering. `render_watch.sh` baselines `final.mp4`'s mtime at startup and honors a `FINAL:` line only once the
  mtime advances past it; still delete the `final` key on reset so status output stays honest, and an ad-hoc watcher
  should compare `final.mp4` mtime > baseline plus the worker pid exiting, never a bare status grep.
- If the user rejects an act/scene, cut the matching AUDIO section too — the remaining single continuous take has
  no splice, so there is no seam to repair. Cutting the scene alone leaves the audio seam (and its level step) in place.
- Model/quant inventory questions: the workflow JSONs are the source of truth. Read the loader nodes' widget values
  (checkpoint/UNet/CLIP/VAE/LoRA); the quant is encoded in the filename (`int8_convrot`, `nvfp4_awq`, `bf16`,
  `fp32`). Never answer from memory.
- Output: the repo default is 832x480 at 24 fps; the reference box runs 1024x576. Resolution lives in TWO places that
  must change together: mv.py's top-level `W, H, FPS` constants (set plates, keyframes, assembler) AND width/height
  in the four MiniMax shot workflows (`mv_sing_mm`, `mv_perform`, `mv_sing_mm3`, `mv_perform3`) — mv.py passes no
  width/height to shot calls, so the JSONs win there. The MiniMaxH3ReferenceToVideo node takes width/height as INT,
  step 32, range 32-16384 (node default 1344x768); e.g. 1024x576 (~1.5x pixels, clean 16:9) or 1344x768 (~2.9x, node
  default, 1.75:1). 1280x720 is INVALID (720 is not a multiple of 32). mv.py has no upscale stage, but the
  llm-scaler image's container HAS SR material: `/llm/ComfyUI/models/upscale_models` (RealESRGAN_x2plus,
  2xLiveActionV1_SPAN, 2x-AnimeSharpV4_RCAN, 4x-UltraSharpV2, BSRGANx2, NMKD family) plus VideoHelperSuite/FFmpeg/
  Frame-Interpolation custom nodes. A post-render 2x pass is possible via a raw `POST $COMFYUI_URL/prompt` graph
  (VHS_LoadVideo -> UpscaleModelLoader -> ImageUpscaleWithModel -> VHS_VideoCombine, `format video/h264-mp4`, song
  audio from LoadVideo output slot 2); XPU compatibility and speed are PROVEN: RealESRGAN_x2plus ran on the B50 over
  a flagged 10 s clip (240 frames -> 2048x1152; net ~1-1.75 s/frame once queue contention is subtracted from wall
  time). Outputs land in the container `/data/output/` as `<prefix>_00001*.mp4` (a video-only file plus an
  audio-muxed copy); upload the source clip first through the same multipart `POST $COMFYUI_URL/upload/image`.
  Verdict rule: SR polishes, it does not reconstruct. Fine facial detail (teeth) stays soft, RealESRGAN adds waxy
  skin and mild edge halos, but props/hands/edges do clean up for casual viewing. If the user's complaint is fine
  detail, native resolution is the only real lever; offer SR as an optional finisher and price a full-plan end pass
  (hours on top of the render) from measured pace, never from the pixel ratio. Measured B50 pace: ~1.5 s/frame at
  832x480; ~2.95 s/frame at 1024x576 (243-frame shot in 716 s, first attempt, no OOM). 1344x768 does NOT fit the
  16 GB B50 cleanly: MiniMaxH3ReferenceToVideo drops into lowvram mode with ~14 GB of the model offloaded (tell:
  ComfyUI logs a large `offloaded` figure and `lowvram patches`), and the pace then degrades far beyond the ~1.75x
  pixel ratio vs 576p. Never price a 768p full render from the pixel ratio; the throwaway single-shot run's wall
  time is the only acceptable estimate. mv.py status ETA keeps reporting the stale constant after a resolution
  change - after any resolution change, prove VRAM with a throwaway run dir (10 s excerpt = the 243-frame
  worst-case slot through the real driver, detached + render_watch). To test a different resolution WITHOUT touching
  the shared configs, run the throwaway dir with `COMFY_MCP_WORKFLOW_DIR` pointed at an override copy of the
  workflows: the override dir must contain ALL `mv_*.json` + `.meta.json` files (the worker loads `mv_character.json`
  for the character AND the set plates, `mv_vocals.json` for Demucs); a partial dir dies with FileNotFoundError at
  the character stage. Copy everything first, then apply the width/height patch, because a fresh `cp` clobbers a
  previously patched copy. And quote the full-render ETA from measured wall time plus ~10% retry buffer, never from
  the formula.
- Ad-hoc ComfyUI graph JSONs (outside mv.py): PrimitiveInt/PrimitiveBoolean/VHS flag widget values as strings
  ("20", "True", "False") matching a proven graph — native JSON booleans/numbers risk validation rejection.
  Never retype model/LoRA/VAE/CLIP names from a terminal dump: copy programmatically from a working graph and
  diff every name against it before POSTing, or GET /object_info (retyping from a truncated display produced
  value_not_in_list 400s). Always print the /prompt 400 response body — node_errors pinpoints the field.
  Before hand-building a graph for a specific model, check the model file itself: ComfyUI-sourced safetensors often
  embed the canonical UI workflow in `__metadata__["workflow"]` (header = 8-byte LE length + JSON) - copy model
  names, node set and sampler widget values from it instead of guessing. Two silent-failure quirks: `/object_info/<Node>`
  nests the spec under `input` (singular, required/optional) - the plural `inputs` key is workflow-graph format and
  parses to nothing; and API validation can require advanced inputs the UI hides (ImageScaleToTotalPixels needs
  `resolution_steps`, default 1). Latent-channel pairing is checkable from headers before submitting (transformer
  `img_in.weight [out, latent_ch*patch^2]` vs VAE `decoder.conv_in.weight`): a mismatch dies at sampling ("tensor a
  (64) must match tensor b (16)"), not at validation. When submitting ad-hoc graphs, wrap the POST in a small
  helper that prints 400 bodies, ffprobe-verifies duration/frames, and extracts audio. After every H3 render, check
  actual frame count/duration against the requested length: length=294 was observed to render as 586 frames / 24.42 s
  (2x) while length=141 was 1:1; stay in the proven <=243-frame (10 s) band until longer values are verified.
- If one continuous shot needs to span multiple renders, see [H3 shot chaining](references/h3-shot-chaining.md).
  This is a manual Motion Context workflow with optional source-audio lock, not an `mv.py` mode. For choosing a
  canvas or Turbo preset even on a single render, see [MiniMax H3 resolution and Turbo quality](../../README.md#minimax-h3-resolution-and-turbo-quality).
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
  Upload any extra deliverable (a re-cut v2) the same way: multipart POST to `$COMFYUI_URL/upload/image`
  (fields subfolder, type=input, overwrite, image). The public media URL (`COMFYUI_PUBLIC_URL`) only serves; it
  405s on /upload.
