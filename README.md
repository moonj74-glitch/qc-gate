# QC Gate

Read-only quality checks on finished videos: ffprobe stream info, EBU R128
integrated loudness + true peak (ffmpeg ebur128), black picture, where the sound stops, and a full decode pass
(`-xerror`). Writes one Notes-Rule QC note into the folder; never modifies
videos.

## Verdicts and exit status

- `PASS` (exit 0): probe and full decode succeeded, integrated loudness and true
  peak were measured, and true peak is at or below the ceiling.
- `FAIL` (exit 1): probe or decode failed, the file has no picture (`no_picture`; a cover image does
  not count), or true peak is above the ceiling.
  Also `FAIL`: the picture is black from start to end (`picture_all_black`), the picture stops before the sound
  (`picture_ends_early`), or the sound track a player picks is silent while another one has sound (`main_soundtrack_silent`).
- `INCOMPLETE` (exit 2): a required measurement/check is missing or could not
  complete, including an empty scan. This is not a pass.

A video with no soundtrack, or a soundtrack that is silent all the way through, is
`INCOMPLETE` and the note says which. If the videos are meant to have no sound, add
`--silent-ok`: silence then passes, and any sound is a `FAIL`.
Every sound track in the file is measured, not only the first. The loudest numbers count.

Two checks that return `INCOMPLETE` give the times: sound that stops long before the
picture (`sound_ends_early`: more than 10 seconds, or a quarter of a short video) and one long black stretch
(`long_black_picture`: more than 5 seconds). If it is meant to be so, run it again with `--quiet-end-seconds 20` or
`--black-seconds 20`. The note always says where the sound stops and where the picture ends.

Other `INCOMPLETE` reasons ask for review, not automatic rejection. Check a stereo side that goes silent, repeated flat peaks,
an unusually sharp sample jump, or abrupt internal mutes of at least half a second on the main soundtrack.
Pauses also present in the matching master do not trigger the mute warning.
Still pictures and a last picture held for up to 20 seconds while the song ends are allowed. Check a picture that stops earlier and
never moves again (`possible_frozen_picture`). `frame_timing_slip` means a few frames carry the same time: every frame was read and the
video plays, but the cut can be exported again for a clean file.
`picture_starts_late` means the sound begins more than a second before the first picture. `sound_starts_late` means the picture
begins more than a second before there is any sound in the file, so listen whether the opening is meant to be silent. `sound_cancels_in_mono` means left and right are
opposites, so a phone with one speaker plays almost nothing. Also check sideways display metadata (which can be intentional on a phone),
or conflicting progressive H.264 and constant container frame rates. The drift check compares repeated strong flashes
with sound/silence transitions, not lips with singing. These are warning signs, not a guarantee that every fault is caught.
Without `--master`, a cut ending or a gap can still pass.

## Is the whole song there?

Name the finished song and every video in the folder is compared with it. Check one song at a time:

```
py -m qc_gate scan --folder C:\...\renders --match "Hold On" --master "C:\...\Hold On.wav"
```

The note says where the song starts in the video, or which part of it is missing (`part_of_the_song_is_missing`, a `FAIL`).
An opening, credits or an outro around the song do no harm, nor does a softer or louder mix. Another recording or a clearly
different version should come out as `INCOMPLETE` (`not_the_same_recording_as_the_master`): use the version that belongs in the video. It compares
loudness over time, ten times a second, as a whole and beat by beat in the bass, the middle and the high sounds. That tells his songs and
their versions apart; it is not proof of identity. The comparison also checks for opposing changes in sound brightness
and joins missing notes across rests of up to 0.4 seconds in the master, and across longer rests when half a second of notes or more is missing in a row. It can miss isolated gaps under half a second, the last quiet end of a fade,
a small edit such as one changed word, bad sound, or lips that are out of step.

The default true-peak ceiling is **-1.0 dBFS**. It must be a finite number: "nan" or "inf" is refused (exit 2), because either would let every true peak pass.
The ceiling is explicit:

```
py -m qc_gate scan --folder C:\...\renders [--out NOTE.md] [--json] [--true-peak-ceiling-dbfs -1.0]
```

Default note: `NOTES - QC Gate - <date>.md` in the scanned folder. Notes carry
per-file status/reasons, integrated loudness, true peak, decode result, the
ceiling, and overall status. PASS does not judge integrated loudness against an
artistic target; that target remains a separate decision.

## Tests

```
py -m pytest tests/ -q
```

Fake-runner and CLI-exit tests plus a real-ffmpeg test on a synthetic tone
(skipped if ffmpeg is absent). No paid APIs, no real media.

Vibe Computer Code
