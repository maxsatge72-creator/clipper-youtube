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


def choose_clips(segments: list[dict], count: int, minimum: int, maximum: int) -> list[dict]:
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

    candidates: list[dict] = []
    for first in range(len(units)):
        start = max(0, units[first]["start"] - 0.15)
        text_parts: list[str] = []
        for last in range(first, len(units)):
            end = units[last]["end"] + 0.25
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


EMOJI_KEYWORDS = [
    (re.compile(r"\b(amour|aime\w*|ador\w*|love)\b", re.IGNORECASE), "❤️"),
    (re.compile(r"\b(rire|drôle|drole|marrant\w*|funny|laugh\w*)\b", re.IGNORECASE), "😂"),
    (re.compile(r"\b(incroyable|génial|genial|wow|amazing|awesome)\b", re.IGNORECASE), "🔥"),
    (re.compile(r"\b(pourquoi|comment|réfléch\w*|question|why|think\w*)\b", re.IGNORECASE), "🤔"),
    (re.compile(r"\b(argent|euro\w*|dollar\w*|prix|coût|cout|money|rich\w*)\b", re.IGNORECASE), "💸"),
    (re.compile(r"\b(danger|attention|risque|erreur|problème|probleme|warning|mistake)\b", re.IGNORECASE), "⚠️"),
    (re.compile(r"\b(bravo|gagn\w*|victoire|succès|succes|réussi|reussi|win\w*)\b", re.IGNORECASE), "🎉"),
    (re.compile(r"\b(secret|chut|silence|secret\w*)\b", re.IGNORECASE), "🤫"),
    (re.compile(r"\b(idée|idee|astuce|conseil|apprend\w*|tip\w*)\b", re.IGNORECASE), "💡"),
    (re.compile(r"\b(triste|tristesse|pleur\w*|sad|cry\w*)\b", re.IGNORECASE), "😢"),
]


def emoji_for_word(text: str) -> str:
    for pattern, emoji in EMOJI_KEYWORDS:
        if pattern.search(text):
            return emoji
    return ""


def write_dynamic_ass(
    segments: list[dict],
    start: float,
    end: float,
    path: Path,
    layout: str,
    add_emojis: bool,
) -> None:
    if layout == "Paysage conservé + texte en bas":
        font_size = 78
        margin_v = 235
    else:
        font_size = 82
        margin_v = 390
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
        f"Style: Captions,DejaVu Sans,{font_size},&H00FFFFFF,&H0000FFFF,"
        "&H00202020,&H80000000,-1,0,0,0,100,100,0,0,1,5,2,"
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

            parts = [previous["caption"] for previous in visible_words[:word_index]]
            duration_centiseconds = max(1, round((word["end"] - word["start"]) * 100))
            animation = (
                f"\\kf{duration_centiseconds}\\1c&H0000FFFF&"
                "\\fscx72\\fscy72\\alpha&HFF&"
                "\\t(0,110,\\alpha&H00&\\fscx112\\fscy112)"
                "\\t(110,190,\\fscx100\\fscy100)"
            )
            emoji = emoji_for_word(word["text"]) if add_emojis else ""
            emoji_text = f" {{\\fnNoto Color Emoji\\fs60}}{emoji}{{\\r}}" if emoji else ""
            parts.append(f"{{{animation}}}{word['caption']}{emoji_text}")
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
    add_emojis: bool,
    output_size: tuple[int, int],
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

        report("Extraction de l’audio…", 0.08)
        audio = work / "audio.pcm"
        extraction = subprocess.run(
            ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(video), "-map", "0:a:0", "-vn", "-ac", "1", "-ar", "16000", "-f", "f32le", "-acodec", "pcm_f32le", str(audio)],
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
                        "start": float(item.start),
                        "end": float(item.end),
                        "text": item.text.strip(),
                        "words": words,
                    }
                )
                if index % 20 == 0:
                    fraction = 0.12 + 0.62 * min(item.end / max(audio_duration, 1), 1)
                    report(f"Transcription en cours… {int(fraction / 0.74 * 100)} %", fraction)
        except (RuntimeError, OSError, ValueError) as error:
            raise RuntimeError(f"Transcription impossible : {error}") from error

        report("Sélection des passages…", 0.76)
        clips = choose_clips(transcript_segments, clip_count, minimum, maximum)
        if not clips:
            raise RuntimeError("Aucun passage assez long n’a été détecté dans la transcription.")

        width, height = output_size
        for number, clip in enumerate(clips, start=1):
            report(f"Création du clip {number}/{len(clips)}…", 0.78 + 0.2 * (number - 1) / len(clips))
            duration = clip["end"] - clip["start"]
            stem = f"clip_{number:02}_{int(clip['start'])}s"
            output = work / f"{stem}.mp4"
            ass_path = work / f"{stem}.ass"
            write_dynamic_ass(
                transcript_segments, clip["start"], clip["end"], ass_path,
                layout, add_emojis,
            )
            command = [
                "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                "-ss", f"{clip['start']:.3f}", "-i", str(video), "-t", f"{duration:.3f}",
            ]
            if layout == "Paysage conservé + texte en bas":
                filter_graph = (
                    "[0:v]split=2[base][land];"
                    f"[base]fps=30,scale={width // 4}:{height // 4}:force_original_aspect_ratio=increase,"
                    f"crop={width // 4}:{height // 4},boxblur=5:2,scale={width}:{height}[bg];"
                    f"[land]fps=30,scale={width}:{int(height * 0.615)}:force_original_aspect_ratio=decrease[fg];"
                    "[bg][fg]overlay=(W-w)/2:(H-h)/2,"
                    f"drawbox=y={int(height * 0.72)}:h={height - int(height * 0.72)}:color=black@0.68:t=fill,"
                    f"ass='{ass_path.as_posix()}'[outv]"
                )
                command.extend(["-filter_complex", filter_graph, "-map", "[outv]", "-map", "0:a?"])
            else:
                command.extend(
                    [
                        "-vf",
                        f"fps=30,scale={width}:{height}:force_original_aspect_ratio=increase,"
                        f"crop={width}:{height},ass='{ass_path.as_posix()}'",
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
    col1, col2 = st.columns(2)
    with col1:
        clip_count = st.slider("Nombre de clips", min_value=1, max_value=8, value=1)
        minimum = st.slider("Durée minimale (secondes)", min_value=10, max_value=60, value=20)
    with col2:
        maximum = st.slider("Durée maximale (secondes)", min_value=20, max_value=120, value=45)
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
    add_emojis = st.checkbox("Ajouter des emojis sur certains mots-clés", value=True)
    submitted = st.form_submit_button("Créer mes clips", type="primary")

if submitted:
    if source_mode == "Lien YouTube" and not valid_youtube_url(url):
        st.error("Entre une URL valide de youtube.com ou youtu.be.")
    elif source_mode == "Importer un fichier" and uploaded_file is None:
        st.error("Choisis d’abord une vidéo dans tes fichiers.")
    elif minimum >= maximum:
        st.error("La durée maximale doit être supérieure à la durée minimale.")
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
                    url, clip_count, minimum, maximum, model_size, languages[language_choice],
                    layout, add_emojis,
                    output_size,
                    uploaded_file.name if uploaded_file else None,
                    uploaded_file if uploaded_file else None,
                    update_progress,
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
