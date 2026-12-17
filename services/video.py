"""Local media processing. Timestamps are integer milliseconds on the source timeline."""
import hashlib
import json
import subprocess
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
MEDIA = ROOT/"data/private/video"
DEMO = ROOT/"demo.mp4"

def stamp(ms):
    minutes, rem = divmod(ms,60000)
    return f"{minutes:02}:{rem//1000:02}.{rem%1000:03}"

def save(path,data):
    temp = path.with_suffix("."+uuid4().hex)
    temp.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding="utf8")
    temp.replace(path)

def ff(*args):
    from imageio_ffmpeg import get_ffmpeg_exe
    return subprocess.run([get_ffmpeg_exe(),"-nostdin","-v","error","-y",*map(str,args)],
        capture_output=True,check=True,timeout=240,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0)).stdout

def transcribe(video,scenes):
    import numpy as np
    from faster_whisper import WhisperModel
    try:
        samples = ff("-i",video,"-vn","-ac",1,"-ar",16000,"-f","f32le","pipe:1")
    except subprocess.CalledProcessError:
        return "Не удалось извлечь звук. Можно добавить подписи вручную."
    if not samples or np.max(np.abs(np.frombuffer(samples,dtype="float32"))) < 0.001:
        return "Нет слышимой речи."
    path = ROOT/"data/private/tiny"
    model = WhisperModel(str(path) if (path/"model.bin").exists() else "tiny",
                         device="cpu",compute_type="int8",cpu_threads=4,download_root=str(ROOT/"data/private/models"))
    segments,_ = model.transcribe(np.frombuffer(samples,dtype="float32"),language="ru",
                     word_timestamps=True,condition_on_previous_text=False,vad_filter=True,beam_size=3)
    for segment in segments:
        for word in segment.words or []:
            point = int(500*(word.start+word.end))
            for scene in scenes:
                if scene["start"]<=point<scene["end"]:
                    scene["subtitle"] += word.word
                    break
    for scene in scenes:
        scene["subtitle"] = scene["subtitle"].strip()
    return "Речь распознана локально. Проверь текст." if any(s["subtitle"] for s in scenes) else "Речь не найдена."

def analyze(raw,name,folder=MEDIA,speech=True):
    from scenedetect import detect,ContentDetector
    key = hashlib.sha256(raw).hexdigest()
    directory = folder/key
    directory.mkdir(parents=True,exist_ok=True)
    state = directory/"project.json"
    if not state.exists():
        source = directory/"original.bin"
        source.write_bytes(raw)
        video = directory/"preview.mp4"
        ff("-protocol_whitelist","file,pipe","-i",source,"-map","0:v:0","-map","0:a:0?",
           "-vf","fps=25,scale=960:960:force_original_aspect_ratio=decrease:force_divisible_by=2",
           "-c:v","libx264","-preset","veryfast","-pix_fmt","yuv420p","-c:a","aac","-movflags","+faststart",video)
        cuts = detect(str(video),ContentDetector(),start_in_scene=True)
        scenes = [dict(id=i,start=round(a.seconds*1000),end=round(b.seconds*1000),label="",subtitle="")
                  for i,(a,b) in enumerate(cuts,1) if b.seconds>a.seconds]
        if not scenes:
            raise ValueError("Нет кадров")
        message = "Режим ручных подписей."
        if speech:
            try:
                message = transcribe(video,scenes)
            except Exception:
                message = "Распознавание недоступно. Проверь модель и заполни текст вручную."
        save(state,dict(name=name,scenes=scenes,message=message))
    save(folder/"last.json",key)
    return state

def load(path):
    return json.loads(path.read_text(encoding="utf8"))

def clip(path,scene):
    target = path.parent/f"clip{scene['id']}.mp4"
    if not target.exists():
        ff("-ss",scene["start"]/1000,"-i",path.parent/"preview.mp4",
           "-t",(scene["end"]-scene["start"])/1000,"-c:v","libx264","-c:a","aac",target)
    return target


def movie_path(path,scenes,order):
    from services.edit import validate
    validate(order,scenes)
    digest = hashlib.sha256(json.dumps([order,scenes],sort_keys=True).encode()).hexdigest()
    return path.parent/(digest+".mp4")


def render(path,scenes,order):
    """Render only selected time ranges at source resolution, preserving audio if present."""
    from tempfile import TemporaryDirectory
    from services.edit import srt
    output = movie_path(path,scenes,order)
    if output.exists():
        return output
    by_id = {s["id"]:s for s in scenes}
    with TemporaryDirectory(dir=path.parent) as folder:
        root = Path(folder)
        lines = []
        for i,key in enumerate(order):
            scene = by_id[key]
            name = f"part{i}.mkv"
            duration = (scene["end"]-scene["start"])/1000
            ff("-protocol_whitelist","file,pipe","-ss",scene["start"]/1000,
               "-i",path.parent/"original.bin","-t",duration,"-map","0:v:0","-map","0:a:0?",
               "-vf","fps=25,pad=ceil(iw/2)*2:ceil(ih/2)*2",
               "-c:v","libx264","-threads","4","-preset","veryfast","-crf","18",
               "-pix_fmt","yuv420p","-c:a","pcm_s16le","-ar","48000",root/name)
            lines.extend(["file "+name,f"duration {duration}"])
        (root/"parts.txt").write_text(chr(10).join(lines),encoding="ascii")
        captions = srt(scenes,order)
        extra = []
        if captions:
            (root/"titles.srt").write_text(captions,encoding="utf8")
            extra = ["-i",root/"titles.srt","-map","1:s:0","-c:s","mov_text","-metadata:s:s:0","language=rus"]
        ff("-f","concat","-safe","1","-i",root/"parts.txt",*extra,"-map","0:v:0","-map","0:a:0?",
           "-c:v","copy","-c:a","aac","-movflags","+faststart",root/"final.mp4")
        (root/"final.mp4").replace(output)
    return output


def attached(name):
    import os,re
    if not re.fullmatch(r"[0-9a-f]{64}/[0-9a-f]{64}[.]mp4",name):
        raise ValueError("Неизвестный файл")
    return Path(os.getenv("PRESENTAI_MEDIA",MEDIA))/name
