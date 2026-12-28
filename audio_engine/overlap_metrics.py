"""Research metrics on actual aligned deck contributions, not mixed audio alone."""
import numpy as np
from scipy.signal import butter, sosfilt


def overlap_activity(a, b, sr, *, band=None, threshold_db=-35, window_seconds=.1):
    """Fraction of overlap windows with both decks above an absolute RMS threshold.
    Inputs must be aligned, gain/EQ-processed contributions before summation.
    This is an activity proxy, not a perceptual collision classifier.
    """
    a,b = np.asarray(a,dtype=float),np.asarray(b,dtype=float)
    if a.shape != b.shape or a.ndim not in (1,2) or not len(a):
        raise ValueError("Expected equal nonempty aligned arrays")
    if not np.isfinite(a).all() or not np.isfinite(b).all() or sr<=0:
        raise ValueError("Invalid audio")
    if band is not None:
        sos=butter(4,band,btype="bandpass",fs=sr,output="sos")
        a,b=sosfilt(sos,a,axis=0),sosfilt(sos,b,axis=0)
    n=max(1,round(sr*window_seconds))
    threshold=10**(threshold_db/20)
    both=active_a=active_b=0
    for i in range(0,len(a),n):
        x=np.sqrt(np.mean(a[i:i+n]**2))>=threshold
        y=np.sqrt(np.mean(b[i:i+n]**2))>=threshold
        both+=int(x and y)
        active_a+=int(x)
        active_b+=int(y)
    windows=(len(a)+n-1)//n
    return {"bothActivePct":100*both/windows,"deckAActivePct":100*active_a/windows,
            "deckBActivePct":100*active_b/windows,"windows":windows,
            "thresholdDbFS":threshold_db,"windowSeconds":window_seconds}


def bass_overlap(a,b,sr):
    return overlap_activity(a,b,sr,band=(30,150))


def vocal_overlap(vocal_a,vocal_b,sr):
    if vocal_a is None or vocal_b is None:
        return {"status":"unavailable","reason":"Aligned vocal stems required"}
    return {"status":"measured_activity_proxy",**overlap_activity(vocal_a,vocal_b,sr)}
