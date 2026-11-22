# Réglages d'Alia

Alia lit ses réglages dans `settings.json`, à côté de `main.py`. Pour commencer, copie `settings.example.json` sous le nom `settings.json`, puis remplis les valeurs. Ne publie jamais ton `settings.json` : il contient tes clés d'API (il est déjà dans `.gitignore`).

La plupart des clés se règlent aussi depuis l'onglet Réglages. Si le fichier n'est pas du JSON valide, Alia l'ignore entièrement et revient aux valeurs par défaut.

## Ollama (mode Local)

- `server_url` : adresse du serveur Ollama, en général `http://localhost:11434`.
- `model_name` : modèle Ollama utilisé pour répondre ; la commande `ollama list` donne les noms installés.

## Recherche web

- `brave_api_key` : clé de l'API Brave Search, à créer sur https://brave.com/search/api/ ; vide, la recherche web est indisponible.

## Apparence et voix

- `theme` : thème de l'interface : `Tableau de bord`, `Cyan`, `Violet` ou `Vert`.
- `font_size` : taille du texte en pixels : `12`, `13` ou `15`.
- `voice_volume` : volume de la voix d'Alia, en pourcentage, de `10` à `100`.
- `piper_exe` : chemin du programme Piper (synthèse vocale) ; vide, Alia cherche `piper` dans le PATH sur Mac, et utilise `E:\venv\Scripts\piper.exe` sous Windows ; lu au démarrage.
- `piper_voice` : chemin du fichier de voix Piper (`.onnx`, à télécharger sur https://huggingface.co/rhasspy/piper-voices) ; vide, Alia utilise `models/fr_FR-siwis-medium.onnx` à côté de `main.py` sur Mac, et `E:\models\fr_FR-siwis-medium.onnx` sous Windows ; lu au démarrage.

## Météo

- `meteo_latitude` : latitude de ta ville, en degrés décimaux (Paris : `48.8566`) ; aucune clé d'API n'est nécessaire, la météo vient d'Open-Meteo.
- `meteo_longitude` : longitude de ta ville, en degrés décimaux (Paris : `2.3522`).
- `meteo_nom` : nom de la ville affiché dans l'en-tête et dans les réponses ; ces trois clés servent à la maison, et en dernier recours ailleurs ; hors de la maison, Alia utilise d'abord la ville trouvée d'après l'adresse IP (ip-api.com).
- `box_adresse_mac` : adresse MAC de ta box (format `AA:BB:CC:DD:EE:FF`), qui permet de savoir si Alia est à la maison ; elle figure dans l'interface de la box, ou dans le résultat de la commande `arp -a`, sur la ligne de l'adresse de la box (souvent `192.168.1.254` ou `192.168.1.1`) ; vide, Alia considère qu'elle n'est pas à la maison.

## Mode Cloud

- `mode` : `local` pour Ollama, `cloud` pour un service en ligne (pas encore implémenté).
- `cloud_fournisseur` : service utilisé en mode Cloud : `claude`, `chatgpt` ou `gemini`.
- `cloud_claude_cle` : clé d'API Anthropic, à créer dans la console Claude (https://platform.claude.com), rubrique API Keys.
- `cloud_claude_modele` : modèle Claude, par exemple `claude-opus-5-5`.
- `cloud_chatgpt_cle` : clé d'API OpenAI, à créer sur https://platform.openai.com/api-keys.
- `cloud_chatgpt_modele` : modèle OpenAI ; vérifie le nom actuel dans la documentation d'OpenAI.
- `cloud_gemini_cle` : clé d'API Gemini, à créer dans Google AI Studio (https://aistudio.google.com/apikey).
- `cloud_gemini_modele` : modèle Gemini ; vérifie le nom actuel dans la documentation de Google.

## Projets Claude Code et permissions

- `dossiers_autorises` : dossiers où l'outil `creer_projet_claude` peut créer un projet, sous la forme nom court → chemin complet ; sans cette clé, l'outil refuse toute création.
- `autorisations_toujours` : outils de niveau N2 autorisés sans confirmation (`ouvrir_application`, `ouvrir_site`) ; se remplit avec la case « Toujours autoriser » et se vide dans l'onglet Réglages.

## Page web (Tailscale)

- `web_mot_de_passe_hash` : hachage du code d'accès à la page web (`http://<adresse Tailscale du PC>:2020`), créé à la première ouverture de la page ; ne le remplis jamais à la main ; vide ou absent, la page propose de créer un code (6 à 10 chiffres) ; pour changer un code oublié, vide cette clé et relance la page.
