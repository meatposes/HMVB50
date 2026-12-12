# Plate-based shots (build from the set plate, not MiniMax)

Use when a shot must contain NO subject (empty room, "she is gone" ending, freeze/pull-back closer), or when a MiniMax artifact survives a fresh-seed re-roll and prompt changes. The set plate (`sets/<set>.png`) is already rendered empty at video resolution: zero GPU time, no dissolve-in risk. Verified end to end: build -> inject -> `mv.py assemble` -> frame QA.

## Why you cannot prompt this through MiniMax
- `mv.py check` requires every MiniMax prompt to name `<Picture 1>` (singer) and `<Picture 2>` (set).
- The singer image is always fed as a reference: naming her summons her, and negative phrasing ("no woman", "nobody here") plants the subject, same mechanism as the banned-object plate rule. A truly subject-less MiniMax shot is therefore not reliably promptable; build it from the plate instead.

## Recipe: slow pull-back (Ken Burns out)
frames = round(dur * 24); the zoom runs from Z0 down to 1.0 over the frames. Upscale 2x before zoompan or the motion jitters. Worked example, Z0=1.12, frames=204 (8.48 s at 24 fps):

    ffmpeg -y -i sets/bedroom.png \
      -vf "scale=2048:1152:flags=lanczos,zoompan=z='max(1.0,1.12-0.00059*on)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d=204:s=832x480:fps=24,format=yuv420p" \
      -frames:v 204 -r 24 -c:v libx264 -preset slow -crf 17 -an clips/028_perform.mp4

- 0.00059 = (Z0-1)/(frames-1); recompute for other durations. `s=W:H` must match mv.py's W, H constants; if the plate's aspect differs from the video's, crop/scale to W:H in the chain before zoompan.
- Zoom IN: invert the z range. Pan without zoom: hold z, animate x.
- Frozen still (no motion): drop zoompan, use `-loop 1 -i sets/<set>.png -t <dur> -r 24 -c:v libx264 -pix_fmt yuv420p`.

## Inject
1. `cp -p` the existing `clips/<id>.mp4` and `final.mp4` into `_v1_backup/` first.
2. Write the file to `clips/<shot-id>.mp4` and keep the id in state.json `"done"` so `stage_shots` skips it. Any valid mp4 at W x H drops straight in: `mv.py assemble` re-encodes every clip to a uniform segment (scale/crop/fps/yuv420p, crf18) and concat-copies them under the song.
3. Rewrite the shot's prompt in plan.json so the plan does not misdescribe the clip (and nobody re-rolls it back into the artifact).

## Verify before delivery
Pull first/mid/last frames of the clip, montage, vision_analyze: subject absent (or present as intended), framing progresses as intended (pull-back: top frame tighter, last frame wider), no banding or warping. Then re-check the shot's timestamps on the assembled final.mp4: hard cut in, content stable to the end.
