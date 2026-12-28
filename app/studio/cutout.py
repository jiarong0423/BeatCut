"""OpenCV edge work after the model: snap the mask to real edges, clean leaked background colour, follow motion."""
import cv2
import numpy as np


def disc(r):
    r = max(int(round(r)), 1)
    return cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1))


def around(image, sure, sigma):
    """Average colour of the sure pixels nearby. A wide blur, so a quarter of the size is plenty."""
    k = 0.25 if sigma >= 8 else 1.0
    h, w = sure.shape
    part = sure.astype(np.float32)
    low = image * part[..., None]
    if k < 1:
        size = (max(round(w * k), 1), max(round(h * k), 1))
        low, part = cv2.resize(low, size, interpolation=cv2.INTER_AREA), cv2.resize(part, size, interpolation=cv2.INTER_AREA)
    part = cv2.GaussianBlur(part, (0, 0), sigma * k)
    low = cv2.GaussianBlur(low, (0, 0), sigma * k) / np.maximum(part, 1e-4)[..., None]
    if k < 1:
        low, part = cv2.resize(low, (w, h)), cv2.resize(part, (w, h))
    return low, part > 1e-3


def refine(frame, mask, radius=22, eps=1e-4):
    """Pull the model's mask onto the real edges. Colour guided filter (He, Sun, Tang 2010): solved at half size, applied at full size.
    Beat colour sampling, GrabCut and the grey version on pictures with a known answer (tests/edge_bench.py)."""
    h, w = mask.shape
    r = max(round(radius * max(h, w) / 1920 / 2), 1)
    small = cv2.resize(frame, (max(w // 2, 1), max(h // 2, 1)), interpolation=cv2.INTER_AREA).astype(np.float32) / 255
    m = cv2.resize(mask, (small.shape[1], small.shape[0]), interpolation=cv2.INTER_AREA)
    box = lambda x: cv2.blur(x, (2 * r + 1, 2 * r + 1))
    mean, level = box(small), box(m)
    share = box(small * m[..., None]) - mean * level[..., None]
    c = {(i, j): box(small[..., i] * small[..., j]) - mean[..., i] * mean[..., j] + eps * (i == j) for i in range(3) for j in range(i, 3)}
    xx, xy, xz, yy, yz, zz = (c[k] for k in ((0, 0), (0, 1), (0, 2), (1, 1), (1, 2), (2, 2)))
    k0, k1, k2 = yy * zz - yz * yz, xz * yz - xy * zz, xy * yz - xz * yy                      # 3 x 3 solve, written out
    k3, k4, k5 = xx * zz - xz * xz, xy * xz - xx * yz, xx * yy - xy * xy
    det = np.maximum(xx * k0 + xy * k1 + xz * k2, 1e-14)
    p, q, t = share[..., 0], share[..., 1], share[..., 2]
    slope = np.dstack([k0 * p + k1 * q + k2 * t, k1 * p + k3 * q + k4 * t, k2 * p + k4 * q + k5 * t]) / det[..., None]
    rest = level - (slope * mean).sum(-1)
    slope, rest = cv2.resize(box(slope), (w, h)), cv2.resize(box(rest), (w, h))
    out = (slope * (frame.astype(np.float32) / 255)).sum(-1) + rest
    return np.clip((out - 0.25) / 0.5, 0, 1).astype(np.float32)


def bounced(image, alpha, back, s):
    """A green or blue screen also lights the person. Near the outline, no channel of the screen's colour may stand above the other two."""
    way = int(np.argmax(back))
    others = [k for k in range(3) if k != way]
    if way == 0 or back[way] < 60 or back[way] < 1.5 * back[others].max():
        return image                                            # an ordinary room: leave the colours alone
    deep = cv2.distanceTransform((alpha > 0.5).astype(np.uint8), cv2.DIST_L2, 5)
    near = np.clip((1.7 - deep / (190 * s)) / 0.7, 0, 1) * (alpha > 0.01)      # full strength near the outline, none in the middle: prints on a shirt stay
    out = image.copy()
    out[..., way] -= np.maximum(image[..., way] - image[..., others].max(-1), 0) * near
    return out


def box_of(mask, room):
    """The part of the picture that holds the mask, with room around. None when the mask is empty."""
    rows, cols = np.flatnonzero(mask.any(1)), np.flatnonzero(mask.any(0))
    if not len(rows):
        return None
    room, (h, w) = int(room), mask.shape
    return slice(max(rows[0] - room, 0), min(rows[-1] + 1 + room, h)), slice(max(cols[0] - room, 0), min(cols[-1] + 1 + room, w))


def clean_colour(frame, alpha):
    """Take the old background's colour out of the person's edge; the inside of the person is not changed."""
    s = max(frame.shape[:2]) / 1920
    here = box_of(alpha > 0.01, 60 * s)
    if here is None:
        return frame
    part = alpha[here]
    far = lambda x: cv2.distanceTransform(x.astype(np.uint8), cv2.DIST_L2, 5)
    core = far(part > 0.97) > 14 * s
    back = far(part <= 0.03) > 3 * s
    edge = ~core & (part > 0.01)
    if core.sum() < 50 or back.sum() < 50 or not edge.any():
        return frame
    image = frame[here].astype(np.float32)
    fore, ok_f = around(image, core, 20 * s)
    behind, ok_b = around(image, back, 14 * s)
    edge &= ok_f & ok_b
    f, b, p = fore[edge], behind[edge], image[edge]
    way = b - f
    leak = np.clip(((p - f) * way).sum(1) / np.maximum((way ** 2).sum(1), 200), 0, 1)
    out = image.copy()
    k = (leak * np.clip(far(~core)[edge] / (6 * s), 0, 1))[:, None]
    out[edge] = p * (1 - k) + f * k
    outside = np.ones(alpha.shape, np.uint8)                        # the background's own colour, from the whole picture
    outside[here] = back
    done = frame.copy()
    done[here] = np.clip(bounced(out, part, np.float32(cv2.mean(frame, outside)[:3]), s), 0, 255).astype(np.uint8)
    return done


class Follow:
    """Moves the last alpha along with the picture (DIS optical flow), so edges stay calm without ghosting."""

    def __init__(self):
        self.flow = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_FAST)
        self.grey = self.alpha = None

    def carry(self, frame):
        """The previous alpha as it should look on this frame, or None after a cut."""
        h, w = frame.shape[:2]
        k = 360 / min(h, w)
        grey = cv2.cvtColor(cv2.resize(frame, (round(w * k), round(h * k)), interpolation=cv2.INTER_AREA), cv2.COLOR_RGB2GRAY)
        old, self.grey = self.grey, grey
        if old is None or old.shape != grey.shape or self.alpha is None or self.alpha.shape != (h, w):
            return None
        move = self.flow.calc(grey, old, None)
        y, x = np.mgrid[0:grey.shape[0], 0:grey.shape[1]].astype(np.float32)
        back = cv2.remap(old, x + move[..., 0], y + move[..., 1], cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        if np.abs(back.astype(np.float32) - grey).mean() > 14:
            return None
        big = cv2.resize(move, (w, h)) / np.float32((k, k))
        y, x = np.mgrid[0:h, 0:w].astype(np.float32)
        return cv2.remap(self.alpha, x + big[..., 0], y + big[..., 1], cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)

    def keep(self, alpha):
        self.alpha = alpha
        return alpha
