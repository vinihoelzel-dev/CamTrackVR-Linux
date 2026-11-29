import numpy as np

from camtrackvr.core import types as T
from camtrackvr.core.filtering import TrackerFilterBank


def test_filter_rejects_nonfinite():
    bank = TrackerFilterBank()
    sample = T.TrackerSample(
        tracker_id=1,
        role=T.TrackerRole.HIP,
        position=np.array([np.nan, 0.0, 0.0]),
        rotation_matrix=np.eye(3),
        euler_deg=np.zeros(3),
    )
    result = bank.update([sample], now=1.0)
    assert not result.samples[1].valid
