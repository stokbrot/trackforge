import numpy as np
from PIL import Image

from trackforge.walk import compass_to_dir, dir_to_compass, equirect_to_persp
from trackforge.geo import Geo


def test_pano_crop_points_at_requested_heading():
    W, H = 720, 360
    pano = np.zeros((H, W, 3), np.uint8)
    # panorama centre column = compass 100°, red stripe at compass 160° (60° right of centre)
    col = int((0.5 + 60 / 360) * W)
    pano[:, col - 2:col + 3] = (255, 0, 0)
    view = np.asarray(equirect_to_persp(Image.fromarray(pano), 160 - 100, 60, 200, 100))
    red = np.where(view[50, :, 0] > 200)[0]
    assert len(red) and abs(red.mean() - 100) < 4


def test_compass_roundtrip():
    g = Geo("EPSG:25833", (440000, 5667000))
    for c in (0, 45, 179, 300):
        d = compass_to_dir(g, 100.0, 200.0, c)
        assert abs(((dir_to_compass(g, 100.0, 200.0, d) - c) + 180) % 360 - 180) < 1e-6
