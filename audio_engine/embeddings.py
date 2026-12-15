"""Build a local track embedding index. No ML runtime is needed in the API."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import numpy as np

AUDIO = Path(__file__).resolve().parents[1] / 'research/audio'
MODELS = Path(os.environ.get('MIXLAB_MODELS', AUDIO / 'models'))
INDEX = AUDIO / 'embeddings_v1'
CHECKPOINTS = {
    'clap': ('clap/weights.bin', 'b73c5e596fda5b29b522a1ab3f0842977fe2b147bf8b78c2ec5f7ae6267038a1'),
    'discogs-effnet-bs1-1': ('discogs-effnet-bs1-1.pb', '58a577a603669b922589179bd85ae06031fe642ffcc0ee873d2d79fbfc0ff8e5'),
}


def unit(x):
    norm = np.linalg.norm(x)
    if not np.isfinite(norm) or norm < 1e-9:
        raise ValueError('invalid embedding')
    return x / norm


def tensorflow_encoder(name, directory=MODELS):
    import tensorflow as tf
    import librosa
    graph = tf.Graph()
    data = tf.compat.v1.GraphDef()
    data.ParseFromString((directory/(name+'.pb')).read_bytes())
    with graph.as_default():
        tf.import_graph_def(data, name='')
    session = tf.compat.v1.Session(graph=graph)
    eff = name.startswith('discogs')
    source = graph.get_tensor_by_name('serving_default_melspectrogram:0' if eff else 'model/Placeholder:0')
    target = graph.get_tensor_by_name('PartitionedCall:1' if eff else 'model/dense/BiasAdd:0')
    frames = 128 if eff else 187
    filters = librosa.filters.mel(sr=16000, n_fft=512, n_mels=96, norm='slaney')
    def encode(x):
        windows = np.lib.stride_tricks.sliding_window_view(np.pad(x,256),512)[::256]
        power = abs(np.fft.rfft(windows*np.hanning(512)))**2
        mel = np.log10(1 + 10000*(power @ filters.T)).astype('float32')
        patches = [mel[i:i+frames] for i in np.linspace(0,len(mel)-frames,5,dtype=int)]
        return np.mean([session.run(target,{source:[p]})[0] for p in patches],axis=0)
    return 16000, encode


def torch_encoder(name, directory=MODELS):
    os.environ['USE_TF'] = '0'
    import torch
    torch.set_num_threads(4)
    folder = directory / name
    weights = torch.load(folder / 'weights.bin', map_location='cpu', weights_only=True)
    if name == 'mert':
        from transformers import HubertModel, HubertConfig, Wav2Vec2FeatureExtractor
        # This checkpoint disables CQT, deepnorm and attention relaxation.
        config = HubertConfig.from_dict(json.loads((folder/'config.json').read_text()))
        model = HubertModel(config)
        processor = Wav2Vec2FeatureExtractor.from_pretrained(folder, local_files_only=True)
        sr = 24000
    else:
        from transformers import ClapAudioModelWithProjection, ClapConfig, ClapFeatureExtractor
        config = ClapConfig.from_pretrained(folder, local_files_only=True)
        model = ClapAudioModelWithProjection(config.audio_config)
        processor = ClapFeatureExtractor.from_pretrained(folder, local_files_only=True)
        weights = {k:v for k,v in weights.items() if k.startswith(('audio_model.', 'audio_projection.'))}
        sr = 48000
    model.load_state_dict(weights, strict=True)
    model.eval()

    @torch.inference_mode()
    def encode(x):
        inputs = processor(x, sampling_rate=sr, return_tensors='pt')
        if name == 'mert':
            layers = model(**inputs, output_hidden_states=True).hidden_states[1:]
            return torch.stack([z.mean(dim=1) for z in layers]).mean(dim=0)[0].numpy()
        return model(**inputs).audio_embeds[0].numpy()
    return sr, encode


def build(name):
    directory = INDEX / name
    directory.mkdir(parents=True, exist_ok=True)
    pending = [p for p in sorted((AUDIO/'analysis').glob('*.json')) if not (directory/p.name).exists()]
    if not pending:
        return
    filename, digest = CHECKPOINTS[name]
    with (MODELS/filename).open('rb') as stream:
        if hashlib.file_digest(stream, 'sha256').hexdigest() != digest:
            raise ValueError('Unexpected checkpoint: ' + filename)
    sr, encode = torch_encoder(name) if name == 'clap' else tensorflow_encoder(name)
    failed = []
    for file in pending:
        try:
            path = AUDIO/'input'/json.loads(file.read_text())['filename']
            if path.resolve().parent != (AUDIO/'input').resolve():
                raise ValueError('Invalid source')
            with path.open('rb') as stream:
                if hashlib.file_digest(stream, 'sha256').hexdigest() != file.stem:
                    raise ValueError('Source changed')
            raw = subprocess.check_output(['ffmpeg','-nostdin','-v','error','-i',str(path),
                                           '-ar',str(sr),'-ac','1','-f','f32le','-'],timeout=90)
            samples = np.frombuffer(raw,dtype='<f4').copy()
            if len(samples) < sr*10:
                raise ValueError('Requires ten seconds of audio')
            starts = {max(0,min(len(samples)-10*sr,round(len(samples)*t-5*sr))) for t in (.25,.5,.75)}
            vectors = [unit(encode(samples[i:i+10*sr])) for i in sorted(starts)]
            vector = unit(np.mean(vectors,axis=0))
            dest = directory/file.name
            temp = dest.with_suffix(f'.{os.getpid()}.tmp')
            temp.write_text(json.dumps(vector.tolist(),allow_nan=False))
            temp.replace(dest)
            print(name,file.stem[:8],flush=True)
        except (ValueError,OSError,subprocess.SubprocessError) as exc:
            print(file,exc,flush=True)
            failed.append(file.stem)
    if failed:
        raise SystemExit(f'{len(failed)} tracks could not be indexed')


if __name__ == '__main__':
    for model in sys.argv[1:] or CHECKPOINTS:
        build(model)
