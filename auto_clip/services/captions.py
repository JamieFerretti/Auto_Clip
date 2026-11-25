"""Word-timed ASS captions positioned in final output coordinates."""
def ass_time(seconds):
    value = max(0, round(seconds * 100))
    return f"{value//360000}:{value//6000%60:02}:{value//100%60:02}.{value%100:02}"


def caption_ass(transcript, start, end, options, width, height):
    words = [word for segment in transcript.segments for word in segment.words
             if word.end > start and word.start < end]
    if not words:
        raise ValueError("Captions need a transcript containing word timestamps")
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {width}
PlayResY: {height}
WrapStyle: 0

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,Arial,{options.font_size},&H00FFFFFF,&H00FFFFFF,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,3,1,5,40,40,40,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    lines = []
    for index in range(0, len(words), 4):
        group = words[index:index+4]
        a, b = max(0, group[0].start-start), min(end-start, group[-1].end-start)
        if b <= a:
            continue
        # Remove ASS control syntax from untrusted transcript text.
        text = " ".join(w.text.strip() for w in group).replace("\\", "").replace("{", "").replace("}", "").replace("\n", " ").replace("\r", " ")
        tag = f"{{\\an5\\pos({round(width*options.x)},{round(height*options.y)})}}"
        lines.append(f"Dialogue: 0,{ass_time(a)},{ass_time(b)},Default,,0,0,0,,{tag}{text}")
    return header + "\n".join(lines) + "\n"
