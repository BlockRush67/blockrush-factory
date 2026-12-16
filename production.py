import os, sys, json, time, math, random, re, subprocess, wave
from pathlib import Path
import numpy as np

def run(*args):
    subprocess.run(args, check=True)

def duration(path):
    return float(subprocess.check_output([
        "ffprobe", "-v", "error", "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1", str(path)
    ]))

def story():
    from google import genai
    from google.genai import types, errors

    client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])

    prompt = """Write an original fictional Roblox story in English for a YouTube Short. Narration 85-105 words, powerful first-sentence hook, fast-paced escalating story, satisfying unexpected ending. Avoid real-event claims, repetitive stories, clickbait lies, stage directions and requests for likes. Return JSON with title, narration, description and hashtags (list of strings)."""

    for attempt in range(5):
        try:
            r = client.models.generate_content(
                model="gemini-3.5-flash-lite",
                contents=prompt,
                config=types.GenerateContentConfig(response_mime_type="application/json")
            )

            s = json.loads(r.text)

            if not all(isinstance(s.get(k),str) and s[k].strip() for k in ("title","narration","description")):
                raise ValueError("Invalid story")

            if not isinstance(s.get("hashtags"),list) or not all(isinstance(x,str) for x in s["hashtags"]):
                raise ValueError("Invalid hashtags")

            if not 75 <= len(s["narration"].split()) <= 115:
                raise ValueError("Invalid narration length")

            Path("story.json").write_text(json.dumps(s,indent=2),encoding="utf-8")
            Path("narration.txt").write_text(s["narration"],encoding="utf-8")
            return

        except (ValueError, errors.APIError) as e:
            if attempt == 4 or isinstance(e,errors.APIError) and e.code not in (429,500,502,503,504):
                raise
            time.sleep(10*(attempt+1))

def cues():
    hits = [(0.0, True)]

    for line in Path("captions.ass").read_text().splitlines():
        if not line.startswith("Dialogue: 1,"):
            continue

        p = line.split(",",9)
        red = "&H004C4CFF&" in p[9]
        green = "&H0065F54A&" in p[9]

        h,m,s = map(float,p[1].split(":"))
        t = h*3600+m*60+s

        if (red or green) and t-hits[-1][0] >= 1.15:
            hits.append((t,green))

    return hits

def audio_mix():
    sr = 44100
    rng = np.random.default_rng(42)

    raw = subprocess.check_output([
        "ffmpeg","-v","error","-i","voice.mp3",
        "-f","f32le","-ac","1","-ar",str(sr),"-"
    ])

    voice = np.frombuffer(raw,dtype=np.float32).copy()

    if not len(voice):
        raise RuntimeError("Empty narration")

    voice *= min(
        .78/max(float(np.max(abs(voice))),1e-6),
        .13/max(float(np.sqrt(np.mean(voice**2))),1e-6),
        4
    )

    voice = np.pad(voice,(0,int(sr*.18)))
    n = len(voice)

    music = np.zeros((n,2),np.float32)
    fx = np.zeros((n,2),np.float32)

    def axis(seconds):
        return np.arange(int(sr*seconds))/sr

    def put(track,at,sound,vol,pan=0):
        i = max(0,round(at*sr))
        k = min(len(sound),n-i)

        if k>0:
            track[i:i+k,0] += sound[:k]*vol*math.sqrt((1-pan)/2)
            track[i:i+k,1] += sound[:k]*vol*math.sqrt((1+pan)/2)

    def pluck(f,seconds):
        t = axis(seconds)
        return (np.sin(2*np.pi*f*t)+.23*np.sin(4*np.pi*f*t))*(1-np.exp(-t*190))*np.exp(-t*10)

    def midi(note):
        return 440*2**((note-69)/12)

    beat = 60/128
    chords = [
        (45,57,60,64),
        (41,57,60,65),
        (48,60,64,67),
        (43,55,59,62)
    ]

    for i in range(math.ceil(n/sr/beat)):
        at = i*beat
        c = chords[(i//4)%4]

        t = axis(.20)
        kick = np.sin(2*np.pi*(46*t+70*(1-np.exp(-t*34))/34))*np.exp(-t*23)*(1-np.exp(-t*350))

        put(music,at,kick,.48)
        put(music,at,pluck(midi(c[0]),.38),.35)
        put(music,at+beat/2,pluck(midi(c[1+i%3]+12),.21),.18,(-1)**i*.40)

        for off in (0,beat/2):
            t = axis(.045)
            noise = rng.normal(0,1,len(t))
            hat = np.diff(noise,prepend=0)*np.exp(-t*95)*(1-np.exp(-t*450))
            put(music,at+off,hat,.045,.28)

        if i%4 in (1,3):
            t = axis(.12)
            clap = rng.normal(0,1,len(t))*np.exp(-t*35)*(1-np.exp(-t*300))
            put(music,at,clap,.11,-.15)

    for at,positive in cues():
        t = axis(.26)
        a,b = (420,960) if positive else (300,95)
        phase = 2*np.pi*(a*t+(b-a)*t*t/.52)

        put(fx,at,np.sin(phase)*(1-np.exp(-t*100))*np.exp(-t*16),.19)

        if positive:
            put(fx,at+.06,pluck(1046.5,.22),.08,.25)

    music *= .15/max(float(np.max(abs(music))),1e-6)

    block = int(sr*.025)
    power = np.array([
        np.sqrt(np.mean(voice[i:i+block]**2))
        for i in range(0,n,block)
    ])

    duck = 1-.42*np.clip(power/.13,0,1)

    if len(duck)>=5:
        duck = np.convolve(
            np.pad(duck,(2,2),mode="edge"),
            np.ones(5)/5,
            mode="valid"
        )

    music *= np.interp(
        np.arange(n),
        np.arange(len(duck))*block,
        duck
    )[:,None]

    f = min(int(sr*.18),n)
    music[:f] *= np.linspace(0,1,f)[:,None]

    f = min(int(sr*.35),n)
    music[-f:] *= np.linspace(1,0,f)[:,None]

    mix = voice[:,None]+music+fx
    mix *= min(1,.94/max(float(np.max(abs(mix))),1e-6))

    with wave.open("mixed.wav","wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes((mix*32767).astype("<i2").tobytes())

def gameplay():
    folder = Path("gameplay")
    folder.mkdir(exist_ok=True)
    clips = list(folder.glob("*.mp4"))

    if Path("gameplay.mp4").exists():
        clips.append(Path("gameplay.mp4"))

    if not clips and os.getenv("GH_TOKEN"):
        p = subprocess.run(
            ["gh","release","view","gameplay","--json","assets"],
            capture_output=True,
            text=True
        )

        if p.returncode==0:
            names = [
                a["name"] for a in json.loads(p.stdout)["assets"]
                if a["name"].lower().endswith(".mp4")
            ]

            for name in random.sample(names,min(3,len(names))):
                run("gh","release","download","gameplay","--pattern",name,"--dir",str(folder))

            clips = list(folder.glob("*.mp4"))+list(folder.glob("*.MP4"))
        else:
            print("No gameplay release available")

    return [p for p in clips if duration(p) > .5]

def render(clips):
    total = duration("mixed.wav")

    if not 1 <= total <= 60:
        raise RuntimeError("Unexpected video duration")

    real = bool(clips)
    Path("has-gameplay.txt").write_text("yes" if real else "no")

    if real:
        parts, elapsed, last = [],0,None

        while elapsed < total-.01:
            options = [p for p in clips if p!=last] or clips
            clip = random.choice(options)
            length = min(random.uniform(4.5,7.5),total-elapsed)

            if total-elapsed-length < .5:
                length = total-elapsed

            offset = random.uniform(0,max(0,duration(clip)-length-.1))
            filename = f"segment-{len(parts):02d}.mp4"

            run(
                "ffmpeg","-v","error","-y",
                "-stream_loop","-1","-ss",str(offset),"-i",str(clip),
                "-t",str(length),"-an",
                "-vf","scale=1080:1920:force_original_aspect_ratio=increase:force_divisible_by=2,crop=1080:1920,setsar=1,fps=30",
                "-c:v","libx264","-preset","ultrafast",
                "-crf","20","-pix_fmt","yuv420p",
                "-threads","2",filename
            )

            parts.append(filename)
            elapsed += length
            last = clip

        Path("segments.txt").write_text(
            "".join(f"file '{p}'\n" for p in parts)
        )

        run(
            "ffmpeg","-v","error","-y",
            "-f","concat","-safe","0",
            "-i","segments.txt","-c","copy","background.mp4"
        )

        source = ["-stream_loop","-1","-i","background.mp4"]
        base = ""

    else:
        source = ["-f","lavfi","-i","color=c=0x172554:s=1080x1920:r=30"]
        base = "drawgrid=w=120:h=120:t=2:c=white@0.12,"

    pulses = "+".join(
        f"0.055*exp(-pow((on/30-{t:.3f})/0.18,2))"
        for t,_ in cues()[:20]
    )

    z = f"min(1.13,1.015+0.035*pow(sin(on/30*1.1),2)+{pulses})"

    video_filter = base+f"zoompan=z='{z}':x='iw/2-iw/zoom/2':y='ih/2-ih/zoom/2':d=1:s=1080x1920:fps=30,ass=captions.ass"

    run(
        "ffmpeg","-v","error","-y",*source,
        "-i","mixed.wav","-vf",video_filter,
        "-c:v","libx264","-preset","veryfast",
        "-crf","18","-pix_fmt","yuv420p",
        "-c:a","aac","-b:a","192k",
        "-movflags","+faststart","-shortest",
        "-threads","2","final-video.mp4"
    )

    print("RENDER SUCCESS")

def upload():
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build
    from googleapiclient.http import MediaFileUpload

    mode = os.environ.get("UPLOAD_MODE","preview")
    audience = os.environ.get("AUDIENCE","review")

    if mode not in ("private","public"):
        raise ValueError("Invalid upload mode")

    if audience not in ("yes","no"):
        raise ValueError("Choose the correct made-for-kids setting before upload")

    if mode=="public" and Path("has-gameplay.txt").read_text()!="yes":
        raise RuntimeError("Public upload blocked: no gameplay")

    s = json.loads(Path("story.json").read_text())

    hashtags = [
        "#"+x.lstrip("#") for x in s["hashtags"]
        if re.fullmatch(r"#?\w+",x)
    ]

    credentials = Credentials(
        token=None,
        refresh_token=os.environ["YOUTUBE_REFRESH_TOKEN"],
        token_uri="https://oauth2.googleapis.com/token",
        client_id=os.environ["YOUTUBE_CLIENT_ID"],
        client_secret=os.environ["YOUTUBE_CLIENT_SECRET"],
        scopes=["https://www.googleapis.com/auth/youtube.upload"]
    )

    youtube = build("youtube","v3",credentials=credentials)

    request = youtube.videos().insert(
        part="snippet,status",
        body={
            "snippet":{
                "title":s["title"][:100],
                "description":(s["description"]+"\n\nOriginal fictional story.\n"+" ".join(hashtags))[:4500],
                "categoryId":"20"
            },
            "status":{
                "privacyStatus":mode,
                "selfDeclaredMadeForKids":audience=="yes"
            }
        },
        media_body=MediaFileUpload(
            "final-video.mp4",
            mimetype="video/mp4",
            resumable=True
        )
    )

    response = None

    while response is None:
        _,response = request.next_chunk(num_retries=3)

    print("UPLOAD SUCCESS:",response["id"],response.get("status",{}).get("privacyStatus","unknown"))

if __name__=="__main__":
    if len(sys.argv)>1 and sys.argv[1]=="upload":
        upload()
    else:
        clips = gameplay()

        if not clips and (os.getenv("REQUIRE_GAMEPLAY")=="true" or os.getenv("UPLOAD_MODE")=="public"):
            raise RuntimeError("Gameplay required; no upload created")

        story()
        run("python3","captions.py","narration.txt")
        audio_mix()
        render(clips)
