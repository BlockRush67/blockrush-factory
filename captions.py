import asyncio
import sys
from pathlib import Path
from PIL import ImageFont

FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"

HEADER = """[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
ScaledBorderAndShadow: yes
WrapStyle: 2

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Pop,DejaVu Sans,96,&H00FFFFFF,&H00FFFFFF,&H00000000,&H90000000,-1,0,0,0,100,100,0,0,1,7,3,5,0,0,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""

def timestamp(seconds):
    n = max(0, round(seconds * 100))
    return f"{n//360000}:{n//6000%60:02d}:{n//100%60:02d}.{n%100:02d}"

def word_color(word):
    key = word.strip(".,!?;:'\"").lower()

    if key in {"danger", "trapped", "dead", "banned", "never", "wrong", "gone"}:
        return "&H004C4CFF&"

    if key in {"won", "win", "escaped", "saved", "secret", "free"}:
        return "&H0065F54A&"

    return "&H0000E8FF&"

def layout(group):
    for size in range(104, 19, -4):
        font = ImageFont.truetype(FONT, size)
        widths = [font.getlength(w[2]) * 1.15 for w in group]
        gap = 18

        def span(indices):
            return sum(widths[i] for i in indices) + gap * (len(indices)-1)

        whole = list(range(len(group)))

        if span(whole) <= 800:
            lines = [whole]
        else:
            options = [[whole[:i], whole[i:]] for i in range(1,len(whole))]
            options = [v for v in options if max(map(span,v)) <= 800]

            if not options:
                continue

            lines = min(options, key=lambda a: abs(span(a[0])-span(a[1])))

        result = []

        for j, line in enumerate(lines):
            y = int(900 + (j-(len(lines)-1)/2)*size*1.25)
            x = 520-span(line)/2

            for i in line:
                result.append((i,round(x+widths[i]/2),y,size))
                x += widths[i]+gap

        return sorted(result)

    raise ValueError("Caption is too long")

def make_ass(words):
    rows = []

    def add(w,a,b,x,y,size,active):
        if round(b*100) <= round(a*100):
            return

        tags = rf"\an5\pos({x},{y})\fs{size}\fscx100\fscy100"

        if active:
            tags += rf"\c{word_color(w)}\t(0,55,\fscx115\fscy115)\t(55,180,\fscx100\fscy100)"

        rows.append(f"Dialogue: {int(active)},{timestamp(a)},{timestamp(b)},Pop,,0,0,0,,{{{tags}}}{w}")

    k = 0

    while k < len(words):
        n = min(3, len(words)-k)

        if len(words)-k == 4:
            n = 2

        group = words[k:k+n]

        if n == 3 and layout(group)[0][3] < 84:
            n = 2
            group = words[k:k+n]

        if n == 2 and layout(group)[0][3] < 72:
            n = 1
            group = words[k:k+n]

        start = group[0][0]
        end = group[-1][1]+.10

        if k+n < len(words):
            end = min(end, words[k+n][0])

        for i,x,y,size in layout(group):
            a,b,w = group[i]
            b = min(b,end,group[i+1][0] if i+1<len(group) else end)

            add(w,start,a,x,y,size,False)
            add(w,a,b,x,y,size,True)
            add(w,b,end,x,y,size,False)

        k += n

    Path("captions.ass").write_text(
        HEADER+"\n".join(rows)+"\n",
        encoding="utf-8"
    )

async def generate():
    import edge_tts

    text = Path(sys.argv[1]).read_text(encoding="utf-8")

    speech = edge_tts.Communicate(
        text,
        "en-US-GuyNeural",
        rate="+15%",
        boundary="WordBoundary"
    )

    words = []

    with open("voice.mp3","wb") as audio:
        async for part in speech.stream():
            if part["type"] == "audio":
                audio.write(part["data"])

            elif part["type"] == "WordBoundary":
                w = part["text"].upper().replace("{","").replace("}","").replace("\\","").strip()
                a = part["offset"]/10_000_000
                b = a + part["duration"]/10_000_000

                if w and b>a:
                    words.append((a,b,w))

    if not words or not Path("voice.mp3").stat().st_size:
        raise RuntimeError("Missing voice or word timings")

    make_ass(words)
    print("CAPTIONS SUCCESS:",len(words),"words")

if __name__ == "__main__":
    asyncio.run(generate())
