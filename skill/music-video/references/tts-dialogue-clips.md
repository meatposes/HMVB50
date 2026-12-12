# TTS dialogue clips (mv.py without a song)

Short sketch/comedy clips where the audio is spoken dialogue (TTS beats) instead of a song. The first
delivery was rejected: MiniMax-H3 froze the mouth through spoken lines ("no lip sync") and pitch-shifted
Kokoro read as a fake AI voice. The corrected recipe below fixes both; mechanically mv.py handles ANY
audio as the song unchanged (4 shots / ~10-19 min renders on the B50).

## 1. Voice: a voice-clone TTS with per-beat instruct, never pitch-shifted Kokoro

Kokoro-82M's flat delivery cannot carry character comedy, and asetrate pitch-shifting makes it worse.
Clone from a Kokoro reference with a Qwen3-TTS-class voice clone (1.7B) and direct each beat with `instruct`
delivery text. The validated implementation ran on OpenArc TTS wrapper scripts (Qwen3-TTS voice clone +
per-call instruct); substitute any TTS stack that offers reference cloning and per-beat delivery direction.

1. Reference — one energetic Kokoro sentence (~4-5 s), generated with the clone's base voice (no character
   blend on the reference itself).
2. Per-beat clone: submit each beat's text with its delivery direction, e.g.
   - beat 1: "Speak in a huge excited bubbly cheerleader voice, loud fast and bouncy, and trail off unsure at the end."
   - beat 2: "Mutter this slowly and flatly, deadpan and annoyed."
   - beat 3: "Shout this as a huge explosive ecstatic cheerleader yell, maximum energy and joy."

- Characters never use the assistant/default blend; the blend-free base voice is only for the reference.
- Delivery lives in the instruct text. No asetrate/pitch shifting anywhere in the chain.

## 2. Verify every beat (STT round-trip)

Transcribe each beat WAV with any Whisper-grade STT (the same OpenAI-compatible endpoint `MV_STT_URL` uses
works; so does a local script).

The STT reading is ground truth. Unusual interjections and names get misheard: a drawn-out "Ummmm..."
came back as "Amen."; "Uhhhh..." as "Zayuna." Fix by respelling the input and re-testing until the
reading matches (a shorter "Ummm... <swear>." -> "Um, <swear>." = pass). Judge proper nouns by sound,
not spelling: a made-up name split into two words is a pass.

## 3. Mix the beats into ONE WAV

Silence gaps carry the comedy; build the whole track in one ffmpeg pass: an anullsrc bed at the exact
total duration, each beat placed with adelay (ms), summed with amix normalize=0 (never let amix
renormalize levels).

    ffmpeg -y -f lavfi -t 10.2 -i anullsrc=r=24000:cl=mono \
      -i beat1.wav -i beat2.wav -i beat3.wav \
      -filter_complex "[1:a]atempo=1.03,adelay=0:all=1[b1];\
[2:a]volume=0.9,adelay=3950:all=1[b2];\
[3:a]adelay=8100:all=1[b3];\
[0:a][b1][b2][b3]amix=inputs=4:duration=first:normalize=0[a]" \
      -map "[a]" -ar 24000 -ac 1 dialogue.wav

- Tempo/level shaping ONLY: `atempo` (pitch-preserving) to fit a beat into an infinitetalk <=3.2 s slot
  (keep under ~5%), `volume` to duck a deadpan mutter under a loud line. Never pitch-shift.
- Decide beat start times FIRST (step 4), then set the adelay values to match.
- Round-trip the FINAL mix through STT once: it catches a beat that landed on another.

## 4. Beat map -> shots (infinitetalk)

Dialogue clips run `lipsync: "infinitetalk"` in plan.json; MiniMax-H3 is the singing engine and freezes
the mouth through speech. Sing shots must fit 1.0-3.2 s slots. Shot boundaries fall on silence, at beat
starts:

- spoken beat -> `sing` shot covering the beat + trailing pause (trim the pause or split the shot to fit);
- silence beat (freeze, awkward stare, forced smile) -> `perform` shot (>=2.0 s);
- a pause may straddle a cut — the freeze continues across the boundary;
- shot `dur`s must sum to the mix duration within 0.25 s (`mv.py check` enforces);
- skip `mv.py timeline` — the beat map replaces it.

Anchoring: a sing shot's audio window starts at `shot.start - vocals_offset` (0.0 with the skip below)
and runs `frames/25` s — slightly LONGER than the slot; the assembly trims each clip to `dur`. What must
hold: every beat's WORDS fall inside the visible window [shot.start, shot.start+dur] of the shot showing
the face.

Worked example (10.2 s): beat1 @0.0 (3.18 s shout, atempo-fit) | 0.77 s freeze | beat2 @3.95 (1.76 s
deadpan mutter) | ~2.4 s silence | beat3 @8.1 (0.72 s shout) | 1.4 s tail -> shots: sing 0-1.6,
sing 1.6-3.2, sing 3.2-5.8, perform 5.8-8.0, sing 8.0-10.2.

A single sing 0-3.2 slot for the 3.18 s line FROZE twice (two seeds: statue grin, zero mouth animation)
even with a closed-lips keyframe. Splitting the line into two 1.6 s shots with airborne mid-jump
keyframes animated on the first attempt. The mid-line cut at 1.6 s falls on a word boundary, not silence
— acceptable as a jump cut when both halves animate; silence cuts remain preferred.

## 5. Run dir + Demucs skip

    python3 /opt/data/skills/music-video/scripts/mv.py new /opt/data/music-videos/<slug> dialogue.wav

`new` copies it as `song.wav` (any suffix works). Replace the run dir's `song.wav` with the final mix
BEFORE `mv.py check` — check measures the local file for span validation and the assembly lays the local
file over the cuts. Demucs would only color pure-voice audio, so skip it: upload the mix to the ComfyUI
input dir and pre-seed state.json BEFORE `mv.py start`:

    curl -F "subfolder=mv/<slug>" -F "type=input" -F "overwrite=true" \
      -F "image=@dialogue.wav;filename=song.wav" "$COMFYUI_URL/upload/image"
    # verify 200 against the public URL:
    #   curl -s -o /dev/null -w "%{http_code}" \
    #     "$COMFYUI_PUBLIC_URL/view?filename=song.wav&subfolder=mv%2F<slug>&type=input"

    state.json:
    {"done": {"song": "mv/<slug>/song.wav",
              "vocals": "mv/<slug>/song.wav",
              "vocals_offset": 0.0}}

stage_vocals() returns the pre-seed verbatim when "vocals" is in done, and cmd_work reuses done.song
without re-uploading. `mv.py check` still prints "vocals separation: Demucs" — informational only.

## 6. Keyframes, plates, QA

- Per-shot `keyframe` override for infinitetalk sing shots (`<image1>` = singer, `<image2>` = set).
  Dialogue shots get a DYNAMIC MID-ACTION first frame (airborne mid-jump, mid-gesture) in shots under
  ~2 s: a "huge open grin, cocked to spring" keyframe froze the model into a statue (fixed grin, zero
  mouth animation), and a closed-lips neutral STANDING keyframe on a 3.2 s continuous-speech shot froze
  again on a second seed. The mid-air keyframe pattern (the one that works for YAY-style jumps) animated
  speech + jump on the first attempt.
- Motion prompts state articulation explicitly: "she shouts the line with clear lip movements, mouth fully
  articulating every word" plus the physical action ("both feet leaving the floor on every jump").
- Character plate rules unchanged (ONE person, front-facing, neutral background; teeth visible for
  close-ups).
- Pre-delivery QA must PROVE animation, not just composition: sample each speaking window densely
  (0.4-0.6 s apart), build a face-crop montage (crop the top strip, 2x upscale), and vision-check per
  frame: mouth openness CHANGING across the line, body height changing through jump shots, expression
  progression through the silence beat. A full-frame expression-only QA passes a frozen statue and
  misses a missing motion beat — the user sees both instantly.
- One frozen shot != re-render everything: `cp -p` the suspect clip into `_v1_backup/`, delete its shot id
  AND its `key_<id>` key from state.json done (the composed first frame is cached there), fix the
  keyframe/prompt, `mv.py start` (other shots are kept), re-QA the same timestamps.
- Preview gate, render_watch arming, and delivery are unchanged from SKILL.md; for a fully prescriptive
  short brief the self-QA exception applies (see SKILL.md).

## 7. One-take lesson + native resolution (2026-12-11)

A single 245-frame (9.8s) WanInfiniteTalkToVideo job animated the FACE perfectly: line articulation,
deadpan mutter, awkward stare -> forced smile, explosive YAY expression, no identity drift. But the BODY
stayed planted: no airborne jump, no bounce, arms at sides the whole take (verified by full-body frame
sampling). Short shot units (<=3.2s, dynamic mid-action keyframes) are what produce jumping/bounce; one
continuous take trades physicality for continuity. When the brief demands big physicality AND one shot,
say the trade-off up front or use MiniMax-H3 (bounce-capable, singing anchor).

WanInfiniteTalkToVideo outputs NATIVE 832x480 regardless of keyframe size (width/height are fixed in the
workflow graph, not PARAMs). mv.py's assembler rescales segments to the run's W, H; any custom mux must
apply the same scale or delivery silently drops resolution.

The validated single-take SPOKEN path is §8 (H3 i2v native voice) — for comedy dialogue it supersedes the
stitching trade-offs above.

## 8. Single-take native voice: MiniMaxH3ImageToVideo (prompt-directed speech)

The validated one-shot path for spoken comedy clips: MiniMaxH3ImageToVideo generates video AND a speech audio
stream in one latent — quoted dialogue in the prompt is spoken aloud with mouth movement, STT-verified near
verbatim. One generation, no TTS, no beat stitching, no lip-sync engine. The user prefers this for comedy
arcs: stitched multi-shot footage with a TTS voice reads as "random footage with a fake AI voice" (rejected);
the ask is "the entire video should be that" — one continuous performance.

**Graph** — build it as an ad-hoc graph (no template file ships; this node list is the validated one):
CLIPLoader qwen3vl_32b_minimax_h3_nvfp4_awq (type minimax) + UNETLoader ref2va_pruned_int8_convrot +
VAELoader video int8_convrot & audio fp32 + turbo 4-step LoRA switch (ComfySwitchNode, same as mv_sing_mm) +
MiniMaxH3ImageToVideo(clip, vae, prompt, width, height, length, first_frame = character plate) +
SamplerCustomAdvanced(res_multistep/BasicGuider/BasicScheduler) -> VAEDecode + VAEDecodeAudio ->
VHS_VideoCombine(24 fps, video/h264-mp4). Upload the plate to the ComfyUI input dir first. width/height must
match the plate aspect (step 32; e.g. 832x1216 portrait for a full-body plate).

**Prompt anatomy**:
- Dialogue in double quotes — the model speaks it; add "mouth fully articulating every word".
- Voice direction works via prompt adjectives and cuts BOTH ways: "SHOUTS / maximum pep-rally energy" yielded
  forcefully peppy output (user rejected: "way too forcefully peppy"); the toned-down baseline is "upbeat and
  cheerful but natural and conversational, not shouting, not forced".
- Multi-beat arcs land in ONE take with sequence words (First... Then... Then...): a 5-beat arc (hype line ->
  pause -> deadpan mutter -> awkward silence -> forced smile -> YAY explosion) came back STT-complete in a
  single generation.
- Direct motion physics explicitly (natural body bounce vs excessive secondary motion reads in sampled frames).
- Framing locks need at-all-times wording: "static camera" alone let the framing creep full-body -> waist-up
  over a long take. VERIFIED fix: "full body visible head to toe at ALL times, never cropped and never zoomed
  in" + portrait canvas matching the plate aspect (576x1024 for an 832x1216 plate) held full body in every
  sampled panel.
- Proper nouns get mangled (odd names come back split or swapped): judge by sound per §2; phonetic respelling inside the
  quotes is an untested lever.

**Caveats (measured)**:
- LENGTH/PROMPT DOUBLING (mapped 2026-12-11): single-beat dialogue prompts render 1:1 (141 -> 141 frames,
  5.875 s) BUT multi-beat arc prompts ALWAYS double: arc renders at length 141/175/192/243/294 gave 280/348/
  382/484/586 frames = exactly 2x(length-1). Canvas size is NOT the trigger (832x1216 and 576x1024 identical).
  The model performs the arc at a natural ~6-8 s pace then pads the rest with drift (next bullet), so for arc
  shots: render at any length, chunk-STT the audio, and TRIM to the performance. ffprobe the frame count after
  EVERY render.
- DOUBLED TAKES BREAK BEAT ORDER (superseded by the drift-tail bullet below): the YAY/climax landing at
  ~46-52% of doubled takes is the natural-pace performance, not a broken order. Terminal-lock wording was
  TESTED and did NOT work (identical 6.8 s jump position across two takes, same seed). Seed lottery remains
  untested. The real fix is the trim.
- THE "BEAT-ORDER BREAK" IS ACTUALLY A DRIFT TAIL (solved 2026-12-11): chunk-STT (cut audio into 2 s windows,
  transcribe each, build a beat timeline) showed H3 performs the prompted arc at its natural ~7.5-8 s pace with
  CORRECT A/V sync (video YAY jump at 6.8 s == audio "Yay!" in the 6-8 s window); the rest of the doubled
  duration is non-word filler drift (STT hallucinates "you you you", frames show idle smiles/deadpan). Terminal-
  lock wording did NOT move the jump (identical 6.8 s across two takes, same seed). The fix is to TRIM to the
  performance (ffmpeg -t ~8.3 s), not to chase length params or prompt locks. Diagnose any "out-of-order" arc
  with chunk-STT before re-rendering.
- Silence QA: silencedetect can miss a pause beat when the model lays continuous room tone; judge pause beats
  from frames too.
- QA protocol: ffmpeg select+tile contact sheet (~9 frames across the timeline) + vision_analyze against the
  beat list; STT the extracted audio; ffprobe streams.

**Engine comparison for spoken dialogue from a first frame** (same prompt line, STT read-back):
- MiniMaxH3ImageToVideo: near-verbatim (the full line + the whole arc).
- LTX-2.3 AV: generates audio but garbles the line ("Tell a donkey! ... Everything's doing!"); a hand-assembled
  graph also yielded corrupt video.
- Wan (local): cannot generate voice — WanSoundImageToVideo/WanDancerVideo take audio_encoder_output as INPUT
  (lip-sync/audio-driven motion only).