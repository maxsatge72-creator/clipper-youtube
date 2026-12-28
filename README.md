# YouTube AutoClip

Application en français : colle un lien YouTube, transcris la vidéo avec Whisper, puis crée des clips verticaux (9:16) et des fichiers de sous-titres `.srt`.

> Utilise uniquement des vidéos que tu as le droit de télécharger et de modifier. Vérifie les conditions applicables de YouTube et les droits d’auteur avant de publier les clips. Les passages sont sélectionnés automatiquement à partir de la transcription et doivent être vérifiés avant publication.

## Utiliser l’application sur téléphone (hébergement en ligne)

Le dépôt GitHub contient le code, mais ne lance pas l’application. Pour obtenir une page web utilisable depuis ton téléphone :

1. Ouvre [Streamlit Community Cloud](https://share.streamlit.io/) et connecte-toi avec GitHub.
2. Choisis **Create app**, puis le dépôt `maxsatge72-creator/clipper-youtube`, la branche `main` et le fichier `app.py`.
3. Clique sur **Deploy**. Une fois le lancement terminé, ouvre l’adresse `*.streamlit.app` sur ton téléphone et colle le lien YouTube.

Si le dépôt privé n’apparaît pas, autorise Streamlit à accéder au dépôt dans les réglages de connexion GitHub. Ne rends pas le dépôt public si tu ne veux pas que son code soit visible. Le premier démarrage installe FFmpeg et les dépendances ; le premier traitement télécharge aussi le petit modèle de transcription. Les ressources gratuites de l’hébergeur peuvent limiter la taille ou la durée des vidéos traitées.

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

L’application s’ouvre dans le navigateur. Au premier lancement, le modèle Whisper choisi est téléchargé et la transcription peut prendre quelques minutes.

## Notes

- La sélection automatique utilise des heuristiques sur la transcription (densité de parole, ponctuation et durée), pas une compréhension parfaite du contenu. Vérifie les extraits avant de les partager.
- Les vidéos volumineuses peuvent demander beaucoup de temps et d’espace disque. Une limite de téléchargement de 1 Go est configurée.
- Le traitement de la vidéo est effectué par l’hébergeur si tu déploies l’application en ligne. En local, il reste sur ton ordinateur après le téléchargement ; les dépendances et le modèle Whisper sont téléchargés lors de leur première utilisation.
