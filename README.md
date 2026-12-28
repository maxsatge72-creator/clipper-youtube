# YouTube AutoClip

Application en français : importe un fichier vidéo depuis ton téléphone ou colle un lien YouTube, transcris la vidéo avec Whisper, puis crée des clips verticaux (9:16) avec sous-titres dynamiques incrustés.

> Utilise uniquement des vidéos que tu as le droit de télécharger et de modifier. Vérifie les conditions applicables de YouTube et les droits d’auteur avant de publier les clips. Les passages sont sélectionnés automatiquement à partir de la transcription et doivent être vérifiés avant publication.

## Utiliser l’application sur téléphone (hébergement en ligne)

1. Ouvre [Streamlit Community Cloud](https://share.streamlit.io/) et connecte-toi avec GitHub.
2. Déploie le dépôt `maxsatge72-creator/clipper-youtube`, branche `main`, fichier `app.py`.
3. Ouvre l’adresse `*.streamlit.app`.
4. Dans **Source vidéo**, choisis **Importer un fichier**, sélectionne la vidéo dans les fichiers du téléphone (limite configurée : 500 Mo), choisis le mode, la mise en page et la qualité, puis touche **Créer mes clips**. Tu peux définir la zone temporelle de recherche avec un début et une fin (`MM:SS` ou `HH:MM:SS`) ; laisse la fin vide pour aller jusqu’au bout de la vidéo. Tu peux générer jusqu’à 15 clips ou parties. La durée par défaut est de 50 à 120 secondes. Le mode **Parties successives** découpe les parties dans l’ordre depuis le début de la zone choisie et affiche le même titre suivi de « Part 1 », « Part 2 », etc. ; **Moments forts (auto)** choisit les passages automatiquement. Tu peux saisir un titre ou laisser l’app en proposer un, affiché dans un rectangle blanc arrondi en haut. **Rapide · 720p** est le réglage conseillé pour réduire le temps de rendu ; **HD · 1080p** prend plus longtemps. L’app crée un ZIP avec les vidéos MP4 verticales et leurs sous-titres animés incrustés. Le mode **Paysage conservé + texte en bas** garde l’image complète centrée, avec un fond flouté et des sous-titres dynamiques plus grands qui apparaissent mot par mot.

Streamlit met normalement à jour l’application après un commit. Si l’ancienne version s’affiche, actualise la page ou redémarre l’application depuis son tableau de bord. Garde la page ouverte pendant le traitement : cette application ne possède pas de file de tâches en arrière-plan, et quitter la page peut interrompre le travail. La limite de 500 Mo est une limite de l’application ; la mémoire et le temps de calcul de l’hébergeur peuvent être insuffisants pour certaines grosses vidéos, même si le téléversement réussit.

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

- La sélection privilégie les débuts et fins de phrases ou les pauses détectées, mais la transcription automatique peut se tromper. Vérifie les extraits avant de les partager.
- Les fichiers importés sont traités temporairement par l’hébergeur pendant la session ; évite d’envoyer des vidéos privées ou sensibles.
