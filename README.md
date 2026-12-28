# YouTube AutoClip

Application en français : importe un fichier vidéo depuis ton téléphone ou colle un lien YouTube, transcris la vidéo avec Whisper, puis crée des clips verticaux (9:16) et des fichiers de sous-titres `.srt`.

> Utilise uniquement des vidéos que tu as le droit de télécharger et de modifier. Vérifie les conditions applicables de YouTube et les droits d’auteur avant de publier les clips. Les passages sont sélectionnés automatiquement à partir de la transcription et doivent être vérifiés avant publication.

## Utiliser l’application sur téléphone (hébergement en ligne)

1. Ouvre [Streamlit Community Cloud](https://share.streamlit.io/) et connecte-toi avec GitHub.
2. Déploie le dépôt `maxsatge72-creator/clipper-youtube`, branche `main`, fichier `app.py`.
3. Ouvre l’adresse `*.streamlit.app`.
4. Dans **Source vidéo**, choisis **Importer un fichier**, sélectionne la vidéo dans les fichiers du téléphone (limite 200 Mo), puis touche **Créer mes clips**. L’app crée un ZIP contenant les vidéos MP4 verticales et leurs sous-titres SRT.

Streamlit met normalement à jour l’application après un commit. Si l’ancienne version s’affiche, actualise la page ou redémarre l’application depuis son tableau de bord. Le traitement vidéo est effectué par l’hébergeur et ses ressources gratuites peuvent limiter la durée ou la taille des vidéos.

## Lancer sur un ordinateur

Prérequis : Python 3.10 ou plus récent et FFmpeg installé et disponible dans le `PATH`.

```bash
python -m venv .venv
# Linux/macOS :
source .venv/bin/activate
# Windows PowerShell : .venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
streamlit run app.py
```

## Notes

- La sélection automatique utilise des heuristiques sur la transcription, pas une compréhension parfaite du contenu. Vérifie les extraits avant de les partager.
- Les fichiers importés sont traités temporairement par l’hébergeur pendant la session ; évite d’envoyer des vidéos privées ou sensibles.
