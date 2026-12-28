"""ONNX 推論工作階段：優先走 Apple 神經引擎（CoreML），失敗退回 CPU。

實測（Mac mini）：IS-Net 1024² 每格 CPU 2 執行緒 2.1–2.6 秒 → CoreML NeuralNetwork/ALL 0.35–0.38 秒，輸出最大差 0.0008；
PP-HumanSeg 192² 12 → 4 毫秒。CoreML 不吃 CPU 核，降載時不推高負載。首次編譯約 10 秒，編譯結果存快取夾，之後 0.5 秒。
環境變數：BEATCUT_ORT=cpu 強制 CPU；BEATCUT_COREML_CACHE 改快取夾；BEATCUT_THREADS 為 CPU 退回時的執行緒數（預設 2）。
"""
import os
import sys

CACHE = os.environ.get('BEATCUT_COREML_CACHE') or os.path.expanduser('~/Library/Caches/beatcut_coreml')
_warned = set()


def providers():
    """回傳 (providers 清單, 說明字)；供測試與紀錄用。"""
    if os.environ.get('BEATCUT_ORT', '').lower() == 'cpu':
        return ['CPUExecutionProvider'], 'cpu(forced)'
    if sys.platform != 'darwin':
        return ['CPUExecutionProvider'], 'cpu'
    os.makedirs(CACHE, exist_ok=True)
    opts = {'ModelFormat': 'NeuralNetwork', 'MLComputeUnits': 'ALL', 'ModelCacheDirectory': CACHE}
    return [('CoreMLExecutionProvider', opts), 'CPUExecutionProvider'], 'coreml'


def session(model):
    """建立 InferenceSession；CoreML 建不起來（模型不支援、系統暫存夾不可寫等）印 WARN 並退回 CPU，不吞錯：CPU 也失敗就照常拋出。"""
    import onnxruntime as ort
    so = ort.SessionOptions()
    so.intra_op_num_threads = int(os.environ.get('BEATCUT_THREADS', '2'))
    prov, how = providers()
    if how == 'coreml' and 'CoreMLExecutionProvider' in ort.get_available_providers():
        try:
            return ort.InferenceSession(model, so, providers=prov)
        except Exception as e:  # 退回 CPU 要留痕
            key = os.path.basename(model)
            if key not in _warned:
                _warned.add(key)
                print(f'WARN CoreML 建立失敗，{key} 退回 CPU：{type(e).__name__}: {str(e)[:160]}', file=sys.stderr)
    return ort.InferenceSession(model, so, providers=['CPUExecutionProvider'])
