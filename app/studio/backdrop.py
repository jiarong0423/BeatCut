"""Plain backdrops, found automatically and removed with OpenCV. No model involved.
Use chroma green #00B140 (0, 177, 64) or chroma blue #0047BB (0, 71, 187). Pink and white also work, but are not standards."""
import cv2
import numpy as np

PAPER = np.float32((250, 249, 245))
REACH = 100         # white backdrop: how far from white a pixel must be to count fully as person


def spread(colour):
    """Colour minus its grey part."""
    colour = np.asarray(colour, np.float32)
    return colour - colour.mean(-1, keepdims=True)


class Backdrop:
    """One plain colour behind the person. `split(frame)` gives (alpha 0..1, person colours without the backdrop)."""

    def __init__(self, colour):
        self.colour = np.float32(colour)
        tint = spread(self.colour)
        self.power = float(np.linalg.norm(tint))
        self.white = self.power < 26
        self.way = None if self.white else tint / self.power
        self.axes = None if self.white else np.float32([self.way, np.cross(self.way, np.float32((1, 1, 1)) / 3 ** 0.5)])      # the backdrop's way, and straight across it
        self.name = 'white' if self.white else ('green', 'pink', 'blue')[int(np.argmax([tint[1], min(tint[0], tint[2] + tint[0] * 0.8), tint[2] - tint[0]]))]

    @classmethod
    def find(cls, frame):
        """Looks along the top and the upper sides, where a person rarely is. None when it is an ordinary scene."""
        h, w = frame.shape[:2]
        t = max(min(h, w) // 25, 4)
        rim = np.concatenate([frame[:t].reshape(-1, 3), frame[:h // 2, :t].reshape(-1, 3), frame[:h // 2, -t:].reshape(-1, 3)])
        middle = np.median(rim, 0)
        same = np.abs(rim.astype(np.float32) - middle).max(1) < 40
        if same.mean() < 0.85:
            return None
        tint = float(np.linalg.norm(spread(middle)))
        texture = float(np.abs(cv2.Laplacian(cv2.cvtColor(frame[:t], cv2.COLOR_RGB2GRAY), cv2.CV_32F)).mean())
        if texture > 12 or not (tint > 42 or (tint < 26 and middle.min() > 205)):      # strong colour, or near white; grey walls are not backdrops
            return None
        return cls(rim[same].mean(0))

    def amount(self, image, plate):
        """How much backdrop is in each pixel, 0..1. `plate` is one colour, or a picture of the same size."""
        if self.white:
            return np.clip(1 - np.abs(image - plate).max(-1) / REACH, 0, 1)
        along, aside = cv2.split(cv2.transform(image, self.axes))       # colour minus grey is flat, so two directions say it all
        full = np.maximum(np.asarray(plate, np.float32) @ self.way, self.power * 0.35)
        return np.clip((along - 0.9 * np.abs(aside)) / full, 0, 1)

    def region(self, frame, s):
        """Where the person is, with room around: the rest of the picture is backdrop and needs no work."""
        k = 0.25
        low = cv2.resize(frame, None, fx=k, fy=k, interpolation=cv2.INTER_AREA).astype(np.float32)
        solid = (self.amount(low, self.colour) < 0.6).astype(np.uint8)
        count, _, stats, _ = cv2.connectedComponentsWithStats(solid, 8)
        if count < 2:
            return None
        parts = stats[1:]
        parts = parts[parts[:, cv2.CC_STAT_AREA] >= parts[:, cv2.CC_STAT_AREA].max() * 0.005]
        x0, y0 = parts[:, 0].min(), parts[:, 1].min()
        x1, y1 = (parts[:, 0] + parts[:, 2]).max(), (parts[:, 1] + parts[:, 3]).max()
        room, h, w = 48 * s, *frame.shape[:2]
        return (slice(max(int(y0 / k - room), 0), min(int(y1 / k + room), h)), slice(max(int(x0 / k - room), 0), min(int(x1 / k + room), w)))

    def plate(self, frame, s):
        """Uneven light: the backdrop's own colour, place by place. Quarter size."""
        k = 0.25
        low = cv2.resize(frame, None, fx=k, fy=k, interpolation=cv2.INTER_AREA).astype(np.float32)
        rough = (self.amount(low, self.colour) > (0.72 if self.white else 0.6)).astype(np.float32)
        light, part = cv2.GaussianBlur(low * rough[..., None], (0, 0), 60 * s * k), cv2.GaussianBlur(rough, (0, 0), 60 * s * k)
        return (light + self.colour * 0.02) / (part[..., None] + 0.02)

    def cut(self, frame):
        """(alpha 0..1, where the person is, the part of the picture there, the backdrop there, well inside the person)"""
        h, w = frame.shape[:2]
        s = max(h, w) / 1920
        here = self.region(frame, s)
        full = np.zeros((h, w), np.float32)
        if here is None:
            return full, None, None, None, None
        image = frame[here].astype(np.float32)
        plate = cv2.resize(self.plate(frame, s), (w, h))[here]
        share = self.amount(cv2.GaussianBlur(image, (0, 0), 0.5), plate)
        alpha = 1 - np.clip((share - 0.04) / (0.80 if self.white else 0.86), 0, 1)
        clear = (alpha < 0.5).astype(np.uint8)                      # backdrop-coloured spots inside the person (eyes, teeth, prints) stay
        count, blobs, stats, _ = cv2.connectedComponentsWithStats(clear, 4)
        ch, cw = clear.shape
        for n in range(1, count):
            x, y, bw, bh, area = stats[n]
            if x == 0 or y == 0 or x + bw == cw or y + bh == ch:
                continue
            at = (slice(y, y + bh), slice(x, x + bw))
            spot = blobs[at] == n
            off = np.abs(image[at][spot] - plate[at][spot]).mean(0).max()           # a real gap shows the backdrop's own colour
            if area < h * w * (0.004 if self.white else 0.0002) or off > 30:
                alpha[at][spot] = 1
        count, blobs, stats, _ = cv2.connectedComponentsWithStats((alpha > 0.5).astype(np.uint8), 8)
        if count > 1:                                               # specks on the backdrop go
            big = stats[:, cv2.CC_STAT_AREA] >= stats[1:, cv2.CC_STAT_AREA].max() * 0.01
            big[0] = False
            alpha = alpha * cv2.dilate(big.astype(np.uint8)[blobs], np.ones((2 * int(12 * s) + 3,) * 2, np.uint8))
        deep = cv2.distanceTransform((alpha > 0.5).astype(np.uint8), cv2.DIST_L2, 5) > 20 * s
        alpha[deep] = 1                                             # well inside the person nothing is see-through: lips stay pink on pink
        full[here] = alpha
        return full, here, image, plate, deep

    def alpha(self, frame):
        """Only the mask: a good deal quicker than split()."""
        return self.cut(frame)[0]

    def split(self, frame):
        full, here, image, plate, deep = self.cut(frame)
        out = frame.astype(np.float32)
        if here is None:
            return full, out
        alpha, s = full[here], max(frame.shape[:2]) / 1920
        person = (image - plate * (1 - alpha[..., None])) / np.maximum(alpha[..., None], 0.08)      # take the backdrop out of mixed pixels
        if not self.white:                                          # light bounced from the backdrop onto the edge
            along, aside = cv2.split(cv2.transform(person, self.axes))
            near = cv2.GaussianBlur((alpha < 0.5).astype(np.float32), (0, 0), 16 * s)
            person -= (np.maximum(along - 0.9 * np.abs(aside), 0) * np.clip(near * 6, 0, 1) * ~deep)[..., None] * self.way
        out[here] = np.clip(person, 0, 255)
        return full, out


def on_paper(alpha, person):
    """Person on paper white. Tiny gaps (between strands of hair) take the colour around them, so no white speck shows through an effect."""
    behind = np.broadcast_to(PAPER, person.shape)
    count, blobs, stats, _ = cv2.connectedComponentsWithStats((alpha < 0.5).astype(np.uint8), 4)
    small = 1 + np.flatnonzero(stats[1:, cv2.CC_STAT_AREA] < alpha.size * 0.0012)
    if len(small):
        reach = 31 * max(alpha.shape) / 1920
        hole = cv2.dilate(np.isin(blobs, small).astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
        weight = (alpha > 0.95).astype(np.float32)
        around = cv2.GaussianBlur(person * weight[..., None], (0, 0), reach) / (cv2.GaussianBlur(weight, (0, 0), reach)[..., None] + 1e-4)
        behind = np.where(hole[..., None], around, behind)
    return np.clip(behind + (person - behind) * alpha[..., None], 0, 255).astype(np.uint8)
