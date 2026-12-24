# 0006 · Check original audio before estimating low-change edits

Status — Accepted

## Context

[ADR 0005](0005-redundancy.md) separates repeated sequences from long
holds. A steady picture can accompany a conversation or a faint sound.
A visual estimate alone can overstate what a creator would be willing to
remove. [Issue 11](https://github.com/kurok/pyvidsort/issues/11) also
identifies the risk of losing audio. Comparing different soundtracks and
auditioning them interactively remain separate work.

## Decision

Offer an optional `redundancy --audio` pass after visual matching. Keep
the LRF policy for selecting holds. Use the original for sound because
a proxy can omit, mix or alter tracks. Recheck the catalog identity with
the existing descriptor guard. Require one mono or stereo track. Report
absent audio as `no_track`. Treat unsupported layouts, incomplete reads,
timestamp gaps and interrupted work as unknown. Neither state contributes
to audio-aware savings.

Decode only selected holds with a single FFmpeg worker. Request signed
16-bit PCM at 48 kHz in chunks up to 24 seconds. Allow up to 250 ms of
preroll for decoder priming and retain the relative timestamps. Check
coverage against the expected samples. Charge one file length per seek to
the cooperative input budget. This upper bound differs from actual disk
traffic. Honor pause, time, free-space and duty limits between work units.

Keep channels separate to avoid cancellation. Measure each 480 ms block
and its final partial block using the following priority order.

1. Low-pass and decimate each channel to 16 kHz. Pass consecutive 32 ms
   frames to [Silero VAD Lite](https://pypi.org/project/silero-vad-lite/).
   Carry detector state across chunks and reset it between holds. Use
   the maximum channel score per frame. Three scores of at least 0.55
   or one of at least 0.90 indicate likely speech.
2. Check for narrow spectral peaks between 625 Hz and 8 kHz against
   neighboring bins in a Hann-windowed spectrum. Two frames at least
   17 dB above their neighbors and −78 dBFS, or one at least 22 dB above
   and −68 dBFS, flag a tone. A frame over −60 dBFS and 10 dB above
   median frame power flags a transient. These checks protect quiet cues
   that can escape an average-level threshold.
3. Label near-silence only when the loudest channel is at most −50 dBFS
   RMS, the sample peak is at most −36 dBFS and the voice score is below
   0.20. A tone or transient overrides this label.
4. Flag other sound when the peak reaches −12 dBFS, RMS reaches −25 dBFS
   or rises at least 10 dB above the hold's 20th percentile, or the voice
   score reaches 0.20. Treat the remainder as ambience.

Merge adjacent blocks with the same class and cue. Store timestamps,
levels and peak voice score in the schema 2 signatures table under
`audio:holds`. The cache key covers algorithm revision, detector and FFmpeg
versions, source identity, channels and selected intervals. Replace only a
completed clip's previous entry. Never save samples, spectra or transcripts
in the catalog. No migration is needed. Earlier versions ignore this mode.

Intersect each near-silent run with the visual hold after keeping three
seconds at each visual edge and half a second at each quiet edge. Require
at least two seconds left. Estimate at the original average byte rate,
exclude protected holds and keep the visual estimate as a separate baseline.
The repeated-sequence comparison remains visual. Nothing authorizes an edit.

## Alternatives and consequences

Analyzing every soundtrack would increase I/O. Mixing to mono could lose
out-of-phase sound. A simple loudness threshold can miss faint calls and
alarms. Local voice activity detection avoids transcription, uploads and
a mandatory dependency for inventory. The optional binary package limits
platform support. Wind, music and machinery can trigger false positives.
Brief, masked or very soft signals can be missed. An acoustic event does
not establish creative value. Listen to the original before any decision.

## Verification

[Audio tests](../../tests/test_audio.py) cover conflicting preview audio, evidence
boundaries, cache reuse, interruption and source identity. Follow the
[local benchmark](../results/test-history.md#audio-regression-and-performance-checks)
to compare fresh and cached results with the same visual selection.
