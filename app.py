from __future__ import annotations

import io
import re
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path
from typing import BinaryIO, Callable
from urllib.parse import urlparse

import numpy as np
import streamlit as st
import yt_dlp
from PIL import Image, ImageDraw, ImageFont
from faster_whisper import WhisperModel


st.set_page_config(page_title="YouTube AutoClip", page_icon="🎬", layout="centered")
st.title("🎬 YouTube AutoClip")
st.write("Importe une vidéo depuis ton téléphone ou colle un lien YouTube. L’outil transcrit la vidéo, sélectionne des passages et crée des clips verticaux.")
st.caption("Utilise uniquement des vidéos que tu as le droit de télécharger et de découper. Le choix des passages est automatique : vérifie les clips avant de les publier.")
st.info("Garde cette page ouverte pendant la création : le traitement peut être interrompu si tu quittes l’application.")


@st.cache_resource(show_spinner=False)
def load_model(model_size: str) -> WhisperModel:
    return WhisperModel(model_size, device="cpu", compute_type="int8")


def valid_youtube_url(value: str) -> bool:
    host = (urlparse(value).hostname or "").lower()
    return host in {"youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be", "www.youtu.be"}


def parse_timecode(value: str, label: str, allow_empty: bool = False) -> float | None:
    value = value.strip()
    if not value and allow_empty:
        return None

    parts = value.split(":")
    if len(parts) not in {2, 3} or any(not part.isdigit() for part in parts):
        raise ValueError(f"{label} : indique le temps au format MM:SS ou HH:MM:SS.")

    numbers = [int(part) for part in parts]
    if numbers[-1] >= 60 or (len(numbers) == 3 and numbers[-2] >= 60):
        raise ValueError(f"{label} : les secondes et minutes doivent être inférieures à 60.")

    if len(numbers) == 2:
        minutes, seconds = numbers
        return float(minutes * 60 + seconds)
    hours, minutes, seconds = numbers
    return float(hours * 3600 + minutes * 60 + seconds)


def choose_clips(
    segments: list[dict],
    count: int,
    minimum: int,
    maximum: int,
    range_start: float = 0,
    range_end: float = float("inf"),
) -> list[dict]:
    units = transcript_units(segments)
    if not units:
        return []

    candidates: list[dict] = []
    for first in range(len(units)):
        start = max(range_start, units[first]["start"] - 0.15)
        text_parts: list[str] = []
        for last in range(first, len(units)):
            if units[last]["start"] >= range_end:
                break
            end = min(range_end, units[last]["end"] + 0.25)
            duration = end - start
            if duration > maximum:
                break
            text_parts.append(units[last]["text"])
            text = " ".join(part for part in text_parts if part)
            if duration < minimum:
                continue
            words = re.findall(r"\b[\w'-]+\b", text, flags=re.UNICODE)
            if not words:
                continue
            rate = len(words) / max(duration, 1)
            hooks = sum(bool(re.search(pattern, text, re.IGNORECASE)) for pattern in (r"[!?]", r"\b(mais|pourquoi|comment|incroyable|secret|erreur)\b"))
            ends_sentence = bool(re.search(r"[.!?…][\"'’)]?$", units[last]["text"]))
            target = (minimum + maximum) / 2
            score = (
                min(rate, 3.5)
                + min(len(words) / 70, 1) * 0.35
                + hooks * 0.12
                + (0.3 if ends_sentence else -0.5)
                - abs(duration - target) / maximum * 0.25
            )
            candidates.append({"start": start, "end": end, "text": text, "score": score})

    candidates.sort(key=lambda item: item["score"], reverse=True)
    selected: list[dict] = []
    for candidate in candidates:
        overlaps = any(
            (overlap := min(candidate["end"], clip["end"]) - max(candidate["start"], clip["start"])) > 0
            and overlap / max(1, min(candidate["end"] - candidate["start"], clip["end"] - clip["start"])) > 0.25
            for clip in selected
        )
        if not overlaps:
            selected.append(candidate)
            if len(selected) == count:
                break
    return sorted(selected, key=lambda item: item["start"])


def transcript_units(segments: list[dict]) -> list[dict]:
    words: list[dict] = []
    for segment in segments:
        segment_words = segment.get("words", [])
        if segment_words:
            words.extend(segment_words)
        else:
            fallback_words = re.findall(r"[^\s]+", segment["text"])
            if not fallback_words:
                continue
            duration = max(0.1, segment["end"] - segment["start"])
            for index, text in enumerate(fallback_words):
                words.append(
                    {
                        "start": segment["start"] + duration * index / len(fallback_words),
                        "end": segment["start"] + duration * (index + 1) / len(fallback_words),
                        "text": text,
                    }
                )

    if not words:
        return []

    units: list[dict] = []
    current: list[dict] = []
    for index, word in enumerate(words):
        current.append(word)
        gap = words[index + 1]["start"] - word["end"] if index + 1 < len(words) else 0
        if re.search(r"[.!?…][\"'’)]?$", word["text"].strip()) or gap >= 0.55:
            units.append(
                {
                    "start": current[0]["start"],
                    "end": current[-1]["end"],
                    "text": " ".join(item["text"].strip() for item in current),
                }
            )
            current = []
    if current:
        units.append(
            {
                "start": current[0]["start"],
                "end": current[-1]["end"],
                "text": " ".join(item["text"].strip() for item in current),
            }
        )

    return units


def choose_sequential_clips(
    segments: list[dict],
    count: int,
    minimum: int,
    maximum: int,
    video_duration: float,
    range_start: float = 0,
) -> list[dict]:
    units = transcript_units(segments)
    clips: list[dict] = []
    clip_start = range_start
    for _ in range(count):
        if clip_start >= video_duration:
            break
        remaining = video_duration - clip_start
        if remaining <= maximum:
            clip_end = video_duration
        else:
            earliest = clip_start + minimum
            latest = min(video_duration, clip_start + maximum)
            natural_ends = [
                unit["end"] for unit in units
                if earliest <= unit["end"] <= latest
            ]
            if not natural_ends:
                natural_ends = [
                    unit["end"] for unit in units
                    if clip_start < unit["end"] <= latest
                ]
            clip_end = max(natural_ends) if natural_ends else latest
        if clip_end <= clip_start:
            break
        text = " ".join(
            unit["text"] for unit in units
            if unit["start"] < clip_end and unit["end"] > clip_start
        )
        clips.append(
            {
                "start": clip_start,
                "end": clip_end,
                "text": text,
                "score": 0.0,
            }
        )
        clip_start = clip_end
    return clips


def video_duration(path: Path) -> float:
    result = subprocess.run(
        [
            "ffprobe", "-v", "error", "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1", str(path),
        ],
        capture_output=True,
        text=True,
    )
    if result.returncode:
        raise RuntimeError(f"Impossible de lire la durée de la vidéo : {result.stderr.strip()}")
    try:
        duration = float(result.stdout.strip())
    except ValueError as error:
        raise RuntimeError("La durée de la vidéo n’a pas pu être déterminée.") from error
    if duration <= 0:
        raise RuntimeError("La durée de la vidéo est invalide.")
    return duration


def make_clip_title(text: str, custom_title: str) -> str:
    if custom_title.strip():
        return custom_title.strip()
    sentences = [sentence.strip() for sentence in re.split(r"(?<=[.!?])\s+", text) if sentence.strip()]
    hooks = [sentence for sentence in sentences if "?" in sentence or "!" in sentence]
    title = max(hooks, key=len) if hooks else (sentences[0] if sentences else text.strip())
    title = re.sub(r"\s+", " ", title).strip()
    words = title.split()
    if len(words) > 9:
        title = " ".join(words[:9]).rstrip(".,;:") + "…"
    return title or "Le moment à retenir"


def write_title_card(
    text: str,
    path: Path,
    width: int,
    height: int,
    subtitle: str = "",
) -> None:
    image = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    font_size = max(28, round(width * 0.058))
    font_path = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
    font = ImageFont.truetype(font_path, font_size)
    padding_x = round(width * 0.035)
    padding_y = round(height * 0.018)
    card_width = round(width * 0.9)
    max_text_width = card_width - 2 * padding_x
    title_lines: list[str] = []
    current = ""
    for word in text.split():
        candidate = f"{current} {word}".strip()
        if current and draw.textbbox((0, 0), candidate, font=font)[2] > max_text_width:
            title_lines.append(current)
            current = word
        else:
            current = candidate
    if current:
        title_lines.append(current)
    if len(title_lines) > 2:
        title_lines = title_lines[:2]
        title_lines[1] = title_lines[1].rstrip(".,;:") + "…"
    while title_lines and draw.textbbox((0, 0), title_lines[-1], font=font)[2] > max_text_width:
        title_lines[-1] = title_lines[-1][:-2].rstrip() + "…"
    subtitle_font = ImageFont.truetype(font_path, max(22, round(font_size * 0.62)))
    subtitle_lines: list[str] = []
    if subtitle:
        current = ""
        for word in subtitle.split():
            candidate = f"{current} {word}".strip()
            if current and draw.textbbox((0, 0), candidate, font=subtitle_font)[2] > max_text_width:
                subtitle_lines.append(current)
                current = word
            else:
                current = candidate
        if current:
            subtitle_lines.append(current)
        subtitle_lines = subtitle_lines[:1]
    title_line_height = round(font_size * 1.2)
    subtitle_line_height = round(font_size * 0.82)
    subtitle_gap = round(font_size * 0.12) if subtitle_lines else 0
    card_height = title_line_height * len(title_lines) + 2 * padding_y
    card_x = (width - card_width) // 2
    card_y = round(height * 0.02)
    draw.rounded_rectangle(
        (card_x, card_y, card_x + card_width, card_y + card_height),
        radius=round(font_size * 0.35),
        fill=(255, 255, 255, 245),
    )
    text_y = card_y + padding_y
    for line in title_lines:
        bounds = draw.textbbox((0, 0), line, font=font)
        line_width = bounds[2] - bounds[0]
        draw.text(
            ((width - line_width) // 2, text_y - bounds[1]),
            line,
            font=font,
            fill=(15, 15, 15, 255),
        )
        text_y += title_line_height
    text_y += subtitle_gap
    for line in subtitle_lines:
        bounds = draw.textbbox((0, 0), line, font=subtitle_font)
        line_width = bounds[2] - bounds[0]
        draw.text(
            ((width - line_width) // 2, text_y - bounds[1]),
            line,
            font=subtitle_font,
            fill=(255, 255, 255, 255),
            stroke_width=max(2, round(font_size * 0.045)),
            stroke_fill=(0, 0, 0, 255),
        )
        text_y += subtitle_line_height
    image.save(path)


def srt_time(seconds: float) -> str:
    milliseconds = max(0, round(seconds * 1000))
    hours, remainder = divmod(milliseconds, 3_600_000)
    minutes, remainder = divmod(remainder, 60_000)
    secs, millis = divmod(remainder, 1000)
    return f"{hours:02}:{minutes:02}:{secs:02},{millis:03}"


def ass_time(seconds: float) -> str:
    milliseconds = max(0, round(seconds * 1000))
    hours, remainder = divmod(milliseconds, 3_600_000)
    minutes, remainder = divmod(remainder, 60_000)
    secs, millis = divmod(remainder, 1000)
    return f"{hours}:{minutes:02}:{secs:02}.{millis // 10:02}"


def write_dynamic_ass(
    segments: list[dict],
    start: float,
    end: float,
    path: Path,
    layout: str,
) -> None:
    if layout == "Paysage conservé + texte en bas":
        font_size = 78
        margin_v = 315
    else:
        font_size = 82
        margin_v = 470
    header = (
        "[Script Info]\n"
        "ScriptType: v4.00+\n"
        "PlayResX: 1080\n"
        "PlayResY: 1920\n"
        "WrapStyle: 0\n"
        "ScaledBorderAndShadow: yes\n\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, "
        "OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, "
        "ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
        "Alignment, MarginL, MarginR, MarginV, Encoding\n"
        f"Style: Captions,DejaVu Sans,{font_size},&H0000FFFF,&H00FFFFFF,"
        "&H00101010,&H80000000,-1,0,0,0,100,100,0,0,1,6,2,"
        f"2,100,100,{margin_v},1\n\n"
        "[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, "
        "Effect, Text\n"
    )
    events: list[str] = []
    words: list[dict] = []
    for segment in segments:
        segment_words = segment.get("words", [])
        if segment_words:
            words.extend(segment_words)
            continue
        fallback_words = re.findall(r"[^\s]+", segment["text"])
        if not fallback_words:
            continue
        duration = max(0.1, segment["end"] - segment["start"])
        for index, text in enumerate(fallback_words):
            word_start = segment["start"] + duration * index / len(fallback_words)
            word_end = segment["start"] + duration * (index + 1) / len(fallback_words)
            words.append({"start": word_start, "end": word_end, "text": text})

    for index in range(0, len(words), 3):
        clip_words = [word for word in words[index:index + 3] if word["end"] > start and word["start"] < end]
        if not clip_words:
            continue
        visible_words: list[dict] = []
        for word in clip_words:
            text = word["text"].strip()
            if text:
                visible_words.append({**word, "caption": text.replace("\\", "\\\\").replace("{", "\\{").replace("}", "\\}")})

        for word_index, word in enumerate(visible_words):
            event_start = max(start, word["start"])
            event_end = min(
                end,
                visible_words[word_index + 1]["start"] if word_index + 1 < len(visible_words) else word["end"],
            )
            if event_end <= event_start:
                event_end = min(end, word["end"])
            if event_end <= event_start:
                continue

            parts = [
                f"{{\\1c&H00FFFFFF&}}{previous['caption']}{{\\r}}"
                for previous in visible_words[:word_index]
            ]
            animation = (
                f"\\1c&H0000FFFF&\\fscx72\\fscy72\\alpha&HFF&"
                "\\t(0,110,\\alpha&H00&\\fscx112\\fscy112)"
                "\\t(110,190,\\fscx100\\fscy100)"
            )
            parts.append(f"{{{animation}}}{word['caption']}")
            events.append(
                f"Dialogue: 0,{ass_time(event_start - start)},"
                f"{ass_time(event_end - start)},Captions,,0,0,0,,{' '.join(parts)}"
            )
    path.write_text(header + "\n".join(events) + "\n", encoding="utf-8")


def create_clips(
    url: str,
    clip_count: int,
    minimum: int,
    maximum: int,
    model_size: str,
    language: str,
    layout: str,
    selection_mode: str,
    title_override: str,
    output_size: tuple[int, int],
    range_start: float = 0,
    range_end: float | None = None,
    uploaded_video_name: str | None = None,
    uploaded_video: BinaryIO | None = None,
    progress_callback: Callable[[str, float], None] | None = None,
) -> tuple[bytes, list[dict]]:
    def report(message: str, fraction: float) -> None:
        if progress_callback:
            progress_callback(message, min(1.0, max(0.0, fraction)))

    if not shutil.which("ffmpeg"):
        raise RuntimeError("FFmpeg n’est pas installé ou absent du PATH.")

    with tempfile.TemporaryDirectory(prefix="youtube-autoclip-") as temp_dir:
        work = Path(temp_dir)
        if uploaded_video is not None:
            report("Préparation de la vidéo importée…", 0.02)
            extension = Path(uploaded_video_name or "").suffix.lower()
            if extension not in {".mp4", ".mov", ".m4v", ".mkv", ".webm", ".avi"}:
                raise RuntimeError("Format vidéo non pris en charge. Choisis un fichier MP4, MOV, M4V, MKV, WebM ou AVI.")
            uploaded_video.seek(0, 2)
            uploaded_size = uploaded_video.tell()
            uploaded_video.seek(0)
            if uploaded_size > 500 * 1024 * 1024:
                raise RuntimeError("Le fichier dépasse la limite de 500 Mo. Essaie une vidéo plus petite.")
            video = work / f"source{extension}"
            with video.open("wb") as destination:
                shutil.copyfileobj(uploaded_video, destination, length=4 * 1024 * 1024)
        else:
            report("Téléchargement de la vidéo…", 0.02)
            options = {
                "format": "bestvideo[height<=1080]+bestaudio/best[height<=1080]/best",
                "outtmpl": str(work / "source.%(ext)s"),
                "merge_output_format": "mp4",
                "noplaylist": True,
                "max_filesize": 1_000_000_000,
                "quiet": True,
                "no_warnings": True,
            }
            try:
                with yt_dlp.YoutubeDL(options) as downloader:
                    downloader.download([url])
            except yt_dlp.utils.DownloadError as error:
                raise RuntimeError(f"Téléchargement impossible : {error}") from error

            videos = [path for path in work.glob("source.*") if path.suffix not in {".part", ".ytdl"}]
            if not videos:
                raise RuntimeError("Aucun fichier vidéo n’a été créé.")
            video = max(videos, key=lambda path: path.stat().st_size)

        total_duration = video_duration(video)
        effective_range_end = total_duration if range_end is None else range_end
        if range_start >= total_duration:
            raise RuntimeError("Le début de la zone est après la fin de la vidéo.")
        if effective_range_end > total_duration:
            raise RuntimeError("La fin de la zone dépasse la durée de la vidéo.")
        if effective_range_end <= range_start:
            raise RuntimeError("La fin de la zone doit être après son début.")

        report("Extraction de l’audio…", 0.08)
        audio = work / "audio.pcm"
        extraction = subprocess.run(
            [
                "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                "-ss", f"{range_start:.3f}", "-i", str(video),
                "-t", f"{effective_range_end - range_start:.3f}",
                "-map", "0:a:0", "-vn", "-ac", "1", "-ar", "16000",
                "-f", "f32le", "-acodec", "pcm_f32le", str(audio),
            ],
            capture_output=True,
            text=True,
        )
        if extraction.returncode or not audio.exists():
            detail = extraction.stderr.strip() or "Aucune piste audio lisible n’a été trouvée."
            raise RuntimeError(f"Impossible de lire la vidéo ou d’en extraire l’audio : {detail}")
        audio_samples = np.fromfile(audio, dtype=np.float32)
        if audio_samples.size == 0:
            raise RuntimeError("Aucun son n’a été détecté dans cette vidéo.")

        try:
            report("Transcription rapide en cours…", 0.12)
            model = load_model(model_size)
            transcript_iterator, _ = model.transcribe(
                audio_samples,
                language=language or None,
                vad_filter=True,
                beam_size=1,
                word_timestamps=True,
                condition_on_previous_text=False,
            )
            transcript_segments = []
            audio_duration = audio_samples.size / 16_000
            for index, item in enumerate(transcript_iterator, start=1):
                if item.end <= item.start or not item.text.strip():
                    continue
                words = [
                    {
                        "start": float(word.start),
                        "end": float(word.end),
                        "text": word.word,
                    }
                    for word in (item.words or [])
                    if word.end > word.start and word.word.strip()
                ]
                transcript_segments.append(
                    {
                        "start": float(item.start) + range_start,
                        "end": float(item.end) + range_start,
                        "text": item.text.strip(),
                        "words": [
                            {
                                **word,
                                "start": word["start"] + range_start,
                                "end": word["end"] + range_start,
                            }
                            for word in words
                        ],
                    }
                )
                if index % 20 == 0:
                    fraction = 0.12 + 0.62 * min(item.end / max(audio_duration, 1), 1)
                    report(f"Transcription en cours… {int(fraction / 0.74 * 100)} %", fraction)
        except (RuntimeError, OSError, ValueError) as error:
            raise RuntimeError(f"Transcription impossible : {error}") from error

        report("Sélection des passages…", 0.76)
        if selection_mode == "Parties successives":
            clips = choose_sequential_clips(
                transcript_segments, clip_count, minimum, maximum,
                effective_range_end, range_start,
            )
        else:
            clips = choose_clips(
                transcript_segments, clip_count, minimum, maximum,
                range_start, effective_range_end,
            )
        if not clips:
            raise RuntimeError("Aucun passage assez long n’a été détecté dans la transcription.")

        width, height = output_size
        for number, clip in enumerate(clips, start=1):
            report(f"Création du clip {number}/{len(clips)}…", 0.78 + 0.2 * (number - 1) / len(clips))
            duration = clip["end"] - clip["start"]
            stem = f"clip_{number:02}_{int(clip['start'])}s"
            output = work / f"{stem}.mp4"
            ass_path = work / f"{stem}.ass"
            title_path = work / f"{stem}_title.png"
            if selection_mode == "Parties successives":
                series_title = make_clip_title(
                    " ".join(item["text"] for item in clips),
                    title_override,
                )
                title = series_title
                title_subtitle = f"Part {number}"
            else:
                title = make_clip_title(clip["text"], title_override)
                title_subtitle = ""
            write_title_card(title, title_path, width, height, title_subtitle)
            write_dynamic_ass(
                transcript_segments, clip["start"], clip["end"], ass_path,
                layout,
            )
            command = [
                "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                "-ss", f"{clip['start']:.3f}", "-i", str(video),
                "-loop", "1", "-framerate", "30", "-i", str(title_path),
                "-t", f"{duration:.3f}",
            ]
            if layout == "Paysage conservé + texte en bas":
                filter_graph = (
                    "[0:v]split=2[base][land];"
                    f"[base]fps=30,scale={width // 4}:{height // 4}:force_original_aspect_ratio=increase,"
                    f"crop={width // 4}:{height // 4},boxblur=5:2,scale={width}:{height},"
                    "drawbox=x=0:y=0:w=iw:h=ih:color=black@0.18:t=fill[bg];"
                    f"[land]fps=30,scale={width}:{int(height * 0.615)}:force_original_aspect_ratio=decrease[fg];"
                    "[bg][fg]overlay=(W-w)/2:(H-h)/2[baseout];"
                    f"[baseout]ass='{ass_path.as_posix()}'[captioned];"
                    "[1:v]format=rgba[title];"
                    "[captioned][title]overlay=0:0:enable='between(t,0,4)'[outv]"
                )
                command.extend(["-filter_complex", filter_graph, "-map", "[outv]", "-map", "0:a?"])
            else:
                command.extend(
                    [
                        "-filter_complex",
                        f"[0:v]fps=30,scale={width}:{height}:force_original_aspect_ratio=increase,"
                        f"crop={width}:{height},ass='{ass_path.as_posix()}'[captioned];"
                        "[1:v]format=rgba[title];"
                        "[captioned][title]overlay=0:0:enable='between(t,0,4)'[outv]",
                        "-map", "[outv]", "-map", "0:a?",
                    ]
                )
            command.extend(
                [
                    "-c:v", "libx264", "-preset", "superfast", "-crf", "25",
                    "-c:a", "aac", "-b:a", "96k", "-movflags", "+faststart", str(output),
                ]
            )
            result = subprocess.run(command, capture_output=True, text=True)
            if result.returncode:
                raise RuntimeError(f"FFmpeg n’a pas pu créer {output.name} : {result.stderr.strip()}")
            clip["filename"] = output.name
            clip["bytes"] = output.read_bytes()

        report("Préparation du téléchargement…", 0.99)
        archive = io.BytesIO()
        with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
            for path in work.glob("clip_*.mp4"):
                bundle.write(path, arcname=path.name)
        return archive.getvalue(), clips


with st.form("clip-form"):
    source_mode = st.radio("Source vidéo", ["Importer un fichier", "Lien YouTube"], horizontal=True)
    uploaded_file = None
    url = ""
    if source_mode == "Importer un fichier":
        uploaded_file = st.file_uploader("Choisir une vidéo depuis les fichiers du téléphone", type=["mp4", "mov", "m4v", "mkv", "webm", "avi"], help="Taille maximale : 500 Mo.")
    else:
        url = st.text_input("Lien YouTube", placeholder="https://www.youtube.com/watch?v=...")
    selection_mode = st.radio(
        "Sélection des passages",
        ["Moments forts (auto)", "Parties successives"],
        help="Les clips ou parties sont choisis dans la zone temporelle indiquée ci-dessous.",
        horizontal=True,
    )
    range_col1, range_col2 = st.columns(2)
    with range_col1:
        range_start_input = st.text_input(
            "Début de la zone (MM:SS ou HH:MM:SS)",
            value="00:00",
            help="Début de la portion de vidéo dans laquelle chercher les clips.",
        )
    with range_col2:
        range_end_input = st.text_input(
            "Fin de la zone (facultatif)",
            placeholder="Fin de la vidéo",
            help="Laisse vide pour aller jusqu’à la fin de la vidéo.",
        )
    col1, col2 = st.columns(2)
    with col1:
        count_label = "Nombre de parties" if selection_mode == "Parties successives" else "Nombre de clips"
        clip_count = st.slider(count_label, min_value=1, max_value=15, value=1)
        minimum = st.slider("Durée minimale (secondes)", min_value=10, max_value=60, value=50)
    with col2:
        maximum = st.slider("Durée maximale (secondes)", min_value=20, max_value=120, value=120)
        model_size = st.selectbox("Qualité de transcription", ["tiny", "base"], index=0)
        quality_choice = st.selectbox(
            "Qualité vidéo",
            ["Rapide · 720p", "HD · 1080p (plus lent)"],
            help="720p est recommandé pour générer plus vite sur l’hébergement gratuit.",
        )
    language_choice = st.selectbox("Langue de la vidéo", ["Détection automatique", "Français", "English", "Español", "Deutsch"])
    layout = st.selectbox(
        "Mise en page du clip",
        ["Vertical recadré", "Paysage conservé + texte en bas"],
        help="Le mode paysage garde la vidéo entière dans son format d’origine en haut, avec les sous-titres dynamiques dans un panneau en bas.",
    )
    title_override = st.text_input(
        "Titre en haut (facultatif)",
        placeholder="Laisse vide pour un titre auto captivant",
        max_chars=90,
    )
    submitted = st.form_submit_button("Créer mes clips", type="primary")

if submitted:
    if source_mode == "Lien YouTube" and not valid_youtube_url(url):
        st.error("Entre une URL valide de youtube.com ou youtu.be.")
    elif source_mode == "Importer un fichier" and uploaded_file is None:
        st.error("Choisis d’abord une vidéo dans tes fichiers.")
    elif minimum >= maximum:
        st.error("La durée maximale doit être supérieure à la durée minimale.")
    else:
        try:
            range_start = parse_timecode(range_start_input, "Début de la zone")
            range_end = parse_timecode(range_end_input, "Fin de la zone", allow_empty=True)
            if range_start is None:
                raise ValueError("Indique le début de la zone.")
            if range_end is not None and range_end <= range_start:
                raise ValueError("La fin de la zone doit être après son début.")
        except ValueError as error:
            st.error(str(error))
        else:
            languages = {"Détection automatique": "", "Français": "fr", "English": "en", "Español": "es", "Deutsch": "de"}
            try:
                progress_bar = st.progress(0, text="Préparation…")
                status_box = st.status("Préparation du traitement…", expanded=False)

                def update_progress(message: str, fraction: float) -> None:
                    status_box.update(label=message, state="running")
                    progress_bar.progress(fraction, text=message)

                output_size = (720, 1280) if quality_choice == "Rapide · 720p" else (1080, 1920)
                with status_box:
                    archive, clips = create_clips(
                        url=url,
                        clip_count=clip_count,
                        minimum=minimum,
                        maximum=maximum,
                        model_size=model_size,
                        language=languages[language_choice],
                        layout=layout,
                        selection_mode=selection_mode,
                        title_override=title_override,
                        output_size=output_size,
                        range_start=range_start,
                        range_end=range_end,
                        uploaded_video_name=uploaded_file.name if uploaded_file else None,
                        uploaded_video=uploaded_file if uploaded_file else None,
                        progress_callback=update_progress,
                    )
                    status_box.update(label="Clips prêts au téléchargement", state="complete")
                    progress_bar.progress(1.0, text="Terminé")
                st.session_state["clip_archive"] = archive
                st.session_state["clip_results"] = clips
            except RuntimeError as error:
                status_box.update(label="Le traitement a échoué", state="error")
                st.error(str(error))

if "clip_archive" in st.session_state:
    st.success(f"{len(st.session_state['clip_results'])} clip(s) MP4 vertical(aux) prêt(s) à publier, avec sous-titres dynamiques incrustés.")
    st.download_button("Télécharger tous les clips (.zip)", st.session_state["clip_archive"], "clips-youtube.zip", "application/zip", type="primary")
    for index, clip in enumerate(st.session_state["clip_results"], start=1):
        st.write(f"**Clip {index} — {srt_time(clip['start'])[:-4]} à {srt_time(clip['end'])[:-4]}**")
        st.caption(clip["text"])
        st.download_button(
            f"Télécharger le clip {index} (.mp4)",
            data=clip["bytes"],
            file_name=clip["filename"],
            mime="video/mp4",
            key=f"download_clip_{index}",
        )
