"""聽寫模型載入（唯一入口）：模型名、路徑、beam 都來自同目錄 asr.json 的角色設定，程式不寫死。

用法：
    import asr
    model, opts = asr.load('source')          # 角色：source（原片）、film（成片）、batch（大量轉錄）
    model.transcribe(x, beam_size=opts['beam'], ...)
模型檔不存在就丟 RuntimeError（訊息以 ERROR 開頭），不靜默退回別的模型。
"""
import json
import os
import site
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG = os.path.join(HERE, 'asr.json')


def role(name, config=CONFIG):
    """回傳角色設定（合併模型設定）：{'role','model','path','compute_type','beam','detect_beam'}。"""
    with open(config, encoding='utf-8') as f:
        cfg = json.load(f)
    if name not in cfg.get('roles', {}):
        raise RuntimeError(f"ERROR 聽寫角色不存在：{name}（asr.json roles 有 {sorted(cfg.get('roles', {}))}）")
    r = cfg['roles'][name]
    if r.get('model') not in cfg.get('models', {}):
        raise RuntimeError(f"ERROR 聽寫角色 {name} 指到不存在的模型：{r.get('model')}")
    m = cfg['models'][r['model']]
    beam = int(r.get('beam', 0))
    if beam < 1:
        raise RuntimeError(f'ERROR 聽寫角色 {name} 的 beam 必須 ≥1：{r.get("beam")}')
    path = os.path.expanduser(m['path'])
    if os.sep in path and not os.path.isfile(os.path.join(path, 'model.bin')):
        raise RuntimeError(f'ERROR 聽寫模型檔不存在：{path}/model.bin（角色 {name}；見 asr.json）')
    return {'role': name, 'model': r['model'], 'path': path, 'compute_type': m.get('compute_type', 'int8'),
            'beam': beam, 'long_beam': int(r.get('long_beam', beam)), 'detect_beam': int(r.get('detect_beam', 1))}


def here(name, config=CONFIG):
    """這個角色的模型在不在這台電腦（只查，不下載）。"""
    try:
        opts = role(name, config)
    except RuntimeError:
        return False
    if os.sep in opts['path']:
        return True
    hub = os.environ.get('HF_HUB_CACHE') or os.path.join(os.environ.get('HF_HOME', os.path.expanduser('~/.cache/huggingface')), 'hub')
    found = os.path.join(hub, 'models--Systran--faster-whisper-' + opts['path'], 'snapshots')
    return os.path.isdir(found) and any(os.path.isfile(os.path.join(found, d, 'model.bin')) for d in os.listdir(found))


def load(name, threads=None, config=CONFIG):
    """載入角色對應的模型；回傳 (WhisperModel, 角色設定)。執行緒數預設讀 BEATCUT_THREADS（預設 2，強制降載規則）。"""
    opts = role(name, config)
    if not here(name, config):
        raise RuntimeError(f"ERROR 這台電腦還沒有聽寫模型「{opts['model']}」。要用的話自己下載一次：python3 -c \"from faster_whisper import download_model; download_model('{opts['path']}')\"")
    if site.getusersitepackages() not in sys.path:
        sys.path.append(site.getusersitepackages())
    from faster_whisper import WhisperModel
    n = int(threads if threads is not None else os.environ.get('BEATCUT_THREADS', '2'))
    model = WhisperModel(opts['path'], device='cpu', compute_type=opts['compute_type'], cpu_threads=n, local_files_only=True)
    return model, opts
