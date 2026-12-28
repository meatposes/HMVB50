# Extend one MiniMax H3 shot with Motion Context

This is an **optional manual ComfyUI recipe**, not a feature of `mv.py start` or the bundled workflow JSONs. Use it when one camera move or performance needs to last longer than one render. This continues the same shot from its saved audio/video (AV) latent, rather than cutting between separately generated shots or blending their decoded frames.

## Tested setup

A contributor tested a two-part singing shot on a 16 GB Intel Arc Pro B50 with ComfyUI 0.45.0, [ComfyUI-H3-Motion-Context](https://github.com/NikoDemon80/ComfyUI-H3-Motion-Context) by NikoDemon80, H3 Ref2VA INT8 ConvRot, and **8-step Turbo v1.1 at native 704×1248, 24 fps**. The two raw renders were 175 and 209 frames; the finished shot was **345 frames (14.375 s)**. This is a verified example, not a maximum resolution, guaranteed memory fit, or a 30-second result.

Keep resolution and latent layout identical across the chain. See [MiniMax H3 resolution and Turbo quality](../../../README.md#minimax-h3-resolution-and-turbo-quality) for the exact Turbo preset and the contributor's comparisons. Those settings can be used without chaining.

## Carry the latent, not the MP4

1. Plan a single camera move across the segments. Keep the reference images and framing intent consistent, reserving the final hold or end pose for the last segment. Start with two renders, and review the join before adding a third.
2. Render the opener with `MiniMaxH3MotionContext` in the graph (no predecessor). Save the **raw paired AV latent** from the same sampling output that feeds decode, using `MiniMaxH3MotionContextSaveLatent`. Keep the graph and the full decoded picture too.
3. On each continuation, use `MiniMaxH3MotionContextLoadLatent` to load the immediate predecessor, then feed it to `MiniMaxH3MotionContext.context_latent` with `context_length=22` and `geiru_drop=True`. Use a **positive** `clip_index` even if you supply the exact latent filename; index `0` means "no parent." Feed the new shot's positive conditioning and initial latent into Motion Context, and send the resulting conditioning and latent to the guider and sampler. Wire Motion Context's `trim_frames` and `geiru_drop` outputs to Save Latent's `pin_frames` and `geiru_drop` inputs, and verify the saved continuation reports `22` and `17`, respectively. Save its raw AV latent before trimming decoded frames so it can be used by the next render.
4. For the trim convention tested here, use `MiniMaxH3MotionContextTrim` on the decoded continuation with `trim_frames` and `geiru_drop` wired from Motion Context, `match_tail=True` and `last_clip=True`. This discards the 22-frame held head but keeps the full tail. In assembly, drop the last **17 frames** of each clip that has a successor; the successor supplies a new version of that span. Do not drop the 17 frames in both places. Do not trim the tail of the last clip unless editorially needed.

## Lock vocal conditioning separately (optional)

The bundled anchored-audio guide and a frozen audio latent are not the same. A guide can leave the model free to produce syllable-like mouth movement. In the tested choir clip, the continuation sampled the picture against an isolated, time-aligned vocal track that was frozen in the audio latent. The mix used for playback was still the original song.

- Slice the vocal stem at the continuation's **raw** start: `kept_song_start_frame - 22`, not the first displayed frame. At 48 kHz and 24 fps there are 2,000 samples per video frame. The worked example joins at song frame 158, so raw frame 0 begins at song frame 136 (sample 272,000). Cover the whole raw continuation; stage lookahead from the same timeline if required by the VAE (the example used two extra video frames), and verify the encoded latent length.
- Wire `LoadAudio` and the H3 audio VAE to `VAEEncodeAudio`, then use `SetLatentNoiseMask` with a zero-valued `SolidMask`. Feed this into `LTXVConcatAVLatent.audio_latent`. On the tested ComfyUI version, this node also accepts H3's nested AV latent on `video_latent`: use the output from Motion Context here to keep the picture and its mask while replacing the audio stream. Feed the result to the sampler and keep Motion Context's positive conditioning. This replaces the audio stream after Motion Context; it does not replace the held picture or require its audio-release behavior. Don't also put a competing `AddGuide` audio anchor in this branch.
- Verify after sampling that the held picture and frozen audio are unchanged apart from numerical roundoff. Check the mouths against the original mix in playback; agreement in the latents proves the lock, not that every singer convincingly follows the phrase.

## Budget the timeline and verify the edit

Use the `17k+5` raw frame grid at 24 fps and budget **39 raw frames per join** in this recipe: 22 held at the successor head, 17 rebuilt at the predecessor tail. The worked example keeps `175 − 17 = 158` frames from the opener and `209 − 22 = 187` from the continuation. Two 243-frame renders would yield **447 frames / 18.625 s**; three would yield **651 frames / 27.125 s** before editorial trims. These are planning examples, not validated runs at this resolution. For a literal 20 or 30 seconds you need more raw frames; verify longer renders on your setup before relying on them.

Use `ffprobe` to count decoded frames and check fps and resolution. Assemble the keep ranges and take the final audio as **one unbroken excerpt** of the original mix, at the exact frame-derived sample boundaries. Check the decoded join and the actual end beat at playback speed, including camera path, grade and mouth closure. Keep the graph, original MP4s and paired AV latents so a later continuation never has to reverse-engineer the previous clip.
