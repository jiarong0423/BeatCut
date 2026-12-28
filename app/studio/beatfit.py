"""卡點：量音樂速度，把每個定格的長度微調幾格，讓下一個定格剛好落在拍子上。只動定格，不動說話的段落，所以不會剪到字。"""
import numpy as np

RATE, HOP, SIZE = 22050, 256, 1024


def tempo(samples):
    """單聲道 22050 Hz → (每分鐘幾拍, 第一拍在第幾秒, 把握)。把握＝拍點上的力道是平均的幾倍；太短或沒有鼓點回 None。
    可能差一倍（144 量成 72），拍點還是對的。"""
    samples = np.asarray(samples, np.float32)
    if len(samples) < RATE * 6:
        return None
    window = np.hanning(SIZE).astype(np.float32)
    frames = np.lib.stride_tricks.sliding_window_view(samples, SIZE)[::HOP]
    loud = np.concatenate([np.log1p(20 * np.abs(np.fft.rfft(frames[i:i + 2000] * window, axis=1))) for i in range(0, len(frames), 2000)])
    rise = np.maximum(np.diff(loud, axis=0), 0).sum(axis=1)
    if rise.std() < 1e-3:
        return None
    rise = np.maximum(rise - np.convolve(rise, np.ones(87) / 87, mode='same'), 0) / rise.std()
    rise = rise + np.append(rise[1:], 0) * 0.5
    fps, best = RATE / HOP, (-1.0, 0.0, 0.0)
    for step, tempos in ((2, np.arange(70, 180, 0.25)), (1, None)):              # 先粗找，再在附近細找
        for bpm in tempos if tempos is not None else np.arange(best[1] - 0.3, best[1] + 0.3, 0.02):
            beat = 60 / bpm * fps
            at = np.arange(int(len(rise) / beat) - 1) * beat
            starts = np.arange(0, beat, step)
            power = rise[(starts[:, None] + at[None]).astype(int)].mean(axis=1)
            k = int(power.argmax())
            if power[k] > best[0]:
                best = (float(power[k]), float(bpm), float(starts[k] / fps))
    return round(best[1], 2), round(best[2] + SIZE / 2 / RATE, 3), round(best[0] / max(float(rise.mean()), 1e-6), 1)


def fit(rows, beat, low):
    """rows＝[[長度格數, 是不是定格, 定格最長幾格]]，beat＝一拍幾格（可以有小數），low＝定格最短幾格。
    回傳 (每段新的長度, 第一個定格在第幾格)。沒有定格就原樣、None。拍子從第一個定格開始數。"""
    out, first, at = [r[0] for r in rows], None, 0
    for i, (length, still, most) in enumerate(rows):
        if still:
            first = at if first is None else first
            rest = 0
            for later, other, _ in rows[i + 1:]:                                # 到下一個定格之前還有多長
                if other:
                    break
                rest += later
            ends = [round(n * beat) + first - at - rest for n in range(int((at - first + rest) / beat), int((at - first + rest + most) / beat) + 2)]
            ends = [e for e in ends if low <= e <= most]
            if ends:
                out[i] = min(ends, key=lambda e: abs(e - length))
        at += out[i]
    return out, first
