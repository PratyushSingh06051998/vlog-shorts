"""setup check: every library loads and both face models run"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import numpy as np
import captions, effects, faster_whisper, media, thumb, tracking  # noqa: F401
t = tracking.Tracker(Path(__file__).resolve().parent.parent / "assets/models")
t._load()
t.det.setInputSize((320, 320))
t.det.detect(np.zeros((320, 320, 3), np.uint8))
t.mouth(np.zeros((320, 320, 3), np.uint8), 100, 100, 90, 110)
tracking.close()
print("ok")
