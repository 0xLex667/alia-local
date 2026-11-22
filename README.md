# 🤖 A.L.I.A. – Assistant Local Intelligent Autonome

Alia est un assistant personnel en français qui tourne sur ton PC Windows. 💻 Elle répond à l'écrit comme à l'oral, et peut être jointe à distance depuis ton téléphone. 🔒

## ✨ Fonctionnalités

- 💬 **Chat** : réponses qui s'affichent mot par mot, en Markdown.
- 📁 **Projets et discussions** : regroupe, renomme, déplace ou supprime tes conversations.
- 🎙️ **Conversation vocale** : Alia écoute, comprend et répond à voix haute.
- 🌐 **Recherche web** : via l'API Brave Search, avec des sources cliquables.
- 🛠️ **Outils** : ouvre une application ou un site, règle le volume, programme des minuteurs, lance un projet avec Claude Code.
- 🧠 **Mémoire** : retient les informations que tu lui donnes, et les oublie sur demande.
- 🌤️ **Météo** : affichée dans l'en-tête, selon ta localisation (ta ville à domicile, ville donnée par l'adresse IP ailleurs).
- 📊 **Tableau de bord** : indicateurs CPU, mémoire, GPU, durée de session, modèle et voix.
- 🔐 **Permissions** : N1 (exécution directe), N2 (confirmation, avec « toujours autoriser » révocable), N3 (confirmation à chaque fois).
- 🌍 **Accès à distance** : page web protégée par un code, accessible via Tailscale.
- ☁️ **Mode cloud** (structure en place) : choix du fournisseur, à compléter.

## 🏗️ Fonctionnement

- 🦙 **Ollama** fait tourner le modèle de langage en local (`qwen3.5:9b` ou `qwen3.5:4b`).
- 👂 **faster-whisper** transcrit ta voix en texte, sur le processeur (modèle `small`).
- 🔊 **Piper** lit les réponses à voix haute avec une voix française.
- 🧑‍💻 **Claude Code** crée les projets demandés, après ta confirmation.
- 🌡️ **LibreHardwareMonitor** fournit la température CPU affichée dans le tableau de bord. Il doit être lancé en administrateur, avec son serveur web activé ; sans lui, le cadran affiche « N/A ».

## 🚀 Installation

1. 🐍 Installe Python 3.13 et Ollama.
2. 📥 Télécharge le modèle : `ollama pull qwen3.5:9b`.
3. 📦 Installe les dépendances : `py -3.13 -m pip install PyQt6 requests faster-whisper sounddevice numpy psutil`.
4. 📄 Copie `settings.example.json` en `settings.json`, puis renseigne tes valeurs.
5. 🌡️ Pour la température CPU, télécharge LibreHardwareMonitor depuis la page des releases officielles sur GitHub (https://github.com/LibreHardwareMonitor/LibreHardwareMonitor/releases), puis lance-le en administrateur avant Alia et active son serveur web (Options > Remote Web Server > Run, port 8085).
6. ▶️ Lance l'application : `py -3.13 main.py`.

## ⚙️ Réglages à renseigner

Le fichier `settings.json` n'est pas versionné : il contient tes clés et tes coordonnées. Chaque clé est expliquée dans [docs/reglages.md](docs/reglages.md). Les principales :

- 🔑 `brave_api_key` : clé Brave Search, pour la recherche web.
- 📍 `meteo_latitude`, `meteo_longitude`, `meteo_nom` : ta ville, utilisée à domicile.
- 📡 `box_adresse_mac` : adresse MAC de ta box, pour détecter si tu es à la maison.
- 📂 `dossiers_autorises` : dossiers où Claude Code peut créer des projets.
- 🔐 `web_mot_de_passe_hash` : code de la page web, créé à la première ouverture.

## 🌍 Accès à distance avec Tailscale

1. 🧭 Crée un compte gratuit sur Tailscale, et installe l'application sur le PC et sur ton téléphone.
2. 🔗 Connecte les deux appareils avec le même compte.
3. 🔢 Relève l'adresse Tailscale du PC (de la forme 100.x.x.x).
4. 📱 Depuis le téléphone, ouvre `http://100.x.x.x:2020` pour accéder à la page d'Alia.

La page n'écoute que sur l'adresse Tailscale du PC : elle n'est pas accessible depuis Internet ni depuis les autres appareils de ton réseau.

## 📂 Structure

- 📄 `main.py` : application principale.
- 🧩 `memoire.py` : gestion des informations retenues.
- 🌐 `serveur_web.py` : page web d'accès à distance.
- 🖥️ `plateforme_windows.py` : fonctions propres à Windows.
- 🍎 `plateforme_mac.py` : fonctions propres à macOS (pas encore testées sur Mac).
- 🗃️ `settings.json`, `conversations.json`, `projects.json`, `memoire.json` : données locales, non versionnées.

## 🍎 macOS

La version Mac est en préparation, dans les fichiers de plateforme. Elle n'a pas encore été testée sur Mac.