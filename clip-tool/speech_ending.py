"""Conservative acoustic check on a proposed spoken out-point."""
import numpy as np


def pitch_contour(samples, rate):
    # Use voiced frames only. Compare this speaker's late pitch to their own
    # earlier pitch inside the same phrase; the absolute pitch is irrelevant.
    width, hop = int(.045 * rate), int(.015 * rate)
    low, high = int(rate / 450), int(rate / 65)
    values = []
    for i in range(0, len(samples) - width + 1, hop):
        frame = samples[i:i+width].astype(float)
        frame -= frame.mean()
        if np.sqrt(np.mean(frame ** 2)) < .004:
            continue
        corr = np.correlate(frame, frame, mode="full")[width-1:]
        energy = np.r_[0., np.cumsum(frame ** 2)]
        lags = np.arange(low, high+1)
        denom = np.sqrt(energy[width-lags] * (energy[-1]-energy[lags]))
        score = corr[lags] / np.maximum(denom, 1e-12)
        peaks = np.flatnonzero((score[1:-1] > score[:-2]) & (score[1:-1] >= score[2:])) + 1
        if len(peaks):
            strong = peaks[score[peaks] >= max(.72, .94 * max(score[peaks]))]
            if len(strong):
                values.append((i/rate, rate/lags[strong[0]]))
    if len(values) < 8 or values[-1][0]-values[0][0] < .16:
        return None
    pitches = np.array([f for _,f in values])
    n = max(3,len(values)//3)
    return float(12*np.log2(np.median(pitches[-n:])/np.median(pitches[:n])))


def ending(audio, rate, word_end, next_word):
    # Whisper times give a search window. Use measured quiet to place the cut.
    # Never move past the next aligned word or extend into another phrase.
    for start, stop in audio.sil:
        if start > word_end + .25:
            break
        if start < word_end - .16:
            continue
        quiet = min(stop, next_word) - max(start,word_end)
        if quiet < .38:
            continue
        edge = int(start*rate)
        change = pitch_contour(audio.A[max(0,edge-int(.55*rate)):edge],rate)
        cut = min(start+.32, min(stop,next_word)-.05)
        if change is not None and change > 1.5:
            return cut, "Voice rises into this pause; check the next phrase for a more settled ending"
        if quiet < .75 and (change is None or change > -1.0):
            return cut, "Short pause without a clear falling cadence; check the following phrase"
        return cut, None
    return word_end, "No sustained quiet after the word; look ahead for the next completed spoken phrase"
