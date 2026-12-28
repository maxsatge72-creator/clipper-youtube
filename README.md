# YouTube AutoClip

Une petite application locale en français : colle un lien YouTube, transcris la vidéo avec Whisper, puis crée des clips verticaux (9:16) et des fichiers de sous-titres `.srt`.

> Utilise uniquement des vidéos que tu as le droit de télécharger et de modifier. Vérifie les conditions applicables de YouTube et les droits d’auteur avant de publier les clips. Les passages sont sélectionnés automatiquement à partir de la transcription et doivent être vérifiés avant publication.

## Installation

Prérequis : Python 3.10 ou plus récent et [FFmpeg](https://ffmpeg.org/download.html) installé et disponible dans le `PATH`.

```bash
python -m venv .venv
# Linux/macOS :
source .venv/bin/activate
# Windows PowerShell : .venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
streamlit run app.py
```

L’application s’ouvre dans le navigateur. Colle le lien, règle le nombre et la durée des clips, puis clique sur **Créer mes clips**. Télécharge le ZIP : il contient les vidéos verticales MP4 et leurs sous-titres SRT. Au premier lancement, le modèle Whisper choisi est téléchargé et la transcription peut prendre quelques minutes.

## Notes

- L’application tourne sur ton ordinateur : le dépôt GitHub héberge le code, il ne traite pas la vidéo lui-même.
- La sélection automatique utilise des heuristiques sur la transcription (densité de parole, ponctuation et durée), pas une compréhension parfaite du contenu. Regarde les extraits avant de les partager.
- Les vidéos longues ou volumineuses peuvent demander beaucoup de temps et d’espace disque. Une limite de téléchargement de 1 Go est configurée.
- Pour des raisons de confidentialité, le traitement se fait localement après téléchargement ; le modèle de transcription est téléchargé lors de sa première utilisation.
