# Production guidance

## Choose the musical treatment

Describe the sound before choosing instruments. Low register, short articulation, slow harmonic motion and dark reverb can all contribute to a restrained sound. Compare active passages at matched loudness. If the result is too bright, reconsider instrument, register and articulation before filtering the whole mix.

- For a singable lead, draw on mc-melody and SJY051. Try a two-bar motif, alternating long and short notes, 20–35% rests, a rebound after wide leaps and variation on the third statement. Try a single climax 65–80% through the passage, adjusting for picture. Simplify a wandering lead. Add subtle tempo delay and shared reverb if it sounds dry.
- For rapid cuts, try ostinatos, chord stabs and foley, saving a memorable phrase for the ending. For slower shots, build through layering, register and space. Carry elements across transitions. Keep drums and bass moving through minor cuts.
- For expressive leads, use a new performance or write with multiple articulations, velocity layers and round robins. Avoid stitching a solo from repeated transpositions of one recording. Preserve the phrasing of licensed supporting loops. Prefer native chord stems from the same ensemble. Alternate independent leads.
- For electronic textures, design oscillators, envelopes, filters, noise, sub bass and space alongside real instruments. Avoid copying identifiable melodies, audio logos, recordings or signature timbres.

## Check samples

See the [library credits](../README.md) for brass, percussion, piano, bass, cello, guitar and room responses. Check each file’s license, version and attribution requirements. Use algorithmic reverb if rights are unclear. Plate responses may require credit. Never redistribute raw samples or third-party manuals.

Measure stable single notes with librosa.yin. Pass the measured note to arrange.shift_to_note(sample, actual_note, target_note, allowed_pitch_classes) without adding another octave correction. Update allowed pitches as harmony changes. Prefer shifts within two semitones, with a four-semitone maximum. Keep phrases within three semitones and a tempo ratio of 0.80–1.25, ideally close to native speed. Run arrange.chroma_compatibility_score on aligned tonal stems, then audition flagged beats. Semitones, tritones and passing notes require harmonic context.

## Time effects

Compare each event with nearby strong beats at t0 + n × 60/BPM. Adjust the pickup or section length if the groove survives. For offbeat actions, use a separate effect or leave space. Distinguish onset, acceleration, peak and stop for continuous motion.

Subtract the time to the perceived sound peak from the visual event time to place the onset. A lid snap may need a brief transient and low resonance. A slide may use filtered noise and a pan. Vary material and distance. Avoid generic bleeps. Compensate perceived loudness during filter sweeps. Check key frames and replay the surrounding seconds at normal speed.

## Mix and revise

Set stem gain, resolve frequency masking, adjust stereo placement and mono bass, establish shared space, compress the bus lightly, then control loudness and true peak. Use studio_mixer as needed. Protect transients and tails. Separate kick and bass roles. Reduce competing midrange and dense parts under speech. Check on a phone or in mono. Avoid excessive compression and repeated normalization.

Fix balance in the mix. Replace a stiff lead while keeping approved rhythm and bookends. Move an effect’s peak to correct sync. Remove accents that interrupt phrasing. Rework section lengths when the reference groove conflicts with the edit. Keep the better-sounding version even if another measures closer. Test uncertain listening capability with anonymous audio, hiding filenames, parameters and answers.
