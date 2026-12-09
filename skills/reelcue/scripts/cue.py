"""Local utilities for short-form scoring. Run with Python 3.10+."""
import argparse, gzip, hashlib, json, secrets, subprocess, sys, re
from pathlib import Path
import numpy as np
import soundfile as sf
from scipy.signal import stft, find_peaks, correlate
import arrange, studio_mixer as mix

ROOT=Path(__file__).resolve().parent
def call(*args):
    return subprocess.check_output([str(a) for a in args])
def digest(path):
    h=hashlib.sha256()
    with open(path,'rb') as f:
        for b in iter(lambda:f.read(1048576),b''):h.update(b)
    return h.hexdigest()
def profile(path):
    sr=22050
    raw=call('ffmpeg','-v','error','-i',path,'-map','0:a:0','-ac','1','-ar',sr,'-f','f32le','-')
    y=np.frombuffer(raw,dtype='<f4')
    if len(y)<2048 or np.max(abs(y))<1e-6:raise ValueError('Missing or silent reference music')
    f,t,z=stft(y,sr,nperseg=2048,noverlap=1536)
    a=abs(z)
    onset=np.maximum(np.diff(a,axis=1),0).sum(axis=0)
    ac=correlate(onset-onset.mean(),onset-onset.mean(),method='fft')[len(onset)-1:]
    peaks=find_peaks(ac)[0]
    def refined(i):
        left,mid,right=map(float,ac[i-1:i+2])
        delta=.5*(left-right)/(left-2*mid+right) if left+right!=2*mid else 0
        return round(60*sr/(512*(i+delta)),1)
    bpms=[refined(i) for i in sorted(peaks,key=lambda i:-ac[i])
          if 55<=60*sr/(512*i)<=190 and ac[i]>0.08*ac[0]][:4]
    windows=[]
    for s in range(0,int(np.ceil(len(y)/sr)),2):
        block=y[s*sr:(s+2)*sr]
        spec=a[:,(t>=s)&(t<s+2)]
        power=(spec**2).sum(axis=1)
        windows.append(dict(start=s,rms_db=round(float(10*np.log10(np.mean(block**2)+1e-12)),1),
          centroid_hz=round(float(f@spec.sum(axis=1)/(spec.sum()+1e-12))),
          bass_power_share=round(float(power[f<180].sum()/(power.sum()+1e-12)),3)))
    return dict(sha256=digest(path),duration=len(y)/sr,tempo_hypotheses=bpms,windows=windows)
def kits(bpm,roles,seed):
    seed=seed or secrets.token_hex(16)
    if not re.fullmatch('[0-9a-f]{32}',seed) or not 0<bpm<400:raise ValueError('invalid seed or bpm')
    rng=arrange.derive_rng(seed,'kits')
    catalog=json.load(gzip.open(ROOT/'kit_catalog.json.gz'))
    pool=[]
    for k in catalog['kits']:
        if not set(roles)<=set(k['roles']) or not k.get('bpm'):continue
        r=bpm/k['bpm']
        if .8<=r<=1.25:
            weight=k['quality']**2/(1+10*abs(1-r))
            pool.append((rng.random()**(1/max(weight,0.01)),k))
    return dict(seed=seed,catalog=digest(ROOT/'kit_catalog.json.gz'),count=len(pool),
        available_roles=sorted({r for k in catalog['kits'] for r in k['roles']}),
        candidates=[k for _,k in sorted(pool,key=lambda x:-x[0])[:10]])
def finish(video,folder,out):
    sr=48000
    meta=json.loads(call('ffprobe','-v','error','-show_streams','-of','json',video))['streams']
    v=next(x for x in meta if x['codec_type']=='video')
    if abs(float(v.get('start_time',0)))>0.001:raise ValueError('Normalize timestamps on a working copy')
    n=round(float(v['duration'])*sr)
    plan=json.loads((folder/'mix.json').read_text('utf-8-sig'))
    speech=plan['speech']
    voice=(folder/'voice.wav').exists()
    if any(x['codec_type']=='audio' for x in meta) and not voice and plan.get('discard_target_audio') is not True:
        raise ValueError('Preserve target audio or explicitly authorize discard in mix.json')
    if speech and not voice:raise ValueError('Missing voice.wav')
    for seg in speech:
        if not 0<=seg['start']<seg['end']<=n/sr+.001:raise ValueError('Invalid speech interval')
    hashes={'video':digest(video),'mix.json':digest(folder/'mix.json')}
    def load(name):
        p=folder/(name+'.wav')
        x,rate=sf.read(p,always_2d=True)
        if rate!=sr or x.shape!=(n,2) or not np.isfinite(x).all():raise ValueError(f'{p}: need {n} stereo frames at 48k')
        hashes[name]=digest(p)
        return x
    music=load('music')
    if not np.any(music):raise ValueError('Silent score')
    full=arrange.duck_for_dialogue(music.copy(),speech,duck_db=plan.get('duck_db',-8.5))+load('fx')
    if voice:full+=load('voice')
    out.mkdir(exist_ok=False)
    reports={}
    for name,x in [('music',music),('full',full)]:
        wav=out/(name+'.wav')
        mp4=out/(name+'.mp4')
        sf.write(wav,mix.calibrate_lufs_and_limit(x,target_lufs=plan.get('lufs',-14.3),
                 ceil_db=plan.get('ceiling',-1.35)),sr,subtype='PCM_24')
        call('ffmpeg','-n','-v','error','-i',video,'-i',wav,'-map','0:v:0','-map','1:a:0',
             '-c:v','copy','-c:a','aac','-b:a','256k','-movflags','+faststart',mp4)
        reports[name]=mix.measure_lufs_ffmpeg(str(mp4))
    return dict(hashes=hashes,encoded_audio=reports,review='pending listening and sync check')
if __name__=='__main__':
    p=argparse.ArgumentParser()
    sub=p.add_subparsers(dest='action',required=True)
    sub.add_parser('profile').add_argument('file',type=Path)
    s=sub.add_parser('kits')
    s.add_argument('bpm',type=float)
    s.add_argument('roles',nargs='+')
    s.add_argument('--seed')
    s=sub.add_parser('finish')
    for name in ('video','folder','out'):s.add_argument(name,type=Path)
    args=p.parse_args()
    if args.action=='profile':result=profile(args.file)
    elif args.action=='kits':result=kits(args.bpm,args.roles,args.seed)
    else:result=finish(args.video,args.folder,args.out)
    print(json.dumps(result,indent=2,allow_nan=False))

