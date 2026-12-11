# Repairing a spliced-audio seam in the assembly

When the song is two separately rendered pieces spliced at time T (see step 1), the hard audio seam must not
coincide with a hard video cut — together they read as a channel change. This recipe repairs the EXISTING render
(no re-render). Work in a scratch dir; keep the original `final.mp4`, deliver as `final_v2.mp4`.

## Diagnose

1. Frame drift: `ffprobe nb_frames` every clip in `clips/` against plan slot dur × 24. If clips run longer than
   slots, the concat assembly has drifted: the video cut at the act boundary is off the audio seam by the
   accumulated drift (a few frames per clip, growing to seconds by the end of the file).
2. Audible seam: `ffmpeg -ss <T-0.7> -t 0.35 -i song.mp3 -af volumedetect -f null -` (and the matching window
   after T). A >5 dB mean-level step across the splice confirms the seam is audible, not just theoretical.

## Repair (frame math at 24 fps; W = 8 frames = 0.333 s half-window)

1. **Frame allocation.** Target total = audio duration in frames. Each clip keeps `slot_frames` — trim the TAIL
   only (trailing motion is expendable). The act-boundary clip loses an extra 8 frames to the static chain. The
   last clip absorbs the rounding so the total is exact.
2. **The mask (TV static burst, 16 frames at the seam).**
   - Video: `ffmpeg -f lavfi -i nullsrc=s=832x480:r=24 -vf noise=c0s=80:c0f=t -frames:v 16` — `c0` is luma ONLY;
     `alls` also noises the chroma and the snow comes out green.
   - Audio: `anoisesrc=color=white:amplitude=0.25` for 16/24 s, volume envelope with 20 ms attack / 120 ms
     release, peak ~ -12 dB, `adelay` to the seam start.
3. **Video at the seam (8-frame straddle, 16-frame output).** Last 8 frames of act-1's last clip → xfade into the
   16-frame static → xfade into the first 8 frames of act-2's first clip. The audio seam and the video cut now
   share the same frame.
4. **Audio straddle (length-preserving).** `[A][0, T-W] + [A][T-W, T] afade out W + [B][0, W] afade in W +
   [B][W, end]`, concat. A true overlap crossfade (`acrossfade`) would shorten the audio by d and desync the
   video — the straddle keeps total length exact while the static covers the level step.
5. **Micro-dissolves at the other cuts.** At each boundary: tail 2 frames of clip N xfade (d = 1 frame) into head
   2 frames of clip N+1 → 3-frame blend, no net length change (each clip gives 2 frames per side to its blends).
   Kills the per-clip identity pop at every cut without any visible slow-down.
6. **Assemble.** Encode every segment identically (libx264 crf 17, yuv420p, 832x480, 24 fps, `-an`), concat
   demuxer, mux with the repaired audio (`-c:v copy -c:a aac -shortest`).

## ffmpeg gotchas (each cost a rebuild)

- `xfade` `offset`/`duration` are in SECONDS: 1 frame = 1/24 s; offset = input A length − d.
- `-sseof` is an INPUT option: it goes BEFORE the `-i` it applies to.
- Extract blend inputs exactly: tail = `-sseof -<dur> -frames:v N`, head = `-frames:v N`.

## Verify before delivering

- Probe: video duration == audio duration (±1 frame).
- `volumedetect` windows across the seam: the level step is gone (a smooth descent under the static).
- Extract frames at T−0.06 / T / T+0.06 and look at them: scene → snow → scene.
- Upload via ComfyUI `/upload/image`, then confirm the public URL's byte count equals the local file size.
