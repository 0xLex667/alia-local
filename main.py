#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Alia - Chat local avec Ollama.
Dépendances : PyQt6, requests, faster-whisper, sounddevice, numpy
Recherche web : API Brave Search (clé dans l'onglet Réglages)
Outils : applications et sites autorisés (avec confirmation), volume, minuteurs, annulation, mémoire
Voix : mode conversation (écoute, transcription, lecture avec Piper, interruption vocale)
Serveur local par défaut : http://localhost:11434
Modèle par défaut : qwen3.5:4b
"""

import sys
import json
import math
import os
import re
import html
import time
import threading
import subprocess
import tempfile
import webbrowser
from datetime import datetime

import requests
import psutil
from PyQt6.QtWidgets import (
    QApplication, QWidget, QVBoxLayout, QHBoxLayout, QFormLayout,
    QLabel, QLineEdit, QPushButton, QTabWidget, QMessageBox,
    QComboBox, QFrame, QScrollArea, QGraphicsDropShadowEffect, QCheckBox,
    QInputDialog, QMenu, QSlider, QGridLayout, QSizePolicy, QDialog,
)
from PyQt6.QtCore import QObject, QThread, pyqtSignal, Qt, QTimer, QPoint, QPointF, QRectF
from PyQt6.QtGui import (QColor, QIcon, QPainter, QPen, QFont, QPolygonF, QRadialGradient,
                         QConicalGradient)
from memoire import save_fact, forget_fact, format_facts
# Fonctions propres au système (son, volume, lancement d'applications) : macOS ou Windows
if sys.platform == "darwin":
    from plateforme_mac import launch_application, change_volume, stop_speaking, play_wav_until
else:
    from plateforme_windows import launch_application, change_volume, stop_speaking, play_wav_until
# Serveur web (discussion depuis un autre appareil, via Tailscale)
from serveur_web import run_web_server

if getattr(sys, "frozen", False):
    BASE_DIR = os.path.dirname(sys.executable)  # dossier de Alia.exe
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ICON_PATH = os.path.join(BASE_DIR, "alia.ico")
SETTINGS_ICON_PATH = os.path.join(BASE_DIR, "Assets", "parametres.png")

DEFAULT_URL = "http://localhost:11434"
DEFAULT_MODEL = "qwen3.5:4b"

# Fournisseurs du mode Cloud : adresse du service et modèle proposé par défaut.
# À VÉRIFIER sur la documentation officielle de chaque service avant d'écrire les appels :
# les adresses et surtout les noms de modèles changent régulièrement.
CLOUD_PROVIDERS = {
    "claude": {
        "label": "Claude",
        "url": "https://api.anthropic.com/v1/messages",
        "model": "claude-haiku-5-5",
    },
    "chatgpt": {
        "label": "ChatGPT",
        "url": "https://api.openai.com/v1/chat/completions",
        "model": "gpt-5",
    },
    "gemini": {
        "label": "Gemini",
        "url": "https://generativelanguage.googleapis.com/v1beta/models",
        "model": "gemini-2.5-pro",
    },
}
DEFAULT_CLOUD_PROVIDER = "claude"
SETTINGS_PATH = os.path.join(BASE_DIR, "settings.json")
CONVERSATIONS_PATH = os.path.join(BASE_DIR, "conversations.json")
PROJECTS_PATH = os.path.join(BASE_DIR, "projects.json")
DEFAULT_TITLE = "Nouvelle discussion"
NO_PROJECT_LABEL = "Sans projet"
ALL_LABEL = "Toutes les discussions"
DEFAULT_PLACEHOLDER = "Écris ton message à Alia..."

# Recherche web : API Brave Search
BRAVE_SEARCH_URL = "https://api.search.brave.com/res/v1/web/search"
WEB_MAX_RESULTS = 5
WEB_TIMEOUT_SECONDS = 15

# Mémoire : extraction des informations personnelles à chaque message
MAX_FACTS_PER_MESSAGE = 10
FACT_EXTRACT_PROMPT = (
    "Tu extrais des informations personnelles stables sur l'utilisateur à partir de son message. "
    "Réponds uniquement avec un objet JSON. Ses clés sont des noms courts en minuscules, sans accents, "
    "par exemple prenom, nom, date_de_naissance, ville, pays, metier, plat_prefere, animal, projet. "
    "Ses valeurs sont des chaînes de texte. "
    "Ne retiens que ce que l'utilisateur dit de lui-même : identité, lieu, goûts, projets, proches. "
    "Ignore les questions, les demandes et les informations sur le monde. "
    "Si rien n'est à retenir, réponds {}."
)

# Voix : reconnaissance locale (faster-whisper) ; taille réglable dans Engine & Providers
WHISPER_MODEL = "small"
WHISPER_SIZES = ["tiny", "base", "small", "medium", "large-v3"]
SAMPLE_RATE = 16000
MIN_RECORDING_SECONDS = 0.5

# Mode conversation : détection de la fin de la phrase
SPEECH_THRESHOLD = 0.004        # niveau sonore minimum pour considérer qu'on parle
SILENCE_SECONDS = 1.2           # silence qui termine la phrase
MAX_UTTERANCE_SECONDS = 30      # durée maximale d'une phrase
WAIT_FOR_SPEECH_SECONDS = 20    # attente sans parole avant de réécouter
LISTEN_TICK_MS = 100

# Interruption vocale : détection de ta voix pendant qu'Alia parle
BARGE_IN_BASELINE_SECONDS = 0.6   # début de la lecture, mesuré comme niveau d'écho
BARGE_IN_FACTOR = 2.5             # ta voix doit être N fois plus forte que cet écho
BARGE_IN_MIN_LEVEL = 0.02         # seuil minimal, même dans une pièce silencieuse
BARGE_IN_SUSTAIN_SECONDS = 0.4    # durée minimale du son fort pour interrompre
BARGE_IN_TICK_MS = 50

# Synthèse vocale : Piper. Les chemins se règlent dans settings.json (piper_exe, piper_voice) ;
# PIPER_EXE et PIPER_VOICE sont lus plus bas, après les fonctions de lecture des réglages.
# Valeurs par défaut si les clés sont absentes :
if sys.platform == "darwin":
    DEFAULT_PIPER_EXE = "piper"     # cherché dans le PATH au démarrage
    DEFAULT_PIPER_VOICE = os.path.join(BASE_DIR, "models", "fr_FR-siwis-medium.onnx")
else:
    DEFAULT_PIPER_EXE = r"E:\venv\Scripts\piper.exe"
    DEFAULT_PIPER_VOICE = r"E:\models\fr_FR-siwis-medium.onnx"
DEFAULT_VOICE_VOLUME = 50       # en pourcentage, entre 10 et 100
VOICE_REPLY_RULE = (
    "Tu es en conversation vocale : ta réponse sera lue à voix haute. "
    "Réponds en deux ou trois phrases maximum, sans liste, sans Markdown "
    "et sans code."
)
BASE_STYLE_RULE = (
    "Réponds avec un ton naturel, comme dans une conversation orale : "
    "des phrases simples, sans répéter les termes de la question. "
    "N'emploie jamais de formules du type « je me souviens que »."
)
MEMORY_RULE = (
    "Utilise ces informations seulement si l'utilisateur pose une question "
    "sur lui, ou si elles changent vraiment la réponse. Ne dis jamais que tu "
    "te souviens de quelque chose, et ne cite jamais un projet, une ville ou "
    "une autre information sans lien avec la demande."
)

# Applications que Alia a le droit d'ouvrir : clé -> (nom affiché, programme)
TOOL_APPS = {
    "bloc-notes": ("Bloc-notes", "notepad.exe"),
    "calculatrice": ("Calculatrice", "calc.exe"),
}

# Sites que Alia a le droit d'ouvrir : clé -> (nom affiché, adresse)
TOOL_SITES = {
    "gmail": ("Gmail", "https://mail.google.com"),
    "youtube": ("YouTube", "https://www.youtube.com"),
}

MINUTEUR_MAX_MINUTES = 180
CLAUDE_TIMEOUT_SECONDS = 300    # délai maximum pour Claude Code (cinq minutes)
CPU_TEMP_REFRESH_SECONDS = 2    # température CPU (LibreHardwareMonitor) relue toutes les 2 s
LHM_DATA_URL = "http://localhost:8085/data.json"   # serveur web de LibreHardwareMonitor

# Météo : Open-Meteo, sans clé d'API
METEO_URL = "https://api.open-meteo.com/v1/forecast"
METEO_TIMEOUT_SECONDS = 10
METEO_REFRESH_MS = 30 * 60 * 1000   # localisation et météo mises à jour toutes les 30 minutes
# Lieu de la météo :
#   1. à la maison (l'adresse MAC de la box, box_adresse_mac dans settings.json, figure
#      dans la table du réseau local) : coordonnées de settings.json ;
#   2. ailleurs : localisation d'après l'adresse IP (ip-api.com, sans clé) ;
#   3. en dernier recours : coordonnées de settings.json.
IP_LOCATION_URL = "http://ip-api.com/json"
IP_LOCATION_TIMEOUT_SECONDS = 5
WEATHER_CODES = {
    0: "ciel dégagé", 1: "peu nuageux", 2: "partiellement nuageux", 3: "couvert",
    45: "brouillard", 48: "brouillard givrant",
    51: "pluie faible", 53: "pluie modérée", 55: "pluie forte",
    56: "pluie verglaçante faible", 57: "pluie verglaçante",
    61: "pluie faible", 63: "pluie modérée", 65: "pluie forte",
    66: "pluie verglaçante faible", 67: "pluie verglaçante",
    71: "neige faible", 73: "neige modérée", 75: "neige forte", 77: "grains de neige",
    80: "averses faibles", 81: "averses modérées", 82: "averses violentes",
    95: "orage", 96: "orage avec grêle", 99: "orage avec forte grêle",
}

# Outils proposés au modèle (format attendu par Ollama)
TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "ouvrir_application",
            "description": (
                "Ouvre une application sur le PC. Utilise cet outil uniquement "
                "si l'utilisateur demande explicitement d'ouvrir une application."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "application": {
                        "type": "string",
                        "enum": list(TOOL_APPS.keys()),
                        "description": "Clé de l'application : bloc-notes ou calculatrice",
                    },
                },
                "required": ["application"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "ouvrir_site",
            "description": (
                "Ouvre un site web dans le navigateur. Utilise cet outil uniquement "
                "si l'utilisateur demande explicitement d'ouvrir un site."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "site": {
                        "type": "string",
                        "enum": list(TOOL_SITES.keys()),
                        "description": "Clé du site : gmail ou youtube",
                    },
                },
                "required": ["site"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "regler_volume",
            "description": (
                "Monte, baisse ou coupe le volume du PC. Utilise cet outil uniquement "
                "si l'utilisateur demande de changer le volume."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": ["monter", "baisser", "couper"],
                        "description": "Action à effectuer sur le volume",
                    },
                },
                "required": ["action"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "minuteur",
            "description": (
                "Programme un rappel vocal après un nombre de minutes. Utilise cet outil "
                "uniquement si l'utilisateur demande un minuteur ou un rappel."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "minutes": {
                        "type": "integer",
                        "description": "Durée en minutes, entre 1 et 180",
                    },
                    "message": {
                        "type": "string",
                        "description": "Ce qu'Alia doit rappeler, par exemple : sortir le gâteau",
                    },
                },
                "required": ["minutes", "message"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "retenir_info",
            "description": (
                "Retient durablement une information sur l'utilisateur : prénom, ville, "
                "goûts, projets. Utilise cet outil quand l'utilisateur te demande de "
                "retenir quelque chose sur lui."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "cle": {"type": "string", "description": "Nom court, par exemple prenom, ville, plat_prefere"},
                    "valeur": {"type": "string", "description": "L'information à retenir"},
                },
                "required": ["cle", "valeur"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "oublier_info",
            "description": (
                "Oublie une information retenue sur l'utilisateur. Utilise cet outil "
                "seulement si l'utilisateur demande explicitement d'oublier quelque chose."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "cle": {"type": "string", "description": "Nom de l'information à oublier"},
                },
                "required": ["cle"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "creer_projet_claude",
            "description": (
                "Crée un dossier de projet et demande à Claude Code de le réaliser. "
                "Utilise cet outil uniquement si l'utilisateur demande explicitement "
                "de créer un projet avec Claude Code."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "nom": {"type": "string", "description": "Nom simple du dossier, par exemple Snake"},
                    "consigne": {"type": "string", "description": "La demande à donner à Claude Code"},
                    "dossier": {
                        "type": "string",
                        "description": (
                            "Nom court d'un dossier autorisé où créer le projet, par exemple "
                            "projets ou archives. Jamais un chemin. Par défaut : projets."
                        ),
                    },
                },
                "required": ["nom", "consigne"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "meteo",
            "description": (
                "Donne la météo actuelle de la ville configurée. Utilise cet outil quand "
                "l'utilisateur demande le temps qu'il fait ou la température dehors."
            ),
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
]

# Niveau de permission de chaque outil :
#   N1 : exécuté directement
#   N2 : confirmation, avec la possibilité de « Toujours autoriser » l'outil
#   N3 : confirmation à chaque fois, jamais d'autorisation permanente
NIVEAUX_OUTILS = {
    "meteo": "N1",
    "minuteur": "N1",
    "retenir_info": "N1",
    "oublier_info": "N1",
    "regler_volume": "N1",
    "ouvrir_application": "N2",
    "ouvrir_site": "N2",
    "creer_projet_claude": "N3",
}

# --- Thèmes ---
THEMES = {
    "Tableau de bord": {
        "bg": "#050508", "card": "#0d0d14", "text": "#e6faff",
        "user": "#00f3ff", "alia": "#00f3ff", "error": "#ff5577",
        "user_bg": "#0b2a33", "alia_bg": "#0d0d14", "error_bg": "#2e0f17",
        "claude": "#ffd166", "claude_bg": "#2a240b",
        "button_border": "1px",
    },
    "Cyan": {
        "bg": "#050508", "card": "#0d0d14", "text": "#e6faff",
        "user": "#00f3ff", "alia": "#bc13fe", "error": "#ff5577",
        "user_bg": "#0b2a33", "alia_bg": "#1d0f2e", "error_bg": "#2e0f17",
    },
    "Violet": {
        "bg": "#050508", "card": "#0d0d14", "text": "#f3e8ff",
        "user": "#bc13fe", "alia": "#00f3ff", "error": "#ff5577",
        "user_bg": "#1f0b33", "alia_bg": "#0b2a33", "error_bg": "#2e0f17",
    },
    "Vert": {
        "bg": "#050508", "card": "#0d0d14", "text": "#e8ffe6",
        "user": "#39ff14", "alia": "#ffd166", "error": "#ff5577",
        "user_bg": "#0f2a12", "alia_bg": "#2a240b", "error_bg": "#2e0f17",
    },
}
DEFAULT_THEME = "Tableau de bord"
FONT_SIZES = {"Petite": 12, "Normale": 13, "Grande": 15}
DEFAULT_FONT_SIZE = 13
MUTED = "#5a6b7a"

# Valeurs courantes, mises à jour par set_theme()
THEME = dict(THEMES[DEFAULT_THEME])
FONT_SIZE = DEFAULT_FONT_SIZE


def set_theme(name, size):
    """Change le thème et la taille du texte utilisés par l'interface."""
    global THEME, FONT_SIZE
    THEME = dict(THEMES.get(name, THEMES[DEFAULT_THEME]))
    FONT_SIZE = size


def build_app_style():
    """Construit la feuille de style de l'application à partir du thème courant."""
    t = THEME
    return f"""
QWidget {{
    background-color: {t['bg']};
    color: {t['text']};
    font-size: {FONT_SIZE}px;
}}
QLineEdit, QComboBox {{
    background-color: {t['card']};
    border: 1px solid {t['user']};
    border-radius: 6px;
    padding: 6px;
}}
QLineEdit:focus {{
    border: 2px solid {t['user']};
}}
QComboBox QAbstractItemView {{
    background-color: {t['card']};
    color: {t['text']};
    selection-background-color: #25254f;
}}
QPushButton {{
    background: #1a1a2e;
    color: {t['user']};
    border: {t.get('button_border', '2px')} solid {t['user']};
    border-radius: 8px;
    padding: 6px 12px;
    font-weight: bold;
}}
QPushButton:hover {{ background: #25254f; }}
QPushButton:disabled {{ color: #555555; border-color: #555555; }}
QPushButton::menu-indicator {{ image: none; width: 0px; }}
QMenu {{
    background-color: {t['card']};
    color: {t['text']};
    border: 1px solid {t['user']};
    padding: 4px;
}}
QMenu::item {{
    padding: 6px 16px;
}}
QMenu::item:selected {{
    background: #25254f;
    color: {t['user']};
}}
QCheckBox {{ color: {t['text']}; spacing: 6px; }}
QCheckBox::indicator {{
    width: 14px; height: 14px;
    border: 1px solid {t['user']};
    border-radius: 3px;
    background: {t['card']};
}}
QCheckBox::indicator:checked {{ background: {t['user']}; }}
QSlider::groove:horizontal {{
    height: 6px;
    background: {t['card']};
    border: 1px solid {t['user']};
    border-radius: 3px;
}}
QSlider::handle:horizontal {{
    background: {t['user']};
    width: 14px;
    margin: -6px 0;
    border-radius: 7px;
}}
QTabWidget::pane {{
    border: 1px solid {t['alia']};
    border-radius: 6px;
}}
QTabBar::tab {{
    background: {t['card']};
    padding: 6px 14px;
    border: 1px solid {t['alia']};
    border-bottom: none;
}}
QTabBar::tab:selected {{ color: {t['user']}; }}
QScrollBar:vertical {{
    background: {t['card']};
    width: 10px;
}}
QScrollBar::handle:vertical {{
    background: {t['user']};
    border-radius: 5px;
    min-height: 30px;
}}
"""


class WebSearchError(Exception):
    """Erreur lors de la recherche web, avec un message lisible."""


# ============================================================================
# RÉGLAGES, PROJETS ET CONVERSATIONS
# ============================================================================

def load_settings_data():
    """Lit settings.json et renvoie son contenu sous forme de dictionnaire."""
    if os.path.exists(SETTINGS_PATH):
        try:
            with open(SETTINGS_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                return data
        except (OSError, json.JSONDecodeError):
            pass
    return {}


def load_settings_file():
    """Renvoie (url, modèle) depuis settings.json, avec les valeurs par défaut."""
    data = load_settings_data()
    url = data.get("server_url") or DEFAULT_URL
    model = data.get("model_name") or DEFAULT_MODEL
    return url, model


def load_brave_key():
    """Renvoie la clé d'API Brave enregistrée, ou une chaîne vide."""
    return str(load_settings_data().get("brave_api_key", "")).strip()


def load_cloud_settings():
    """Renvoie (mode, fournisseur, {fournisseur: (clé API, modèle)}).

    Le mode vaut « local » et le fournisseur « claude » par défaut. Un modèle non renseigné
    prend la valeur par défaut de CLOUD_PROVIDERS.
    """
    data = load_settings_data()
    mode = data.get("mode", "local")
    if mode not in ("local", "cloud"):
        mode = "local"
    provider = data.get("cloud_fournisseur", DEFAULT_CLOUD_PROVIDER)
    if provider not in CLOUD_PROVIDERS:
        provider = DEFAULT_CLOUD_PROVIDER
    credentials = {
        name: (str(data.get(f"cloud_{name}_cle", "")).strip(),
               str(data.get(f"cloud_{name}_modele", "")).strip() or info["model"])
        for name, info in CLOUD_PROVIDERS.items()
    }
    return mode, provider, credentials


def save_cloud_settings(mode, provider, credentials):
    """Enregistre le mode, le fournisseur et la clé et le modèle de chaque fournisseur."""
    data = load_settings_data()
    data["mode"] = mode
    data["cloud_fournisseur"] = provider
    for name, (api_key, model) in credentials.items():
        data[f"cloud_{name}_cle"] = api_key
        data[f"cloud_{name}_modele"] = model
    with open(SETTINGS_PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=4)


def load_theme_prefs():
    """Renvoie (nom du thème, taille du texte) enregistrés, avec les valeurs par défaut."""
    data = load_settings_data()
    name = data.get("theme", DEFAULT_THEME)
    if name not in THEMES:
        name = DEFAULT_THEME
    size = data.get("font_size", DEFAULT_FONT_SIZE)
    if size not in FONT_SIZES.values():
        size = DEFAULT_FONT_SIZE
    return name, size


def save_settings_file(url, model, brave_key, theme, font_size):
    """Met à jour settings.json sans perdre les autres valeurs."""
    data = load_settings_data()
    data.update({
        "server_url": url,
        "model_name": model,
        "brave_api_key": brave_key,
        "theme": theme,
        "font_size": font_size,
    })
    with open(SETTINGS_PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=4)


def load_piper_paths():
    """Renvoie (programme Piper, fichier de voix) : settings.json, sinon valeurs par défaut du système."""
    import shutil

    data = load_settings_data()
    exe = str(data.get("piper_exe", "")).strip() or DEFAULT_PIPER_EXE
    voice = str(data.get("piper_voice", "")).strip() or DEFAULT_PIPER_VOICE
    if not os.path.isabs(exe):
        exe = shutil.which(exe) or exe     # « piper » seul : recherche dans le PATH
    return exe, voice


# Lus au démarrage ; la voix est aussi mise à jour par Customise Assistant et Engine & Providers
PIPER_EXE, PIPER_VOICE = load_piper_paths()


def find_piper_voices():
    """Voix Piper téléchargées : fichiers .onnx accompagnés de leur .onnx.json,
    dans le dossier de la voix actuelle, celui de la voix par défaut et models/ d'Alia."""
    import glob

    folders = {os.path.dirname(PIPER_VOICE), os.path.dirname(DEFAULT_PIPER_VOICE),
               os.path.join(BASE_DIR, "models")}
    voices = set()
    for folder in folders:
        for path in glob.glob(os.path.join(folder, "*.onnx")):
            if os.path.exists(path + ".json"):
                voices.add(os.path.normpath(path))
    return sorted(voices, key=lambda p: os.path.basename(p).lower())


def load_whisper_size():
    """Taille du modèle Whisper choisie (clé whisper_taille), « small » par défaut."""
    size = load_settings_data().get("whisper_taille", WHISPER_MODEL)
    return size if size in WHISPER_SIZES else WHISPER_MODEL


def load_assistant_color():
    """Couleur de l'assistant quand il parle (clé couleur_assistant), ou None : couleur du thème."""
    value = str(load_settings_data().get("couleur_assistant", "")).strip()
    return value if QColor.isValidColorName(value) else None


ASSISTANT_COLOR = load_assistant_color()


def assistant_color():
    """Couleur de l'icosaèdre quand l'assistant parle : la couleur choisie, sinon celle du thème."""
    return ASSISTANT_COLOR or THEME["alia"]


def user_name_rule():
    """Consigne donnant le nom de l'utilisateur (clé nom_utilisateur), ou chaîne vide."""
    name = str(load_settings_data().get("nom_utilisateur", "")).strip()
    if not name:
        return ""
    return f"L'utilisateur s'appelle {name}. Adresse-toi à lui par son nom quand c'est naturel."


def list_audio_devices(kind):
    """Noms des micros (kind="input") ou haut-parleurs ("output") de l'API audio par défaut."""
    import sounddevice as sd

    channels = "max_input_channels" if kind == "input" else "max_output_channels"
    hostapi = sd.query_devices(kind=kind)["hostapi"]
    names = []
    for device in sd.query_devices():
        if device["hostapi"] == hostapi and device[channels] > 0 and device["name"] not in names:
            names.append(device["name"])
    return names


def resolve_audio_device(name, kind):
    """Numéro du périphérique choisi, ou None (périphérique du système) s'il est vide ou absent."""
    if not name:
        return None
    import sounddevice as sd

    channels = "max_input_channels" if kind == "input" else "max_output_channels"
    hostapi = sd.query_devices(kind=kind)["hostapi"]
    for index, device in enumerate(sd.query_devices()):
        if device["name"] == name and device["hostapi"] == hostapi and device[channels] > 0:
            return index
    return None


def load_voice_volume():
    """Renvoie le volume de la voix en pourcentage (entre 10 et 100)."""
    value = load_settings_data().get("voice_volume", DEFAULT_VOICE_VOLUME)
    try:
        return max(10, min(100, int(value)))
    except (TypeError, ValueError):
        return DEFAULT_VOICE_VOLUME


def save_voice_volume(volume):
    """Enregistre le volume de la voix dans settings.json sans toucher aux autres réglages."""
    data = load_settings_data()
    data["voice_volume"] = int(volume)
    with open(SETTINGS_PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=4)


def load_claude_code_api():
    """Vrai si Claude Code doit utiliser la clé API (clé claude_code_api de settings.json, décochée par défaut)."""
    return load_settings_data().get("claude_code_api", False) is True


def save_claude_code_api(enabled):
    """Enregistre le choix clé API / abonnement pour Claude Code sans toucher aux autres réglages."""
    data = load_settings_data()
    data["claude_code_api"] = bool(enabled)
    with open(SETTINGS_PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=4)


def update_settings(values):
    """Met à jour plusieurs réglages de settings.json sans toucher aux autres.

    Si settings.json existe mais ne se lit pas, n'écrit rien et lève SettingsUnreadableError.
    """
    data = {}
    if os.path.exists(SETTINGS_PATH):
        try:
            with open(SETTINGS_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, json.JSONDecodeError) as e:
            raise SettingsUnreadableError(
                f"settings.json est illisible ({e}). Rien n'a été enregistré : "
                "corrige le fichier, puis réessaie."
            )
        if not isinstance(data, dict):
            raise SettingsUnreadableError(
                "settings.json ne contient pas un objet JSON. Rien n'a été enregistré."
            )
    data.update(values)
    with open(SETTINGS_PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=4)


def load_always_allowed():
    """Outils N2 autorisés sans confirmation (clé autorisations_toujours de settings.json).

    Un outil qui n'est pas de niveau N2 est ignoré, même s'il figure dans le fichier.
    """
    names = load_settings_data().get("autorisations_toujours", [])
    if not isinstance(names, list):
        return []
    return [n for n in names if NIVEAUX_OUTILS.get(n) == "N2"]


class SettingsUnreadableError(Exception):
    """settings.json existe mais ne se lit pas : on refuse de l'écraser."""


def save_always_allowed(names):
    """Enregistre la liste des outils toujours autorisés sans toucher aux autres réglages.

    Si settings.json existe mais ne se lit pas, n'écrit rien et lève SettingsUnreadableError :
    réécrire le fichier ferait perdre tous les autres réglages.
    """
    data = {}
    if os.path.exists(SETTINGS_PATH):
        try:
            with open(SETTINGS_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, json.JSONDecodeError) as e:
            raise SettingsUnreadableError(
                f"settings.json est illisible ({e}). Rien n'a été enregistré : "
                "corrige le fichier, puis réessaie."
            )
        if not isinstance(data, dict):
            raise SettingsUnreadableError(
                "settings.json ne contient pas un objet JSON. Rien n'a été enregistré."
            )
    data["autorisations_toujours"] = sorted(set(names))
    with open(SETTINGS_PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=4)


def fetch_installed_models(url):
    """Renvoie la liste des modèles installés dans Ollama. Lève une exception si injoignable."""
    response = requests.get(f"{url.rstrip('/')}/api/tags", timeout=3)
    response.raise_for_status()
    return [m["name"] for m in response.json().get("models", []) if "name" in m]


def load_projects():
    """Charge la liste des noms de projets (liste vide si absente)."""
    if os.path.exists(PROJECTS_PATH):
        try:
            with open(PROJECTS_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, list):
                return [str(p) for p in data if str(p).strip()]
        except (OSError, json.JSONDecodeError):
            pass
    return []


def save_projects(projects):
    """Écrit la liste des projets dans projects.json."""
    try:
        with open(PROJECTS_PATH, "w", encoding="utf-8") as f:
            json.dump(projects, f, indent=4, ensure_ascii=False)
    except OSError as e:
        print(f"Sauvegarde des projets impossible : {e}")


def load_conversations():
    """Charge la liste des conversations sauvegardées (liste vide si absente)."""
    if os.path.exists(CONVERSATIONS_PATH):
        try:
            with open(CONVERSATIONS_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, list):
                return data
        except (OSError, json.JSONDecodeError):
            pass
    return []


def save_conversations(conversations):
    """Écrit toutes les conversations dans conversations.json."""
    try:
        with open(CONVERSATIONS_PATH, "w", encoding="utf-8") as f:
            json.dump(conversations, f, indent=4, ensure_ascii=False)
    except OSError as e:
        print(f"Sauvegarde des conversations impossible : {e}")


def new_conversation(project=""):
    """Crée une conversation vide, rangée dans un projet ou dans « Sans projet »."""
    return {
        "title": DEFAULT_TITLE,
        "project": project,
        "created": datetime.now().isoformat(timespec="seconds"),
        "messages": [],
    }


def index_of(item, items):
    """Position d'un élément dans une liste, en comparant les objets (pas leur contenu)."""
    for i, candidate in enumerate(items):
        if candidate is item:
            return i
    return -1


# ============================================================================
# OUTILS
# ============================================================================

def open_allowed_application(key):
    """Ouvre une application de la liste autorisée. Renvoie un message pour le modèle."""
    if key not in TOOL_APPS:
        return "Application non autorisée."
    label, program = TOOL_APPS[key]
    return launch_application(label, program)


def open_allowed_site(key):
    """Ouvre un site de la liste autorisée dans le navigateur. Renvoie un message pour le modèle."""
    if key not in TOOL_SITES:
        return "Site non autorisé."
    label, url = TOOL_SITES[key]
    try:
        webbrowser.open(url)
    except Exception as e:
        return f"Impossible d'ouvrir {label} : {e}"
    return f"{label} a été ouvert dans le navigateur."


def load_allowed_dirs():
    """Dossiers autorisés pour les projets Claude : nom court -> chemin complet.

    Lus uniquement dans settings.json (clé dossiers_autorises), sans dossier par défaut :
    renvoie un dictionnaire vide si la clé est absente ou le fichier illisible.
    Seuls les chemins absolus sont gardés.
    """
    data = load_settings_data().get("dossiers_autorises")
    allowed = {}
    if isinstance(data, dict):
        for name, path in data.items():
            name, path = str(name).strip().lower(), str(path or "").strip()
            if name and path and os.path.isabs(path):
                allowed[name] = path
    return allowed


def safe_project_name(nom):
    """Renvoie le nom de dossier s'il est simple, ou None s'il contient un chemin ou un caractère interdit."""
    nom = str(nom or "").strip()
    if not nom or ".." in nom or nom.endswith((".", " ")):
        return None
    if re.search(r'[<>:"/\\|?*\x00-\x1f]', nom):
        return None
    return nom


def parse_confirmation(text):
    """« non » annule toujours ; seul un « oui » clair (rien d'autre) confirme ; sinon None."""
    words = re.findall(r"[a-zàâäçéèêëîïôöùûüÿœ']+", (text or "").lower())
    if "non" in words:
        return "non"
    if words and all(w == "oui" for w in words):
        return "oui"
    return None


class ClaudeProjectWorker(QThread):
    """Crée le dossier du projet puis lance Claude Code (claude -p), sans shell, avec un délai maximum."""

    def __init__(self, folder, consigne, parent=None):
        super().__init__(parent)
        self.folder = folder
        self.consigne = consigne
        self.output = ""
        self.success = False   # vrai seulement si Claude Code s'est terminé sans erreur
        self.process = None
        self.cancelled = False

    def cancel(self):
        """Arrête Claude Code (et ses sous-processus) ; appelé depuis l'interface."""
        self.cancelled = True
        process = self.process
        if process is not None and process.poll() is None:
            if os.name == "nt":
                subprocess.run(["taskkill", "/F", "/T", "/PID", str(process.pid)],
                               capture_output=True,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            else:
                process.kill()

    def run(self):
        try:
            os.makedirs(self.folder, exist_ok=True)
            if self.cancelled:
                self.output = "Tâche annulée : Claude Code n'a pas été lancé."
                return
            # Environnement propre au processus lancé par Alia : celui de Windows n'est pas modifié.
            # Case cochée : clé API de settings.json. Décochée : abonnement, sans ANTHROPIC_API_KEY.
            env = os.environ.copy()
            env.pop("ANTHROPIC_API_KEY", None)
            notice = ""
            if load_claude_code_api():
                api_key = str(load_settings_data().get("cloud_claude_cle", "")).strip()
                if api_key:
                    env["ANTHROPIC_API_KEY"] = api_key
                else:
                    notice = "Aucune clé API Claude enregistrée : Claude Code passe par le cloud.\n\n"
            # acceptEdits : Claude Code peut créer et modifier des fichiers, pas lancer de commandes
            self.process = subprocess.Popen(
                ["claude", "-p", "--permission-mode", "acceptEdits", self.consigne],
                cwd=self.folder, env=env, stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                text=True, encoding="utf-8", errors="replace",
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            try:
                stdout, stderr = self.process.communicate(timeout=CLAUDE_TIMEOUT_SECONDS)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.communicate()
                raise
            if self.cancelled:
                self.output = "Tâche annulée : Claude Code a été arrêté."
                return
            output = (stdout or "").strip()
            if self.process.returncode != 0:
                details = (stderr or "").strip() or output
                output = f"Claude Code s'est arrêté avec une erreur (code {self.process.returncode}).\n{details}"
            self.output = notice + (output or "Claude Code n'a rien renvoyé.")
            self.success = self.process.returncode == 0
        except FileNotFoundError:
            self.output = "Claude Code introuvable : vérifie que la commande claude est installée."
        except subprocess.TimeoutExpired:
            self.output = "Claude Code n'a pas terminé en cinq minutes : il a été arrêté."
        except OSError as e:
            self.output = f"Impossible de lancer Claude Code : {e}"


def lhm_cpu_temperature(data):
    """Température du processeur dans l'arbre data.json de LibreHardwareMonitor, ou None.

    Capteur préféré : « CPU Package » (Intel) ou « Core (Tctl/Tdie) » (AMD), sinon le plus
    chaud des capteurs de température du processeur.
    """
    sensors = {}

    def walk(node, in_cpu=False, in_temps=False):
        image = str(node.get("ImageURL", "")).lower()
        text = str(node.get("Text", ""))
        sensor_id = str(node.get("SensorId", ""))
        in_cpu = in_cpu or "cpu.png" in image
        in_temps = in_temps or (in_cpu and text == "Temperatures")
        is_cpu_temp = re.match(r"^/(intel|amd)cpu/\d+/temperature/", sensor_id) or (
            in_temps and not node.get("Children"))
        if is_cpu_temp:
            match = re.search(r"-?\d+(?:[.,]\d+)?", str(node.get("Value", "")))
            if match:
                sensors[text] = float(match.group().replace(",", "."))
        for child in node.get("Children") or []:
            walk(child, in_cpu, in_temps)

    walk(data)
    preferred = [v for n, v in sensors.items() if "Package" in n or "Tctl" in n or "Tdie" in n]
    values = preferred or list(sensors.values())
    return round(max(values)) if values else None


class TaskQueue(QObject):
    """File de tâches en mémoire : une seule tâche à la fois, dans l'ordre d'arrivée.

    Rien n'est enregistré dans un fichier : la liste disparaît à la fermeture d'Alia.
    Le signal changed est émis à chaque ajout et à chaque changement d'état.
    """

    changed = pyqtSignal()

    WAITING, RUNNING, DONE, FAILED = "en attente", "en cours", "terminée", "échouée"
    MAX_KEPT = 50   # au-delà, les plus anciennes tâches finies sont oubliées
    KEEP_FINISHED_MS = 5 * 60 * 1000   # une tâche finie reste visible cinq minutes

    def __init__(self, parent=None):
        super().__init__(parent)
        self.tasks = []         # {id, libelle, etat, debut}, dans l'ordre d'arrivée
        self._starters = {}     # id -> fonction qui lance le travail de la tâche
        self._cancellers = {}   # id -> fonction qui arrête le travail en cours (facultative)
        self._next_id = 1
        self._current = None

    def add(self, label, start, cancel=None):
        """Ajoute une tâche et la lance dès que c'est son tour.

        start(done) lance le travail ; il doit appeler done(True) ou done(False) à la fin.
        cancel(), s'il est donné, arrête le travail en cours ; done doit quand même être appelé.
        """
        task = {"id": self._next_id, "libelle": label, "etat": self.WAITING, "debut": None}
        self._next_id += 1
        self.tasks.append(task)
        self._starters[task["id"]] = start
        if cancel is not None:
            self._cancellers[task["id"]] = cancel
        self._forget_old()
        self.changed.emit()
        self._run_next()
        return task

    def recent(self, count):
        """Les dernières tâches, de la plus récente à la plus ancienne."""
        return list(reversed(self.tasks[-count:]))

    def _run_next(self):
        if self._current is not None:
            return
        task = next((t for t in self.tasks if t["etat"] == self.WAITING), None)
        if task is None:
            return
        self._current = task
        task["etat"] = self.RUNNING
        task["debut"] = datetime.now()
        self.changed.emit()
        start = self._starters.pop(task["id"])
        try:
            start(lambda ok, t=task: self._finish(t, ok))
        except Exception:
            self._finish(task, False)

    def cancel(self, task_id):
        """Annule une tâche en attente ou en cours et la retire de la liste."""
        task = next((t for t in self.tasks if t["id"] == task_id), None)
        if task is None or task["etat"] not in (self.WAITING, self.RUNNING):
            return
        self.tasks.remove(task)
        self._starters.pop(task_id, None)
        cancel = self._cancellers.pop(task_id, None)
        if task is self._current:
            # La tâche suivante ne partira qu'une fois le travail réellement arrêté (done)
            task["annulee"] = True
            if cancel is not None:
                cancel()
        self.changed.emit()

    def _finish(self, task, ok):
        if task is not self._current:
            return
        self._current = None
        self._cancellers.pop(task["id"], None)
        if not task.get("annulee"):
            task["etat"] = self.DONE if ok else self.FAILED
            QTimer.singleShot(self.KEEP_FINISHED_MS, lambda t=task: self._expire(t))
        self.changed.emit()
        self._run_next()

    def _expire(self, task):
        """Cinq minutes après sa fin, la tâche disparaît de la liste."""
        if task in self.tasks:
            self.tasks.remove(task)
            self.changed.emit()

    def _forget_old(self):
        finished = (self.DONE, self.FAILED)
        while len(self.tasks) > self.MAX_KEPT:
            old = next((t for t in self.tasks if t["etat"] in finished), None)
            if old is None:
                break
            self.tasks.remove(old)


class WeatherError(Exception):
    """Météo impossible à récupérer : réseau ou réponse illisible."""


def load_weather_place():
    """Renvoie (latitude, longitude, nom) depuis settings.json, ou None si la météo n'est pas configurée."""
    data = load_settings_data()
    try:
        latitude = float(data["meteo_latitude"])
        longitude = float(data["meteo_longitude"])
    except (KeyError, TypeError, ValueError):
        return None
    name = str(data.get("meteo_nom", "")).strip()
    return (latitude, longitude, name) if name else None


def locate_by_ip():
    """Renvoie (latitude, longitude, ville) d'après l'adresse IP, ou None si le service échoue."""
    try:
        response = requests.get(IP_LOCATION_URL, timeout=IP_LOCATION_TIMEOUT_SECONDS)
        response.raise_for_status()
        data = response.json()
        if data.get("status") != "success":
            return None
        city = str(data.get("city") or "").strip()
        return (float(data["lat"]), float(data["lon"]), city or "Position inconnue")
    except (requests.RequestException, KeyError, TypeError, ValueError):
        return None


def normalize_mac(text):
    """« AA:BB:CC:DD:EE:FF », « aa-bb-… » ou « 0:1a:… » (macOS) -> « aabbccddeeff » ; None si invalide."""
    parts = re.split(r"[:-]", str(text or "").strip().lower())
    if len(parts) != 6 or not all(re.fullmatch(r"[0-9a-f]{1,2}", p) for p in parts):
        return None
    return "".join(p.zfill(2) for p in parts)


def is_at_home():
    """Vrai si l'adresse MAC de la box (box_adresse_mac) figure dans la table du réseau local.

    Lit seulement la table locale (arp -a) : aucune requête n'est envoyée à la box.
    Sans clé valide dans settings.json, on considère qu'on n'est pas à la maison.
    """
    box_mac = normalize_mac(load_settings_data().get("box_adresse_mac"))
    if box_mac is None:
        return False
    try:
        table = subprocess.run(
            ["arp", "-a"], capture_output=True, text=True, errors="replace", timeout=5,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return False
    found = re.findall(r"(?<![0-9a-f:-])(?:[0-9a-f]{1,2}[:-]){5}[0-9a-f]{1,2}(?![0-9a-f:-])",
                       table.lower())
    return box_mac in {normalize_mac(mac) for mac in found}


def format_temperature(value):
    """8.9 -> « 8,9 °C »."""
    return f"{value:.1f}".replace(".", ",") + " °C"


def fetch_weather():
    """Météo actuelle : {nom, temperature, temps}, ou None si aucun lieu n'est connu.

    À la maison, le lieu vient des coordonnées de settings.json ; ailleurs, de l'adresse IP,
    avec settings.json en dernier recours. Lève WeatherError en cas de problème réseau
    avec Open-Meteo.
    """
    home = load_weather_place() if is_at_home() else None
    place = home or locate_by_ip() or load_weather_place()
    if place is None:
        return None
    latitude, longitude, name = place
    try:
        response = requests.get(
            METEO_URL,
            params={"latitude": latitude, "longitude": longitude,
                    "current": "temperature_2m,weather_code"},
            timeout=METEO_TIMEOUT_SECONDS,
        )
        response.raise_for_status()
        current = response.json()["current"]
        return {
            "nom": name,
            "temperature": float(current["temperature_2m"]),
            "temps": WEATHER_CODES.get(int(current["weather_code"]), "temps inconnu"),
        }
    except (KeyError, TypeError, ValueError):
        raise WeatherError("Réponse d'Open-Meteo illisible, météo indisponible.")
    except requests.exceptions.Timeout:
        raise WeatherError(f"Open-Meteo n'a pas répondu en {METEO_TIMEOUT_SECONDS} secondes.")
    except requests.exceptions.ConnectionError:
        raise WeatherError("Impossible de joindre Open-Meteo : vérifie la connexion Internet.")
    except requests.exceptions.HTTPError as e:
        raise WeatherError(f"Open-Meteo a renvoyé une erreur (code {e.response.status_code}).")
    except requests.RequestException as e:
        raise WeatherError(f"Erreur réseau pendant la récupération de la météo : {e}")


# Dernier relevé météo, mis à jour en arrière-plan : l'outil meteo le lit sans attendre
_last_weather = None          # (météo, heure du relevé)
_last_weather_error = ""      # dernière erreur de récupération, s'il y en a une


def update_weather_cache():
    """Récupère la météo et la garde en mémoire (hors du fil de l'interface).

    Renvoie le texte à afficher dans l'en-tête.
    """
    global _last_weather, _last_weather_error
    try:
        weather = fetch_weather()
    except WeatherError as e:
        _last_weather_error = str(e)
        return "Météo indisponible"
    if weather is None:
        _last_weather_error = ("aucune coordonnée dans settings.json, et localisation "
                               "par l'adresse IP impossible")
        return "Météo indisponible"
    _last_weather = (weather, datetime.now())
    _last_weather_error = ""
    return (f"{weather['nom']} : {format_temperature(weather['temperature'])}, "
            f"{weather['temps']}")


def weather_report():
    """Outil meteo : répond tout de suite avec le dernier relevé, sans appeler Internet."""
    if _last_weather is None:
        # Aucun relevé encore : on en demande un en arrière-plan, sans attendre
        threading.Thread(target=update_weather_cache, daemon=True).start()
        reason = f" ({_last_weather_error})" if _last_weather_error else ""
        return f"Météo pas encore disponible{reason}, réessaie dans un instant."
    weather, when = _last_weather
    return (f"À {weather['nom']}, il fait {format_temperature(weather['temperature'])}, "
            f"{weather['temps']} (relevé à {when:%H} h {when:%M}).")


class WeatherWorker(QThread):
    """Récupère la météo en arrière-plan pour le menu latéral et la garde pour l'outil."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.text = "Météo indisponible"

    def run(self):
        self.text = update_weather_cache()


# ============================================================================
# MÉMOIRE : EXTRACTION DES INFORMATIONS PERSONNELLES
# ============================================================================

def parse_facts(content):
    """Lit la réponse JSON du modèle. Renvoie un dictionnaire de chaînes, ou {} si illisible."""
    try:
        try:
            data = json.loads(content)
        except json.JSONDecodeError:
            match = re.search(r"\{.*\}", content or "", re.S)
            data = json.loads(match.group(0)) if match else {}
        if not isinstance(data, dict):
            return {}
        facts = {}
        for key, value in data.items():
            value = str(value).strip()
            if str(key).strip() and value:
                facts[str(key)] = value
            if len(facts) >= MAX_FACTS_PER_MESSAGE:
                break
        return facts
    except Exception:
        return {}


class FactExtractWorker(QThread):
    """Demande au modèle les informations personnelles contenues dans un message.

    Appel séparé de la conversation, sans outils : un petit modèle y réussit bien
    mieux que lorsqu'il doit choisir lui-même d'appeler un outil.
    """

    facts_ready = pyqtSignal(object)

    def __init__(self, url, model, text, parent=None):
        super().__init__(parent)
        self.url = url.rstrip("/")
        self.model = model
        self.text = text

    def run(self):
        facts = {}
        try:
            payload = {
                "model": self.model,
                "messages": [
                    {"role": "system", "content": FACT_EXTRACT_PROMPT},
                    {"role": "user", "content": self.text},
                ],
                "stream": False,
                "format": "json",
                "think": False,
                "options": {"temperature": 0, "num_predict": 200},
            }
            response = requests.post(f"{self.url}/api/chat", json=payload, timeout=60)
            if response.status_code == 200:
                content = response.json().get("message", {}).get("content", "")
                facts = parse_facts(content)
        except Exception as e:
            print(f"[Memoire] extraction ignorée : {e}")
        self.facts_ready.emit(facts)


# ============================================================================
# VOIX : ÉCOUTE, RECONNAISSANCE ET LECTURE
# ============================================================================

class VoiceListener:
    """Écoute le micro et détecte seule la fin de chaque phrase."""

    def __init__(self):
        self.frames = []
        self.stream = None
        self.heard_speech = False
        self.started = 0.0
        self.last_loud = 0.0

    def start(self):
        import sounddevice as sd

        self.frames = []
        self.heard_speech = False
        self.started = time.monotonic()
        self.last_loud = self.started

        def callback(indata, frames, time_info, status):
            import numpy as np

            self.frames.append(indata.copy())
            level = float(np.sqrt(np.mean(np.square(indata))))
            if level > SPEECH_THRESHOLD:
                self.heard_speech = True
                self.last_loud = time.monotonic()

        self.stream = sd.InputStream(
            samplerate=SAMPLE_RATE, channels=1, dtype="float32", callback=callback,
            device=resolve_audio_device(load_settings_data().get("micro"), "input"),
        )
        self.stream.start()

    def should_end(self):
        """Renvoie 'done' si la phrase est finie, 'timeout' si personne n'a parlé, sinon None."""
        now = time.monotonic()
        if self.heard_speech:
            if now - self.last_loud >= SILENCE_SECONDS:
                return "done"
            if now - self.started >= MAX_UTTERANCE_SECONDS:
                return "done"
            return None
        if now - self.started >= WAIT_FOR_SPEECH_SECONDS:
            return "timeout"
        return None

    def stop(self):
        import numpy as np

        if self.stream is not None:
            self.stream.stop()
            self.stream.close()
            self.stream = None
        if not self.frames:
            return np.zeros(0, dtype="float32")
        return np.concatenate(self.frames, axis=0).flatten()


class BargeInListener:
    """Écoute le micro pendant qu'Alia parle, pour détecter une interruption.

    Le niveau mesuré au début de la lecture contient déjà l'écho de la voix d'Alia :
    seul un son nettement plus fort que cet écho, et maintenu assez longtemps,
    est considéré comme ta voix.
    """

    def __init__(self):
        self.stream = None
        self.started = 0.0
        self.baseline_levels = []
        self.baseline = None
        self.loud_since = None
        self.triggered = False
        self._lock = threading.Lock()

    def start(self):
        import sounddevice as sd

        self.started = time.monotonic()
        self.stream = sd.InputStream(
            samplerate=SAMPLE_RATE, channels=1, dtype="float32", callback=self._callback,
            device=resolve_audio_device(load_settings_data().get("micro"), "input"),
        )
        self.stream.start()

    def _callback(self, indata, frames, time_info, status):
        import numpy as np

        level = float(np.sqrt(np.mean(np.square(indata))))
        now = time.monotonic()
        with self._lock:
            if self.triggered:
                return
            if self.baseline is None:
                if now - self.started < BARGE_IN_BASELINE_SECONDS:
                    self.baseline_levels.append(level)
                    return
                self.baseline = (
                    float(np.median(self.baseline_levels)) if self.baseline_levels else 0.0
                )
            threshold = max(BARGE_IN_MIN_LEVEL, self.baseline * BARGE_IN_FACTOR)
            if level > threshold:
                if self.loud_since is None:
                    self.loud_since = now
                elif now - self.loud_since >= BARGE_IN_SUSTAIN_SECONDS:
                    self.triggered = True
            else:
                self.loud_since = None

    def is_triggered(self):
        with self._lock:
            return self.triggered

    def stop(self):
        if self.stream is not None:
            self.stream.stop()
            self.stream.close()
            self.stream = None


_WHISPER_MODEL = None
_WHISPER_SIZE = None
_WHISPER_LOCK = threading.Lock()


def get_whisper_model():
    """Charge le modèle de reconnaissance une seule fois, sur le processeur.

    Le processeur est utilisé pour ne pas prendre de place sur la carte graphique,
    qui fait tourner le modèle de langage. Le verrou évite un double chargement
    si le démarrage et la première transcription arrivent en même temps.
    """
    global _WHISPER_MODEL, _WHISPER_SIZE
    size = load_whisper_size()
    with _WHISPER_LOCK:
        if _WHISPER_MODEL is None or _WHISPER_SIZE != size:
            from faster_whisper import WhisperModel
            _WHISPER_MODEL = WhisperModel(size, device="cpu", compute_type="int8")
            _WHISPER_SIZE = size
    return _WHISPER_MODEL


class PreloadWorker(QThread):
    """Charge le modèle de reconnaissance en arrière-plan, au démarrage."""

    def run(self):
        try:
            get_whisper_model()
        except Exception:
            # Une erreur sera affichée dans la conversation lors de la première transcription
            pass


class TranscribeWorker(QThread):
    """Transcrit l'audio enregistré en texte, sans bloquer l'interface."""

    done = pyqtSignal(str)
    failed = pyqtSignal(str)

    def __init__(self, audio, parent=None):
        super().__init__(parent)
        self.audio = audio

    def run(self):
        try:
            model = get_whisper_model()
            segments, _ = model.transcribe(self.audio, language="fr", vad_filter=True)
            text = " ".join(s.text.strip() for s in segments).strip()
            if text:
                self.done.emit(text)
            else:
                self.failed.emit("Je n'ai rien entendu. Réessaie en parlant plus près du micro.")
        except ImportError:
            self.failed.emit("Module manquant. Lance : pip install faster-whisper")
        except Exception as e:
            self.failed.emit(f"Reconnaissance vocale impossible : {e}")


def is_cancel_command(text):
    """Vrai si la phrase dictée demande d'annuler (« annule », « annuler » ou « stop »)."""
    return re.search(r"\b(annule|annuler|stop)\b", text.lower()) is not None


def clean_for_speech(text):
    """Prépare le texte pour Piper : retire la mise en forme, les sources, les symboles et les emojis."""
    import unicodedata

    text = unicodedata.normalize("NFC", text)
    text = re.sub(r"\[\d+\]", "", text)
    text = re.sub(r"https?://\S+", "", text)
    text = text.replace("«", "").replace("»", "").replace("’", "'").replace("…", ".")

    kept = []
    for ch in text:
        if unicodedata.category(ch)[0] in ("L", "N") or ch in " .,;:!?'-\n":
            kept.append(ch)
        else:
            kept.append(" ")
    return re.sub(r"\s+", " ", "".join(kept)).strip()


def scale_wav(path, factor):
    """Multiplie le volume d'un fichier WAV 16 bits par un facteur (1.0 = inchangé)."""
    import wave
    import numpy as np

    with wave.open(path, "rb") as w:
        params = w.getparams()
        frames = w.readframes(params.nframes)
    if params.sampwidth != 2:
        return  # on ne traite que le 16 bits, format produit par Piper

    samples = np.frombuffer(frames, dtype=np.int16).astype(np.float32) * factor
    samples = np.clip(samples, -32768, 32767).astype(np.int16)
    with wave.open(path, "wb") as w:
        w.setparams(params)
        w.writeframes(samples.tobytes())


def wav_duration(path):
    """Durée d'un fichier WAV, en secondes."""
    import wave

    with wave.open(path, "rb") as w:
        return w.getnframes() / float(w.getframerate())


def play_wav(path, duration, should_stop, on_start=None):
    """Lit un WAV sur le haut-parleur choisi dans Audio Devices.

    Périphérique du système : lecture habituelle (play_wav_until). Autre haut-parleur :
    lecture avec sounddevice, coupée dès que should_stop() est vrai.
    """
    device = resolve_audio_device(load_settings_data().get("haut_parleur"), "output")
    if device is None:
        play_wav_until(path, duration, should_stop, on_start=on_start)
        return
    import wave
    import numpy as np
    import sounddevice as sd

    with wave.open(path, "rb") as w:
        rate, channels = w.getframerate(), w.getnchannels()
        samples = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)
    if channels > 1:
        samples = samples.reshape(-1, channels)
    if on_start is not None:
        on_start()
    sd.play(samples, rate, device=device)
    end = time.monotonic() + duration
    while time.monotonic() < end and not should_stop():
        time.sleep(0.05)
    sd.stop()


class SpeakWorker(QThread):
    """Lit un texte à voix haute avec Piper. La lecture peut être coupée à tout moment."""

    failed = pyqtSignal(str)
    playback_started = pyqtSignal()

    def __init__(self, text, volume=DEFAULT_VOICE_VOLUME, parent=None):
        super().__init__(parent)
        self.text = clean_for_speech(text)
        self.volume = volume
        self._stop_requested = False

    def stop(self):
        """Demande l'arrêt immédiat : ni la synthèse ni la lecture ne vont au bout."""
        self._stop_requested = True
        stop_speaking()

    def run(self):
        if not self.text or self._stop_requested:
            return
        if not os.path.exists(PIPER_EXE) or not os.path.exists(PIPER_VOICE):
            self.failed.emit(
                "Piper ou la voix introuvable. Vérifie piper_exe et piper_voice dans settings.json."
            )
            return

        # Force Piper à lire et écrire en UTF-8, pour que les accents passent
        env = os.environ.copy()
        env["PYTHONUTF8"] = "1"
        env["PYTHONIOENCODING"] = "utf-8"

        wav_path = os.path.join(tempfile.gettempdir(), "alia_reponse.wav")
        try:
            subprocess.run(
                [PIPER_EXE, "--model", PIPER_VOICE, "--output_file", wav_path],
                input=self.text.encode("utf-8"),
                capture_output=True,
                timeout=120,
                env=env,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                check=True,
            )
        except subprocess.TimeoutExpired:
            self.failed.emit("Piper a mis trop de temps à générer la voix.")
            return
        except subprocess.CalledProcessError as e:
            detail = (e.stderr or b"").decode("utf-8", errors="replace").strip()[:200]
            self.failed.emit(f"Piper a échoué : {detail or 'erreur inconnue'}")
            return
        except OSError as e:
            self.failed.emit(f"Impossible de lancer Piper : {e}")
            return

        if self._stop_requested:
            return

        # Applique le volume choisi dans les réglages (100 % = niveau d'origine)
        if self.volume != 100:
            try:
                scale_wav(wav_path, self.volume / 100.0)
            except Exception as e:
                self.failed.emit(f"Réglage du volume impossible : {e}")
                return

        if self._stop_requested:
            return

        try:
            duration = wav_duration(wav_path)
            play_wav(wav_path, duration, lambda: self._stop_requested,
                     on_start=self.playback_started.emit)
        except ImportError:
            self.failed.emit("La lecture audio n'est disponible que sous Windows.")
        except RuntimeError as e:
            self.failed.emit(f"Lecture audio impossible : {e}")


# ============================================================================
# RECHERCHE WEB AVEC L'API BRAVE
# ============================================================================

def clean_text(fragment):
    """Retire les balises HTML éventuelles et décode les entités (&amp; etc.)."""
    return html.unescape(re.sub(r"<[^>]+>", "", fragment or "")).strip()


def web_search(query):
    """Interroge l'API Brave Search et renvoie titre, lien et extrait des premiers résultats."""
    api_key = load_brave_key()
    if not api_key:
        raise WebSearchError(
            "Clé Brave manquante. Ajoute-la dans Engine & Providers, puis applique."
        )

    try:
        response = requests.get(
            BRAVE_SEARCH_URL,
            headers={
                "Accept": "application/json",
                "X-Subscription-Token": api_key,
            },
            params={"q": query, "count": WEB_MAX_RESULTS},
            timeout=WEB_TIMEOUT_SECONDS,
        )
    except requests.exceptions.Timeout:
        raise WebSearchError("La recherche Brave a mis trop de temps à répondre.")
    except requests.exceptions.ConnectionError:
        raise WebSearchError("Recherche Brave impossible : vérifie ta connexion Internet.")

    if response.status_code in (401, 403):
        raise WebSearchError("Clé Brave refusée. Vérifie-la dans Engine & Providers.")
    if response.status_code == 429:
        raise WebSearchError("Limite de l'API Brave atteinte. Réessaie plus tard.")
    if response.status_code != 200:
        raise WebSearchError(f"Recherche Brave : erreur {response.status_code}.")

    try:
        raw_results = response.json().get("web", {}).get("results", [])
    except ValueError:
        raise WebSearchError("Réponse Brave illisible.")

    results = []
    for item in raw_results[:WEB_MAX_RESULTS]:
        url = item.get("url") or ""
        if not url:
            continue
        results.append({
            "title": clean_text(item.get("title")) or "Sans titre",
            "url": url,
            "snippet": clean_text(item.get("description"))[:400],
        })
    return results


def build_web_context(results):
    """Message système : le modèle doit répondre uniquement à partir des sources fournies."""
    if not results:
        content = (
            "Une recherche web a été faite mais n'a donné aucune source exploitable. "
            "Ne réponds pas à partir de tes connaissances pour cette question. "
            "Dis clairement : « Je n'ai trouvé aucune source fiable sur ce sujet. »"
        )
    else:
        lines = [
            "Tu dois répondre UNIQUEMENT à partir des sources de recherche ci-dessous.",
            "Cite chaque information avec le numéro de la source entre crochets, par exemple [1].",
            "Si les sources ne contiennent pas la réponse, dis : « Je n'ai pas trouvé cette information dans les sources. »",
            "N'invente jamais de titre, de date, de lien, de vidéo ou de source.",
            "Ne dis pas que tu as fait une recherche si aucune source n'est listée ci-dessous.",
            "",
            "Sources :",
        ]
        for i, r in enumerate(results, 1):
            lines.append(f"[{i}] {r['title']} ({r['url']})\n{r['snippet']}")
        content = "\n".join(lines)
    return {"role": "system", "content": content}


# ============================================================================
# THREAD D'APPEL À OLLAMA
# ============================================================================

# Claude passe par le SDK officiel (pip install anthropic), en streaming : voir
# StreamWorker.run_claude. ChatGPT et Gemini ne sont pas encore implémentés.

def call_claude_api(api_key, model, messages):
    """Claude est appelé en streaming par StreamWorker.run_claude, pas par cette fonction."""
    return "Claude est appelé directement par StreamWorker."


def call_chatgpt_api(api_key, model, messages):
    """Envoie la discussion à ChatGPT (OpenAI). Pas encore implémenté."""
    return "Mode Cloud (ChatGPT) non implémenté pour l'instant. Repasse en mode Local dans les Réglages."


def call_gemini_api(api_key, model, messages):
    """Envoie la discussion à Gemini (Google). Pas encore implémenté."""
    return "Mode Cloud (Gemini) non implémenté pour l'instant. Repasse en mode Local dans les Réglages."


CLOUD_CALLS = {
    "claude": call_claude_api,
    "chatgpt": call_chatgpt_api,
    "gemini": call_gemini_api,
}


def call_cloud_api(provider, api_key, model, messages):
    """Envoie la discussion au fournisseur choisi et renvoie sa réponse."""
    call = CLOUD_CALLS.get(provider)
    if call is None:
        return f"Fournisseur cloud inconnu : {provider}."
    return call(api_key, model, messages)


class StreamWorker(QThread):
    """Appelle Ollama : recherche web, demande d'outils, puis réponse en streaming."""

    chunk_received = pyqtSignal(str)            # un morceau de texte
    sources_ready = pyqtSignal(list)            # résultats de recherche web
    completed = pyqtSignal(str)                 # texte complet, une fois fini
    cancelled = pyqtSignal(str)                 # texte reçu avant l'annulation
    failed = pyqtSignal(str)                    # message d'erreur
    tool_requested = pyqtSignal(object, object, object)  # liste d'appels, messages, message du modèle

    def __init__(self, url, model, messages, web_query=None,
                 use_tools=False, tool_turn=None, parent=None):
        super().__init__(parent)
        self.url = url.rstrip("/")
        self.model = model
        self.messages = messages
        self.web_query = web_query
        self.use_tools = use_tools
        self.tool_turn = tool_turn  # {"assistant": ..., "results": [...]} après des actions
        self.mode, self.cloud_provider, credentials = load_cloud_settings()
        self.cloud_key, self.cloud_model = credentials[self.cloud_provider]
        self._cancelled = False

    def cancel(self):
        """Demande l'arrêt : la génération s'interrompt au prochain morceau reçu."""
        self._cancelled = True

    def run(self):
        pieces = []
        messages = list(self.messages)
        try:
            if self.web_query:
                results = web_search(self.web_query)
                if self._cancelled:
                    self.cancelled.emit("")
                    return
                self.sources_ready.emit(results)
                messages = [build_web_context(results)] + messages

            if self.tool_turn:
                messages = messages + [self.tool_turn["assistant"]] + [
                    {"role": "tool", "content": r} for r in self.tool_turn["results"]
                ]

            # Mode Cloud : Claude en streaming ; les autres fournisseurs ne sont pas implémentés
            if self.mode == "cloud":
                if self.cloud_provider == "claude":
                    self.run_claude(messages)
                else:
                    self.failed.emit(call_cloud_api(self.cloud_provider, self.cloud_key,
                                                    self.cloud_model, messages))
                return

            # Étape 1 : le modèle peut demander des outils (réponse complète, sans streaming)
            if self.use_tools and not self.tool_turn:
                payload = {
                    "model": self.model,
                    "messages": messages,
                    "stream": False,
                    "tools": TOOLS,
                }
                response = requests.post(f"{self.url}/api/chat", json=payload, timeout=120)
                if response.status_code != 200:
                    self.failed.emit(f"Erreur serveur : status {response.status_code}")
                    return

                msg = response.json().get("message", {})
                calls = msg.get("tool_calls") or []
                if calls:
                    functions = [c.get("function", {}) for c in calls]
                    assistant = {
                        "role": "assistant",
                        "content": msg.get("content", ""),
                        "tool_calls": msg["tool_calls"],
                    }
                    self.tool_requested.emit(functions, messages, assistant)
                    return

                content = msg.get("content", "")
                if content:
                    self.chunk_received.emit(content)
                self.completed.emit(content)
                return

            # Étape 2 : réponse en streaming, mot par mot
            payload = {
                "model": self.model,
                "messages": messages,
                "stream": True,
            }
            with requests.post(
                f"{self.url}/api/chat", json=payload, stream=True, timeout=120
            ) as response:
                if response.status_code != 200:
                    self.failed.emit(f"Erreur serveur : status {response.status_code}")
                    return

                for line in response.iter_lines():
                    if self._cancelled:
                        break  # fermer la connexion arrête la génération côté Ollama
                    if not line:
                        continue
                    data = json.loads(line.decode("utf-8"))
                    piece = data.get("message", {}).get("content", "")
                    if piece:
                        pieces.append(piece)
                        self.chunk_received.emit(piece)
                    if data.get("done"):
                        break

            if self._cancelled:
                self.cancelled.emit("".join(pieces))
                return
            self.completed.emit("".join(pieces))
        except WebSearchError as e:
            self.failed.emit(str(e))
        except requests.exceptions.ConnectionError:
            self.failed.emit(
                "Connexion impossible. Vérifie qu'Ollama tourne et que l'adresse est correcte."
            )
        except Exception as e:
            self.failed.emit(f"Erreur technique : {e}")

    def run_claude(self, messages):
        """Envoie la discussion à Claude avec la clé d'Engine & Providers, réponse en streaming."""
        try:
            import anthropic
        except ImportError:
            self.failed.emit("Module manquant. Lance : pip install anthropic")
            return
        if not self.cloud_key:
            self.failed.emit("Clé API Claude manquante : ajoute-la dans Engine & Providers.")
            return
        # Les consignes (rôle system) vont dans le champ system ; la discussion commence par l'utilisateur
        system = "\n\n".join(m["content"] for m in messages if m["role"] == "system" and m["content"])
        convo = [{"role": m["role"], "content": m["content"]} for m in messages
                 if m["role"] in ("user", "assistant") and m["content"]]
        while convo and convo[0]["role"] != "user":
            convo.pop(0)
        if not convo:
            self.failed.emit("Aucun message à envoyer à Claude.")
            return
        request = {"model": self.cloud_model, "max_tokens": 16000, "messages": convo}
        if system:
            request["system"] = system
        pieces = []
        try:
            client = anthropic.Anthropic(api_key=self.cloud_key)
            with client.messages.stream(**request) as stream:
                for text in stream.text_stream:
                    if self._cancelled:
                        break
                    pieces.append(text)
                    self.chunk_received.emit(text)
                final = None if self._cancelled else stream.get_final_message()
        except anthropic.AuthenticationError:
            self.failed.emit("Clé API Claude refusée. Vérifie-la dans Engine & Providers.")
            return
        except anthropic.NotFoundError:
            self.failed.emit(f"Modèle Claude inconnu : {self.cloud_model}.")
            return
        except anthropic.RateLimitError:
            self.failed.emit("Limite de l'API Claude atteinte. Réessaie plus tard.")
            return
        except anthropic.APIStatusError as e:
            self.failed.emit(f"Erreur Claude ({e.status_code}) : {e.message}")
            return
        except anthropic.APIConnectionError:
            self.failed.emit("Claude injoignable : vérifie ta connexion Internet.")
            return
        if self._cancelled:
            self.cancelled.emit("".join(pieces))
            return
        if final is not None and final.stop_reason == "refusal" and not pieces:
            self.failed.emit("Claude a refusé de répondre à cette demande.")
            return
        self.completed.emit("".join(pieces))


# ============================================================================
# INTERFACE
# ============================================================================

class Bubble(QFrame):
    """Une bulle de message : cadre arrondi, en-tête (nom + heure), texte, sources éventuelles."""

    def __init__(self, who, stamp, kind, text=""):
        super().__init__()
        styles = {
            "user": (THEME["user"], THEME["user_bg"]),
            "alia": (THEME["alia"], THEME["alia_bg"]),
            "error": (THEME["error"], THEME["error_bg"]),
            # Sortie de Claude Code : couleurs du thème, sinon celles d'Alia
            "claude": (THEME.get("claude", THEME["alia"]),
                       THEME.get("claude_bg", THEME["alia_bg"])),
        }
        color, bg = styles[kind]

        self.setObjectName("bubble")
        self.setStyleSheet(
            f"QFrame#bubble {{ background-color: {bg}; "
            f"border: 1px solid {color}; border-radius: 12px; }}"
        )

        header = QLabel(
            f'<span style="color:{color}; font-weight:bold;">{who}</span> '
            f'<span style="color:{MUTED};">{stamp}</span>'
        )
        header.setTextFormat(Qt.TextFormat.RichText)
        header.setStyleSheet(
            f"background: transparent; border: none; font-size: {FONT_SIZE - 1}px;"
        )

        self.body = QLabel(text)
        self.body.setWordWrap(True)
        self.body.setTextFormat(
            Qt.TextFormat.MarkdownText if kind in ("alia", "claude") else Qt.TextFormat.PlainText
        )
        self.body.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.body.setStyleSheet(
            f"background: transparent; border: none; color: {THEME['text']}; "
            f"font-size: {FONT_SIZE}px;"
        )

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 8, 12, 10)
        layout.setSpacing(4)
        layout.addWidget(header)
        layout.addWidget(self.body)

    def set_text(self, text):
        self.body.setText(text)

    def add_sources(self, sources):
        """Ajoute la liste des sources cliquables sous le texte."""
        if not sources:
            return
        items = []
        for i, s in enumerate(sources, 1):
            title = html.escape(s["title"])
            url = html.escape(s["url"], quote=True)
            items.append(f'<a href="{url}" style="color:{THEME["user"]};">[{i}] {title}</a>')
        label = QLabel("<br>".join(items))
        label.setTextFormat(Qt.TextFormat.RichText)
        label.setOpenExternalLinks(True)
        label.setWordWrap(True)
        label.setStyleSheet(
            f"background: transparent; border: none; color: {MUTED}; font-size: {FONT_SIZE - 2}px;"
        )
        self.layout().addWidget(label)


class ChatTab(QWidget):
    """Onglet de discussion : projets, titres, bulles, sauvegarde, recherche web, outils, mémoire, voix."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.conversations = load_conversations()
        self.projects = load_projects()
        if not self.conversations:
            self.conversations.append(new_conversation())
        # None = toutes les discussions, "" = sans projet, sinon le nom du projet
        self.project_filter = None
        self.current = self.conversations[0]
        self.worker = None
        self.partial = ""
        self.current_bubble = None
        self.pending_sources = []
        self.pending_request = (None, False)   # (requête web, outils activés) pour la demande en cours
        self.extracting = False                # vrai pendant l'extraction des informations
        self.extractor = None
        self.abort_pending = False
        self.timers = []                       # minuteurs en cours
        self.tool_handoff = False              # vrai pendant le passage à l'outil
        self.pending_project = None            # (dossier, consigne) en attente de ton « oui »
        self.project_announced = False         # la demande de confirmation a été lue
        self.claude_worker = None              # Claude Code en cours d'exécution
        self.claude_done = None                # à appeler quand Claude Code a fini (file de tâches)
        self.tasks = TaskQueue(self)           # tâches lourdes, une à la fois, en mémoire seulement

        # État du mode conversation vocale
        self.conversation_active = False
        self.listener = None
        self.transcriber = None
        self.speaker = None
        self.speaking = False
        self.listen_timer = QTimer(self)
        self.listen_timer.timeout.connect(self.on_listen_tick)

        # Interruption vocale : surveillance du micro pendant la lecture
        self.barge_in = None
        self.barge_timer = QTimer(self)
        self.barge_timer.timeout.connect(self.on_barge_in_tick)

        # Ligne des projets
        self.project_combo = QComboBox()
        self.project_combo.currentIndexChanged.connect(self.on_project_changed)

        self.new_project_btn = QPushButton("Nouveau projet")
        self.new_project_btn.clicked.connect(self.new_project)

        self.del_project_btn = QPushButton("Supprimer projet")
        self.del_project_btn.clicked.connect(self.delete_project)

        # Ligne des discussions
        self.selector = QComboBox()
        self.selector.currentIndexChanged.connect(self.on_conv_changed)

        # Menu ⚙ : renommer, déplacer, supprimer la discussion affichée
        self.gear_menu = QMenu(self)
        self.gear_menu.addAction("Renommer", self.rename_chat)
        self.gear_menu.addAction("Déplacer", self.move_chat)
        self.gear_menu.addAction("Supprimer", self.delete_chat)

        self.gear_btn = QPushButton("⚙")
        self.gear_btn.setFixedWidth(44)
        self.gear_btn.setToolTip("Options de la discussion")
        self.gear_btn.setMenu(self.gear_menu)

        self.new_btn = QPushButton("Nouvelle")
        self.new_btn.clicked.connect(self.new_chat)

        # Zone des bulles
        self.container = QWidget()
        self.msg_layout = QVBoxLayout(self.container)
        self.msg_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.msg_layout.setSpacing(8)
        self.msg_layout.setContentsMargins(8, 8, 8, 8)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setWidget(self.container)

        # Ligne de saisie
        self.input = QLineEdit()
        self.input.setPlaceholderText(DEFAULT_PLACEHOLDER)
        self.input.returnPressed.connect(self.send_message)

        self.conv_btn = QPushButton("🎙 Converser")
        self.conv_btn.setToolTip("Lance une conversation vocale avec Alia")
        self.conv_btn.clicked.connect(self.toggle_conversation)

        self.cancel_btn = QPushButton("⏹ Annuler")
        self.cancel_btn.setToolTip("Interrompt la réponse ou la lecture en cours")
        self.cancel_btn.clicked.connect(self.cancel_all)
        self.cancel_btn.setVisible(False)

        self.send_btn = QPushButton("Envoyer")
        self.send_btn.clicked.connect(self.send_message)

        # Options à cocher
        self.web_check = QCheckBox("Recherche web")
        self.tools_check = QCheckBox("Outils")
        self.tools_check.setToolTip(
            "Alia peut ouvrir une application ou un site (après ta confirmation), "
            "régler le volume et programmer des minuteurs. "
            "Avec cette option, la réponse apparaît d'un bloc, sans effet de frappe."
        )

        project_row = QHBoxLayout()
        project_row.addWidget(self.project_combo, 1)
        project_row.addWidget(self.new_project_btn)
        project_row.addWidget(self.del_project_btn)

        conv_row = QHBoxLayout()
        conv_row.addWidget(self.selector, 1)
        conv_row.addWidget(self.gear_btn)
        conv_row.addWidget(self.new_btn)

        options_row = QHBoxLayout()
        options_row.addWidget(self.web_check)
        options_row.addWidget(self.tools_check)
        options_row.addStretch(1)

        input_row = QHBoxLayout()
        input_row.addWidget(self.input)
        input_row.addWidget(self.conv_btn)
        input_row.addWidget(self.cancel_btn)
        input_row.addWidget(self.send_btn)

        # Projets et discussions : regroupés dans un panneau à part, que la fenêtre
        # place dans le cadre de droite
        self.discussion_panel = QWidget()
        panel_layout = QVBoxLayout(self.discussion_panel)
        panel_layout.addWidget(QLabel("Projets"))
        panel_layout.addLayout(project_row)
        panel_layout.addWidget(QLabel("Discussions"))
        panel_layout.addLayout(conv_row)

        layout = QVBoxLayout(self)
        layout.addWidget(self.scroll, 1)
        layout.addLayout(options_row)
        layout.addLayout(input_row)

        self.refresh_project_selector()
        self.refresh_conv_selector()
        self.render()

    # ----- Projets et filtrage -----

    def visible_conversations(self):
        """Discussions affichées selon le projet choisi dans la liste."""
        if self.project_filter is None:
            return list(self.conversations)
        return [c for c in self.conversations if c.get("project", "") == self.project_filter]

    def ensure_current_visible(self):
        """S'assure que la discussion affichée fait partie du projet choisi."""
        visible = self.visible_conversations()
        if index_of(self.current, visible) >= 0:
            return
        if visible:
            self.current = visible[0]
        else:
            conv = new_conversation(self.project_filter or "")
            self.conversations.insert(0, conv)
            save_conversations(self.conversations)
            self.current = conv

    def refresh_project_selector(self):
        """Remplit la liste des projets sans déclencher de changement."""
        self.project_combo.blockSignals(True)
        self.project_combo.clear()
        self.project_combo.addItem(ALL_LABEL)
        self.project_combo.addItem(NO_PROJECT_LABEL)
        for p in self.projects:
            self.project_combo.addItem(p)

        if self.project_filter is None:
            index = 0
        elif self.project_filter == "":
            index = 1
        elif self.project_filter in self.projects:
            index = 2 + self.projects.index(self.project_filter)
        else:
            self.project_filter = None
            index = 0
        self.project_combo.setCurrentIndex(index)
        self.project_combo.blockSignals(False)
        self.del_project_btn.setEnabled(
            self.worker is None and bool(self.project_filter)
        )

    def refresh_conv_selector(self):
        """Remplit la liste des discussions du projet choisi, sans déclencher de changement."""
        self.ensure_current_visible()
        visible = self.visible_conversations()
        self.selector.blockSignals(True)
        self.selector.clear()
        for conv in visible:
            self.selector.addItem(conv["title"])
        self.selector.setCurrentIndex(index_of(self.current, visible))
        self.selector.blockSignals(False)

    def on_project_changed(self, index):
        if self.worker is not None:
            self.refresh_project_selector()
            return
        if index == 0:
            self.project_filter = None
        elif index == 1:
            self.project_filter = ""
        elif 2 <= index < 2 + len(self.projects):
            self.project_filter = self.projects[index - 2]
        else:
            return
        self.refresh_project_selector()
        self.refresh_conv_selector()
        self.render()

    def new_project(self):
        if self.worker is not None:
            self.warn_busy()
            return
        name, ok = QInputDialog.getText(self, "Nouveau projet", "Nom du projet :")
        name = name.strip()[:40]
        if not ok or not name:
            return
        if name == NO_PROJECT_LABEL or name in self.projects:
            QMessageBox.warning(self, "Projet existant",
                                "Ce nom de projet existe déjà ou est réservé.")
            return
        self.projects.append(name)
        save_projects(self.projects)
        self.project_filter = name
        self.refresh_project_selector()
        self.refresh_conv_selector()
        self.render()

    def delete_project(self):
        if self.worker is not None:
            self.warn_busy()
            return
        if not self.project_filter:
            return
        name = self.project_filter
        answer = QMessageBox.question(
            self, "Supprimer le projet",
            f"Supprimer le projet « {name} » ?\n"
            f"Ses discussions seront gardées dans « {NO_PROJECT_LABEL} ».",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return

        for conv in self.conversations:
            if conv.get("project", "") == name:
                conv["project"] = ""
        self.projects.remove(name)
        save_projects(self.projects)
        save_conversations(self.conversations)
        self.project_filter = None
        self.refresh_project_selector()
        self.refresh_conv_selector()
        self.render()

    def move_chat(self):
        if self.worker is not None:
            self.warn_busy()
            return
        if not self.projects:
            QMessageBox.information(self, "Déplacer",
                                    "Crée d'abord un projet avec « Nouveau projet ».")
            return
        options = [NO_PROJECT_LABEL] + self.projects
        current_project = self.current.get("project", "")
        current_pos = self.projects.index(current_project) + 1 if current_project in self.projects else 0
        choice, ok = QInputDialog.getItem(
            self, "Déplacer la discussion", "Projet :", options, current_pos, False
        )
        if not ok:
            return
        new_project = "" if choice == NO_PROJECT_LABEL else choice
        self.current["project"] = new_project
        save_conversations(self.conversations)
        # On affiche le projet d'arrivée pour voir la discussion déplacée
        self.project_filter = new_project
        self.refresh_project_selector()
        self.refresh_conv_selector()
        self.render()

    # ----- Affichage des bulles -----

    def add_message(self, who, text, kind, stamp=None, align="left", sources=None):
        """Ajoute une bulle alignée à gauche (Alia) ou à droite (toi)."""
        stamp = stamp or datetime.now().strftime("%H:%M")

        row = QWidget()
        row_layout = QHBoxLayout(row)
        row_layout.setContentsMargins(0, 0, 0, 0)

        bubble = Bubble(who, stamp, kind, text)
        bubble.add_sources(sources)
        if align == "right":
            row_layout.addStretch(1)
            row_layout.addWidget(bubble, 3)
        else:
            row_layout.addWidget(bubble, 3)
            row_layout.addStretch(1)

        self.msg_layout.addWidget(row)
        self.scroll_to_bottom()
        return bubble

    def scroll_to_bottom(self):
        bar = self.scroll.verticalScrollBar()
        QTimer.singleShot(30, lambda: bar.setValue(bar.maximum()))

    def clear_messages(self):
        while self.msg_layout.count():
            item = self.msg_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()

    def render(self):
        """Réaffiche la conversation courante à partir de ses messages sauvegardés."""
        self.clear_messages()
        messages = self.current["messages"]
        if not messages:
            self.add_message("Alia", "Salut ! Je suis prête. Dis-moi ce que tu veux.", "alia")
            return
        for m in messages:
            if m["role"] == "user":
                self.add_message("Vous", m["content"], "user", m.get("time"), "right")
            else:
                self.add_message("Alia", m["content"], "alia", m.get("time"), "left",
                                 m.get("sources"))

    def set_busy(self, busy):
        self.send_btn.setEnabled(not busy)
        self.input.setEnabled(not busy)
        self.web_check.setEnabled(not busy)
        self.tools_check.setEnabled(not busy)
        for widget in (self.gear_btn, self.new_btn, self.new_project_btn,
                       self.selector, self.project_combo):
            widget.setEnabled(not busy)
        self.del_project_btn.setEnabled(not busy and bool(self.project_filter))
        self.update_cancel_visibility()
        if not busy:
            self.input.setFocus()

    def warn_busy(self):
        QMessageBox.warning(self, "En attente",
                            "Une réponse est en cours. Attends qu'elle se termine.")

    # ----- Annulation -----

    def update_cancel_visibility(self):
        """Le bouton Annuler n'apparaît que quand Alia réfléchit, répond ou parle."""
        self.cancel_btn.setVisible(self.worker is not None or self.speaking or self.extracting)

    def cancel_all(self):
        """Annule la demande en cours et coupe la lecture vocale."""
        if self.extracting:
            self.abort_pending = True
        if self.worker is not None:
            self.worker.cancel()
        self.stop_barge_in()
        if self.speaker is not None:
            self.speaker.stop()
        else:
            stop_speaking()
        self.update_cancel_visibility()

    def on_cancelled(self, partial):
        """La réponse a été interrompue : on garde ce qui a été écrit."""
        text = partial.strip()
        if text:
            self.current["messages"].append({
                "role": "assistant",
                "content": text + " (interrompu)",
                "time": datetime.now().strftime("%H:%M"),
            })
            save_conversations(self.conversations)
        elif self.current_bubble is not None:
            self.current_bubble.set_text("(réponse annulée)")

    # ----- Minuteurs -----

    def start_timer(self, minutes, message):
        """Programme un rappel. Renvoie un message pour le modèle."""
        try:
            minutes = int(float(minutes))
        except (TypeError, ValueError):
            return "Durée invalide, aucun minuteur lancé."
        if not 1 <= minutes <= MINUTEUR_MAX_MINUTES:
            return f"Durée hors limites (1 à {MINUTEUR_MAX_MINUTES} minutes), aucun minuteur lancé."

        message = (message or "").strip() or "ton minuteur est terminé"
        timer = QTimer(self)
        timer.setSingleShot(True)
        timer.timeout.connect(lambda t=timer, m=message: self.timer_fired(t, m))
        timer.start(minutes * 60 * 1000)
        self.timers.append(timer)
        return f"Minuteur lancé pour {minutes} minute(s)."

    def timer_fired(self, timer, message):
        """Le minuteur est arrivé à terme : on affiche le rappel et on le lit si possible."""
        if timer in self.timers:
            self.timers.remove(timer)
        text = f"Rappel : {message}"
        self.add_message("Alia", text, "alia")

        if (self.conversation_active and self.worker is None
                and self.transcriber is None and not self.speaking and not self.extracting):
            self.release_listener()
            self.speak(text)

    # ----- Mode conversation vocale -----

    def set_status(self, text):
        self.input.setPlaceholderText(text)

    def update_conv_button(self):
        if self.conversation_active:
            self.conv_btn.setText("⏹ Arrêter")
            self.conv_btn.setToolTip("Arrête la conversation vocale")
        else:
            self.conv_btn.setText("🎙 Converser")
            self.conv_btn.setToolTip("Lance une conversation vocale avec Alia")

    def toggle_conversation(self):
        """Un clic lance la conversation, un second clic l'arrête."""
        if self.conversation_active:
            self.conversation_active = False
            self.cancel_pending_project()
            self.release_listener()
            self.stop_barge_in()
            self.update_conv_button()
            self.set_status(DEFAULT_PLACEHOLDER)
            return

        if self.worker is not None or self.transcriber is not None or self.extracting:
            self.warn_busy()
            return
        self.conversation_active = True
        self.update_conv_button()
        self.resume_listening()

    def start_listening(self):
        """Ouvre le micro et attend que tu parles."""
        self.set_status("Je t'écoute...")
        self.listener = VoiceListener()
        try:
            self.listener.start()
        except ImportError:
            self.stop_conversation_with_error("Module manquant : pip install sounddevice numpy")
            return
        except Exception as e:
            self.stop_conversation_with_error(f"Micro indisponible : {e}")
            return
        self.listen_timer.start(LISTEN_TICK_MS)

    def release_listener(self):
        """Arrête l'écoute et renvoie l'audio enregistré, s'il y en a."""
        self.listen_timer.stop()
        if self.listener is None:
            return None
        audio = self.listener.stop()
        self.listener = None
        return audio

    def stop_conversation_with_error(self, message):
        self.conversation_active = False
        self.cancel_pending_project()
        self.release_listener()
        self.stop_barge_in()
        self.update_conv_button()
        self.set_status(DEFAULT_PLACEHOLDER)
        self.add_message("Erreur", message, "error", None, "left")

    def on_listen_tick(self):
        """Vérifie régulièrement si la phrase est finie."""
        if self.listener is None:
            return
        state = self.listener.should_end()
        if state is None:
            return
        if state == "timeout":
            # Personne n'a parlé : on réécoute sans rien envoyer
            self.release_listener()
            self.resume_listening()
            return
        audio = self.release_listener()
        self.start_transcription(audio)

    def start_transcription(self, audio):
        if audio is None or audio.size < SAMPLE_RATE * MIN_RECORDING_SECONDS:
            self.resume_listening()
            return
        self.set_status("Je réfléchis...")
        self.transcriber = TranscribeWorker(audio)
        self.transcriber.done.connect(self.on_transcribed)
        self.transcriber.failed.connect(self.on_transcribe_failed)
        self.transcriber.finished.connect(self.on_transcribe_finished)
        self.transcriber.start()

    def on_transcribed(self, text):
        if not self.conversation_active:
            return
        # Une création de projet attend ta confirmation : la phrase est ta réponse
        if self.pending_project is not None:
            self.handle_project_answer(text)
            return
        # « annule » pendant qu'Alia répond ou parle : on arrête, on ne l'envoie pas
        if is_cancel_command(text) and (self.worker is not None or self.speaking):
            self.cancel_all()
            return
        self.input.setText(text)
        self.send_message()

    def on_transcribe_failed(self, message):
        self.add_message("Erreur", message, "error", None, "left")

    def on_transcribe_finished(self):
        self.transcriber = None
        self.resume_listening()

    def speak(self, text):
        """Lit la réponse à voix haute. En mode conversation, tu peux l'interrompre en parlant."""
        self.speaking = True
        self.set_status("Je parle...")
        self.update_cancel_visibility()
        self.speaker = SpeakWorker(text, load_voice_volume())
        self.speaker.failed.connect(lambda msg: self.add_message("Erreur", msg, "error", None, "left"))
        self.speaker.playback_started.connect(self.start_barge_in)
        self.speaker.finished.connect(self.on_speak_finished)
        self.speaker.start()

    def on_speak_finished(self):
        self.stop_barge_in()
        self.speaking = False
        self.speaker = None
        self.update_cancel_visibility()
        self.resume_listening()

    def start_barge_in(self):
        """La lecture commence : le micro surveille si tu veux interrompre Alia."""
        if not self.conversation_active or self.barge_in is not None:
            return
        listener = BargeInListener()
        try:
            listener.start()
        except Exception as e:
            self.add_message("Erreur", f"Interruption vocale indisponible : {e}", "error", None, "left")
            return
        self.barge_in = listener
        self.barge_timer.start(BARGE_IN_TICK_MS)

    def stop_barge_in(self):
        self.barge_timer.stop()
        if self.barge_in is not None:
            self.barge_in.stop()
            self.barge_in = None

    def on_barge_in_tick(self):
        if self.barge_in is None or not self.barge_in.is_triggered():
            return
        self.stop_barge_in()
        # Tu parles : on coupe la voix d'Alia, puis elle écoute ta phrase
        if self.speaker is not None:
            self.speaker.stop()
        self.set_status("Je t'écoute...")

    def resume_listening(self):
        """Reprend l'écoute seulement si la conversation est active et qu'aucune tâche n'est en cours."""
        if not self.conversation_active:
            self.set_status(DEFAULT_PLACEHOLDER)
            return
        if self.worker or self.transcriber or self.speaking or self.listener or self.extracting:
            return
        if self.pending_project is not None and not self.project_announced:
            self.announce_project()
            return
        self.start_listening()

    # ----- Discussions -----

    def on_conv_changed(self, index):
        if self.worker is not None:
            self.refresh_conv_selector()
            return
        visible = self.visible_conversations()
        if 0 <= index < len(visible):
            self.current = visible[index]
            self.render()

    def new_chat(self):
        if self.worker is not None:
            self.warn_busy()
            return
        conv = new_conversation(self.project_filter or "")
        self.conversations.insert(0, conv)
        self.current = conv
        save_conversations(self.conversations)
        self.refresh_conv_selector()
        self.render()

    def rename_chat(self):
        if self.worker is not None:
            self.warn_busy()
            return
        title, ok = QInputDialog.getText(
            self, "Renommer la discussion", "Nouveau titre :", text=self.current["title"]
        )
        title = title.strip()[:60]
        if not ok or not title:
            return
        self.current["title"] = title
        save_conversations(self.conversations)
        self.refresh_conv_selector()

    def delete_chat(self):
        if self.worker is not None:
            self.warn_busy()
            return
        answer = QMessageBox.question(
            self, "Supprimer la discussion",
            f"Supprimer définitivement « {self.current['title']} » ?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return

        self.conversations = [c for c in self.conversations if c is not self.current]
        self.current = None
        save_conversations(self.conversations)
        self.refresh_conv_selector()   # crée une nouvelle discussion si le projet est vide
        self.render()

    # ----- Envoi et réception -----

    def send_message(self):
        text = self.input.text().strip()
        if not text or self.worker is not None or self.extracting:
            return

        # Un message écrit (ou dicté) interrompt l'écoute en cours
        self.release_listener()

        self.input.clear()
        now = datetime.now().strftime("%H:%M")
        self.current["messages"].append({"role": "user", "content": text, "time": now})

        if self.current["title"] == DEFAULT_TITLE:
            self.current["title"] = text[:40]
            self.refresh_conv_selector()

        save_conversations(self.conversations)
        self.add_message("Vous", text, "user", now, "right")

        self.partial = ""
        self.pending_sources = []
        self.current_bubble = None
        self.abort_pending = False

        web_query = text if self.web_check.isChecked() else None
        self.pending_request = (web_query, self.tools_check.isChecked())

        # Étape 1 : extraire les informations personnelles du message.
        # La réponse part ensuite, une fois ces informations enregistrées.
        self.extracting = True
        self.set_busy(True)
        url, model = load_settings_file()
        self.extractor = FactExtractWorker(url, model, text)
        self.extractor.facts_ready.connect(self.on_facts_ready)
        self.extractor.start()

    def on_facts_ready(self, facts):
        """Les informations ont été extraites : on les enregistre, puis Alia répond."""
        self.extracting = False
        self.extractor = None

        saved = []
        for key, value in (facts or {}).items():
            save_fact(key, value)
            saved.append(f"{key} : {value}")
        if saved:
            self.add_message("Mémoire", "Retenu · " + " · ".join(saved), "alia", None, "left")

        if self.abort_pending:
            self.abort_pending = False
            self.discard_last_user_message()
            self.set_busy(False)
            self.resume_listening()
            return

        self.current_bubble = self.add_message("Alia", "", "alia", None, "left")
        web_query, use_tools = self.pending_request
        url, model = load_settings_file()
        worker = StreamWorker(url, model, self.build_history(), web_query,
                              use_tools=use_tools)
        self.start_worker(worker)

    def build_history(self):
        """Messages envoyés au modèle : les informations retenues, puis la discussion."""
        history = [{"role": m["role"], "content": m["content"]}
                   for m in self.current["messages"]]
        facts = format_facts()
        system_parts = [BASE_STYLE_RULE]
        if user_name_rule():
            system_parts.append(user_name_rule())
        if facts:
            system_parts.append(facts + "\n\n" + MEMORY_RULE)
        if self.conversation_active:
            system_parts.append(VOICE_REPLY_RULE)
        history = [{"role": "system", "content": "\n\n".join(system_parts)}] + history
        return history

    def discard_last_user_message(self):
        """Annulation pendant l'extraction : on retire la question non traitée."""
        messages = self.current["messages"]
        if messages and messages[-1]["role"] == "user":
            messages.pop()
            save_conversations(self.conversations)
        self.render()

    def start_worker(self, worker):
        """Branche les signaux d'un worker et le lance. Le worker courant remplace l'ancien."""
        self.worker = worker
        worker.sources_ready.connect(self.on_sources)
        worker.chunk_received.connect(self.on_chunk)
        worker.completed.connect(self.on_completed)
        worker.cancelled.connect(self.on_cancelled)
        worker.failed.connect(self.on_failed)
        worker.tool_requested.connect(self.on_tool_requested)
        worker.finished.connect(lambda w=worker: self.on_worker_finished(w))
        self.update_cancel_visibility()
        worker.start()

    def run_tool(self, name, args):
        """Exécute un outil demandé par le modèle. Renvoie le résultat sous forme de texte."""
        # Niveau de permission : un outil sans niveau n'est jamais exécuté
        level = NIVEAUX_OUTILS.get(name)
        if level is None:
            return "Outil inconnu ou sans niveau de permission, aucune action effectuée."
        if level == "N2":
            refusal = self.confirm_n2(name, args)
            if refusal:
                return refusal
        # N3 : l'outil demande lui-même ta confirmation à chaque fois (voix ou boîte de dialogue)

        if name == "ouvrir_application":
            return self.confirm_and_open_app(str(args.get("application", "")))
        if name == "ouvrir_site":
            return self.confirm_and_open_site(str(args.get("site", "")))
        if name == "regler_volume":
            return change_volume(str(args.get("action", "")))
        if name == "minuteur":
            return self.start_timer(args.get("minutes"), str(args.get("message", "")))
        if name == "retenir_info":
            return save_fact(str(args.get("cle", "")), str(args.get("valeur", "")))
        if name == "oublier_info":
            return forget_fact(str(args.get("cle", "")))
        if name == "creer_projet_claude":
            return self.request_claude_project(args.get("nom"), args.get("consigne"),
                                               args.get("dossier"))
        if name == "meteo":
            return weather_report()
        return "Outil inconnu, aucune action effectuée."

    def on_tool_requested(self, calls, messages, assistant):
        """Le modèle veut utiliser des outils : on les exécute tous, puis on continue la réponse."""
        # Le premier appel se termine ici : son signal de fin ne doit pas réinitialiser l'interface
        self.tool_handoff = True

        results = []
        for fn in calls:
            name = fn.get("name", "")
            args = fn.get("arguments") or {}
            results.append(self.run_tool(name, args))

        url, model = load_settings_file()
        follow_up = StreamWorker(url, model, messages, None, use_tools=False,
                                 tool_turn={"assistant": assistant, "results": results})
        self.start_worker(follow_up)

    def ask_permission(self, label, action_text, remember=None):
        """Demande ta confirmation avant une action.

        Avec remember (nom d'un outil N2), la boîte propose « Toujours autoriser » :
        si tu acceptes en cochant la case, l'outil est enregistré dans autorisations_toujours.
        """
        box = QMessageBox(
            QMessageBox.Icon.Question, "Autoriser Alia",
            f"Alia veut {action_text} « {label} ». Autoriser ?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, self,
        )
        box.setDefaultButton(QMessageBox.StandardButton.No)
        always = None
        if remember and NIVEAUX_OUTILS.get(remember) == "N2":
            always = QCheckBox(f"Toujours autoriser cet outil ({remember})")
            box.setCheckBox(always)
        box.exec()
        if box.standardButton(box.clickedButton()) != QMessageBox.StandardButton.Yes:
            return False
        if always is not None and always.isChecked():
            try:
                save_always_allowed(load_always_allowed() + [remember])
            except (OSError, SettingsUnreadableError) as e:
                # L'action reste autorisée cette fois-ci, mais elle n'est pas mémorisée
                QMessageBox.warning(self, "Autorisation non mémorisée", str(e))
        return True

    def describe_n2_action(self, name, args):
        """(libellé, action) affichés dans la confirmation N2, ou None si les arguments sont invalides."""
        if name == "ouvrir_application":
            app = TOOL_APPS.get(str(args.get("application", "")))
            return (app[0], "ouvrir") if app else None
        if name == "ouvrir_site":
            site = TOOL_SITES.get(str(args.get("site", "")))
            return (site[0], "ouvrir le site") if site else None
        return (name, "utiliser l'outil")

    def confirm_n2(self, name, args):
        """N2 : confirmation, sauf si l'outil est toujours autorisé. Renvoie un refus, ou None."""
        if name in load_always_allowed():
            return None
        described = self.describe_n2_action(name, args)
        if described is None:
            return None   # arguments invalides : l'outil refusera lui-même, sans rien demander
        label, action_text = described
        if self.ask_permission(label, action_text, remember=name):
            return None
        return f"L'utilisateur a refusé : {action_text} « {label} »."

    def confirm_and_open_app(self, key):
        if key not in TOOL_APPS:
            return "Application non autorisée, aucune action effectuée."
        return open_allowed_application(key)

    def confirm_and_open_site(self, key):
        if key not in TOOL_SITES:
            return "Site non autorisé, aucune action effectuée."
        return open_allowed_site(key)

    # ----- Projet Claude Code -----

    def request_claude_project(self, nom, consigne, dossier=None):
        """Prépare un projet Claude Code : rien n'est lancé sans ta confirmation."""
        name = safe_project_name(nom)
        if name is None:
            return "Nom de dossier refusé : il faut un nom simple, sans chemin ni « .. »."
        consigne = str(consigne or "").strip()
        if not consigne or consigne.startswith("-"):
            return "Consigne vide ou invalide, aucune action effectuée."
        # Un projet déjà lancé n'empêche plus d'en demander un autre : il attendra son tour
        if self.pending_project is not None:
            return "Un projet Claude Code attend déjà ta confirmation, aucune action effectuée."

        # Seul un nom court de la liste est accepté : un chemin saisi n'y figure jamais
        allowed = load_allowed_dirs()
        dir_name = str(dossier or "projets").strip().lower()
        if not allowed:
            refusal = ("Aucun dossier autorisé : la clé dossiers_autorises est absente de "
                       "settings.json, ou ce fichier est illisible (JSON invalide). "
                       "Rien n'a été créé.")
            self.add_message("Alia", refusal, "alia")
            return refusal + " Dis-le à l'utilisateur."
        if dir_name not in allowed:
            refusal = (f"Le dossier « {dir_name} » n'est pas autorisé, rien n'a été créé. "
                       f"Dossiers autorisés : {', '.join(allowed)}.")
            self.add_message("Alia", refusal, "alia")
            return refusal + " Dis-le à l'utilisateur."
        folder = os.path.join(allowed[dir_name], name)

        if self.conversation_active:
            # La confirmation vocale sera demandée dès que la réponse aura été lue
            self.pending_project = (folder, consigne, dir_name)
            self.project_announced = False
            return ("Rien n'est encore lancé : Alia va demander une confirmation vocale. "
                    "Dis seulement que tu attends sa confirmation.")

        if not self.ask_permission(
                folder, f"lancer Claude Code avec la consigne « {consigne} » "
                        f"dans le dossier {dir_name} :"):
            return "L'utilisateur a refusé de lancer Claude Code."
        task = self.launch_claude_project(folder, consigne)
        if task["etat"] == TaskQueue.WAITING:
            return (f"Le projet est dans la file des tâches : Claude Code se lancera dans {folder} "
                    "quand la tâche en cours sera finie.")
        return f"Claude Code a été lancé dans {folder}. Sa réponse s'affichera dans le chat."

    def announce_project(self):
        """Annonce le projet, le nom court du dossier et la consigne, puis attend « oui » ou « non »."""
        folder, consigne, dir_name = self.pending_project
        self.project_announced = True
        self.add_message(
            "Alia", f"Créer le projet dans {folder} avec la consigne « {consigne} » ? "
                    "Réponds oui ou non.", "alia")
        self.speak(f"Je vais créer le projet {os.path.basename(folder)} dans le dossier "
                   f"{dir_name} et demander à Claude Code : {consigne}. "
                   "Tu confirmes ? Réponds oui ou non.")

    def handle_project_answer(self, text):
        """Seul un « oui » clair lance Claude Code ; « non » annule ; sinon on redemande."""
        self.add_message("Vous", text, "user", None, "right")
        answer = parse_confirmation(text)
        if answer == "non":
            self.cancel_pending_project()
            self.speak("D'accord, j'annule.")
        elif answer == "oui":
            folder, consigne, _ = self.pending_project
            self.pending_project = None
            task = self.launch_claude_project(folder, consigne)
            if task["etat"] == TaskQueue.WAITING:
                self.speak("D'accord, je l'ajoute à la file : il partira après la tâche en cours.")
            else:
                self.speak("C'est parti, je lance Claude Code.")
        else:
            self.project_announced = False   # resume_listening relira la demande

    def cancel_pending_project(self):
        """Abandonne la création en attente de confirmation, s'il y en a une."""
        if self.pending_project is not None:
            self.pending_project = None
            self.add_message("Alia", "Création du projet annulée.", "alia")

    def launch_claude_project(self, folder, consigne):
        """Ajoute le projet à la file des tâches ; Claude Code se lance quand vient son tour."""
        label = f"Création du projet {os.path.basename(folder)}"
        return self.tasks.add(label, lambda done: self.start_claude_project(folder, consigne, done),
                              cancel=self.cancel_claude_project)

    def cancel_claude_project(self):
        """Arrête Claude Code en cours (croix du bloc Tâches)."""
        if self.claude_worker is not None:
            self.claude_worker.cancel()

    def start_claude_project(self, folder, consigne, done):
        """Lance Claude Code en arrière-plan ; sa sortie s'affichera dans le chat."""
        self.add_message("Alia", f"Je lance Claude Code dans {folder}…", "alia")
        self.claude_done = done
        self.claude_worker = ClaudeProjectWorker(folder, consigne)
        self.claude_worker.finished.connect(self.on_claude_finished)
        self.claude_worker.start()

    def on_claude_finished(self):
        worker = self.claude_worker
        self.claude_worker = None
        self.add_message("Claude Code", worker.output, "claude")
        done, self.claude_done = self.claude_done, None
        if done is not None:
            done(worker.success)    # la tâche passe en « terminée » ou « échouée »

    def on_sources(self, results):
        self.pending_sources = results
        if self.current_bubble is not None:
            self.current_bubble.add_sources(results)
        self.scroll_to_bottom()

    def on_chunk(self, piece):
        self.partial += piece
        if self.current_bubble is not None:
            self.current_bubble.set_text(self.partial)
        self.scroll_to_bottom()

    def on_completed(self, full_text):
        message = {
            "role": "assistant",
            "content": full_text,
            "time": datetime.now().strftime("%H:%M"),
        }
        if self.pending_sources:
            message["sources"] = self.pending_sources
        self.current["messages"].append(message)
        save_conversations(self.conversations)

        # En mode conversation, la réponse est lue à voix haute
        if self.conversation_active and full_text.strip():
            self.speak(full_text)

    def on_failed(self, message):
        messages = self.current["messages"]
        if not self.partial:
            # Rien reçu : on retire la question et la bulle vide, pour pouvoir réessayer
            if messages and messages[-1]["role"] == "user":
                messages.pop()
            if self.current_bubble is not None:
                row = self.current_bubble.parentWidget()
                if row is not None:
                    row.deleteLater()
        save_conversations(self.conversations)
        self.add_message("Erreur", message, "error", None, "left")

    def on_worker_finished(self, worker):
        # Fin du premier appel, qui vient de demander des outils : on l'ignore
        if self.tool_handoff:
            self.tool_handoff = False
            return
        # Un worker remplacé ne doit pas remettre l'interface à zéro
        if worker is not self.worker:
            return
        self.worker = None
        self.current_bubble = None
        self.pending_sources = []
        self.set_busy(False)
        self.resume_listening()


# ----- Tests des moteurs (boutons « Test ») -----

def test_whisper(size):
    """Charge Whisper à la taille choisie et transcrit une seconde de silence."""
    import numpy as np
    from faster_whisper import WhisperModel

    model = WhisperModel(size, device="cpu", compute_type="int8")
    segments, _ = model.transcribe(np.zeros(SAMPLE_RATE, dtype="float32"), language="fr")
    list(segments)


def test_ollama(url, model):
    """Demande une réponse très courte au modèle Ollama choisi."""
    response = requests.post(
        f"{url.rstrip('/')}/api/generate",
        json={"model": model, "prompt": "Réponds juste OK.", "stream": False,
              "options": {"num_predict": 5}},
        timeout=120,
    )
    response.raise_for_status()
    if "response" not in response.json():
        raise RuntimeError("réponse d'Ollama illisible")


def synthesize_wav(voice, text, wav_path):
    """Fait lire un texte par Piper avec la voix donnée, dans un fichier WAV."""
    if not os.path.exists(PIPER_EXE) or not os.path.exists(voice):
        raise RuntimeError("Piper ou la voix introuvable")
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    subprocess.run(
        [PIPER_EXE, "--model", voice, "--output_file", wav_path],
        input=text.encode("utf-8"), capture_output=True, timeout=120, env=env,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), check=True,
    )


def test_piper(voice):
    """Fait dire une phrase à Piper avec la voix choisie, sur le haut-parleur et au volume réglés."""
    wav_path = os.path.join(tempfile.gettempdir(), "alia_test_voix.wav")
    synthesize_wav(voice, "Bonjour, je suis Alia.", wav_path)
    volume = load_voice_volume()
    if volume != 100:
        scale_wav(wav_path, volume / 100.0)
    play_wav(wav_path, wav_duration(wav_path), lambda: False)


def test_microphone(name):
    """Enregistre une seconde sur le micro choisi."""
    import sounddevice as sd

    sd.rec(SAMPLE_RATE, samplerate=SAMPLE_RATE, channels=1, dtype="float32",
           device=resolve_audio_device(name, "input"))
    sd.wait()


def test_speaker(name, volume):
    """Joue un bip court sur le haut-parleur choisi, au volume de la voix."""
    import numpy as np
    import sounddevice as sd

    rate = 44100
    t = np.arange(int(rate * 0.4)) / rate
    tone = (0.3 * volume / 100.0 * np.sin(2 * np.pi * 440 * t)).astype("float32")
    sd.play(tone, rate, device=resolve_audio_device(name, "output"))
    sd.wait()


class TestWorker(QThread):
    """Lance un test de moteur en arrière-plan ; result(vrai si le moteur répond, détail)."""

    result = pyqtSignal(bool, str)

    def __init__(self, test, parent=None):
        super().__init__(parent)
        self.test = test

    def run(self):
        try:
            self.test()
            self.result.emit(True, "")
        except Exception as e:
            self.result.emit(False, str(e) or e.__class__.__name__)


class TestButton(QWidget):
    """Bouton « Test » suivi de son résultat : « OK » en vert, « Erreur » en rouge (détail en info-bulle)."""

    def __init__(self, make_test, parent=None):
        super().__init__(parent)
        self.make_test = make_test      # renvoie la fonction à tester, avec les choix du moment
        self.worker = None
        self.button = QPushButton("Test")
        self.button.clicked.connect(self.start)
        self.label = QLabel("")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.button)
        layout.addWidget(self.label, 1)

    def start(self):
        self.button.setEnabled(False)
        self.label.setToolTip("")
        self.label.setStyleSheet(f"color: {MUTED};")
        self.label.setText("Test en cours…")
        self.worker = TestWorker(self.make_test(), self)
        self.worker.result.connect(self.show_result)
        self.worker.start()

    def show_result(self, ok, detail):
        self.button.setEnabled(True)
        if ok:
            self.label.setStyleSheet("color: #39d353; font-weight: bold;")
            self.label.setText("OK")
        else:
            self.label.setStyleSheet(f"color: {THEME['error']}; font-weight: bold;")
            self.label.setText("Erreur")
            self.label.setToolTip(detail)


def section_title(text):
    """Titre de section en gras, pour les fenêtres de paramètres."""
    label = QLabel(text)
    label.setStyleSheet("font-weight: bold;")
    return label


def voice_combo(selected):
    """Liste des voix Piper téléchargées ; la voix choisie est sélectionnée."""
    combo = QComboBox()
    for path in find_piper_voices():
        combo.addItem(os.path.splitext(os.path.basename(path))[0], path)
    index = combo.findData(selected)
    if index < 0 and os.path.exists(selected):
        combo.addItem(os.path.splitext(os.path.basename(selected))[0], selected)
        index = combo.count() - 1
    combo.setCurrentIndex(max(index, 0))
    return combo


class ColorWheel(QWidget):
    """Roue chromatique circulaire : la teinte suit l'angle, la saturation la distance au centre."""

    color_changed = pyqtSignal(QColor)

    def __init__(self, color, parent=None):
        super().__init__(parent)
        self.setMinimumSize(180, 180)
        self.color = QColor(color)

    def wheel(self):
        """Centre et rayon de la roue."""
        radius = min(self.width(), self.height()) / 2 - 10   # marge pour le repère
        return QPointF(self.width() / 2, self.height() / 2), radius

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        center, radius = self.wheel()
        hues = QConicalGradient(center, 0)
        for i in range(13):
            hues.setColorAt(i / 12, QColor.fromHsvF((i / 12) % 1.0, 1.0, 1.0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(hues)
        p.drawEllipse(center, radius, radius)
        whites = QRadialGradient(center, radius)
        whites.setColorAt(0, QColor(255, 255, 255, 255))
        whites.setColorAt(1, QColor(255, 255, 255, 0))
        p.setBrush(whites)
        p.drawEllipse(center, radius, radius)
        # Repère de la couleur choisie
        angle = math.radians(max(0.0, self.color.hsvHueF()) * 360)
        distance = self.color.hsvSaturationF() * radius
        point = QPointF(center.x() + math.cos(angle) * distance,
                        center.y() - math.sin(angle) * distance)
        p.setBrush(self.color)
        p.setPen(QPen(QColor("#000000"), 2))
        p.drawEllipse(point, 7, 7)
        p.setPen(QPen(QColor("#ffffff"), 1))
        p.drawEllipse(point, 8.5, 8.5)

    def pick(self, pos):
        center, radius = self.wheel()
        dx, dy = pos.x() - center.x(), center.y() - pos.y()
        hue = (math.degrees(math.atan2(dy, dx)) % 360) / 360
        saturation = min(1.0, math.hypot(dx, dy) / radius)
        self.color = QColor.fromHsvF(hue, saturation, 1.0)
        self.update()
        self.color_changed.emit(self.color)

    def mousePressEvent(self, event):
        self.pick(event.position())

    def mouseMoveEvent(self, event):
        if event.buttons() & Qt.MouseButton.LeftButton:
            self.pick(event.position())


class ParametersDialog(QDialog):
    """Fenêtre de paramètres : contenu propre à chaque fenêtre, puis « Appliquer » et « Fermer »."""

    applied = pyqtSignal()

    def __init__(self, title, parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setModal(False)
        self.content = QVBoxLayout()
        self.status = QLabel("")
        apply_btn = QPushButton("Appliquer")
        apply_btn.clicked.connect(self.on_apply)
        close_btn = QPushButton("Fermer")
        close_btn.clicked.connect(self.close)
        buttons = QHBoxLayout()
        buttons.addWidget(self.status, 1)
        buttons.addWidget(apply_btn)
        buttons.addWidget(close_btn)
        layout = QVBoxLayout(self)
        layout.addLayout(self.content)
        layout.addStretch()
        layout.addLayout(buttons)

    def on_apply(self):
        try:
            self.apply()
        except (OSError, SettingsUnreadableError) as e:
            QMessageBox.warning(self, "Erreur", f"Sauvegarde impossible : {e}")
            return
        self.status.setText("Paramètres appliqués.")
        self.applied.emit()

    def apply(self):
        raise NotImplementedError


class CustomiseAssistantDialog(ParametersDialog):
    """Customise Assistant : ton nom, la voix, la couleur quand l'assistant parle, le thème."""

    def __init__(self, parent=None):
        super().__init__("Customise Assistant", parent)
        data = load_settings_data()
        theme_name, font_size = load_theme_prefs()

        self.name_input = QLineEdit(str(data.get("nom_utilisateur", "")))
        self.name_input.setPlaceholderText("L'assistant t'appellera par ce nom")
        self.voice_combo = voice_combo(PIPER_VOICE)

        self.wheel = ColorWheel(assistant_color())
        self.color_preview = QLabel()
        self.color_preview.setFixedSize(40, 24)
        self.wheel.color_changed.connect(self.show_color)
        self.show_color(self.wheel.color)
        self.color_chosen = False   # tant que la roue n'est pas touchée, la couleur reste celle enregistrée
        self.wheel.color_changed.connect(lambda _: setattr(self, "color_chosen", True))

        self.theme_combo = QComboBox()
        self.theme_combo.addItems(list(THEMES.keys()))
        self.theme_combo.setCurrentText(theme_name)
        self.size_combo = QComboBox()
        self.size_combo.addItems(list(FONT_SIZES.keys()))
        self.size_combo.setCurrentText(next(k for k, v in FONT_SIZES.items() if v == font_size))

        form = QFormLayout()
        form.addRow("Ton nom :", self.name_input)
        form.addRow("Voix :", self.voice_combo)
        self.content.addLayout(form)

        self.content.addWidget(section_title("Couleur de l'assistant quand il parle"))
        color_row = QHBoxLayout()
        color_row.addWidget(self.wheel, 1)
        color_row.addWidget(self.color_preview, 0, Qt.AlignmentFlag.AlignBottom)
        self.content.addLayout(color_row)

        self.content.addWidget(section_title("Thèmes"))
        theme_form = QFormLayout()
        theme_form.addRow("Thème de l'interface :", self.theme_combo)
        theme_form.addRow("Taille du texte :", self.size_combo)
        self.content.addLayout(theme_form)
        self.resize(420, 560)

    def show_color(self, color):
        self.color_preview.setStyleSheet(
            f"background: {color.name()}; border: 1px solid {THEME['text']}; border-radius: 4px;"
        )

    def apply(self):
        global PIPER_VOICE, ASSISTANT_COLOR
        theme = self.theme_combo.currentText()
        font_size = FONT_SIZES[self.size_combo.currentText()]
        values = {
            "nom_utilisateur": self.name_input.text().strip(),
            "theme": theme,
            "font_size": font_size,
        }
        voice = self.voice_combo.currentData()
        if voice:
            values["piper_voice"] = voice
        if self.color_chosen:
            values["couleur_assistant"] = self.wheel.color.name()
        update_settings(values)
        if voice:
            PIPER_VOICE = voice
        if self.color_chosen:
            ASSISTANT_COLOR = self.wheel.color.name()
        set_theme(theme, font_size)


class AudioDevicesDialog(ParametersDialog):
    """Audio Devices : micro, haut-parleur (chacun avec un test) et volume de la voix."""

    def __init__(self, parent=None):
        super().__init__("Audio Devices", parent)
        data = load_settings_data()
        self.mic_combo = self.device_combo("input", data.get("micro"))
        self.speaker_combo = self.device_combo("output", data.get("haut_parleur"))

        self.volume_slider = QSlider(Qt.Orientation.Horizontal)
        self.volume_slider.setRange(10, 100)
        self.volume_slider.setValue(load_voice_volume())
        self.volume_label = QLabel(f"{self.volume_slider.value()} %")
        self.volume_slider.valueChanged.connect(lambda v: self.volume_label.setText(f"{v} %"))
        volume_row = QHBoxLayout()
        volume_row.addWidget(self.volume_slider, 1)
        volume_row.addWidget(self.volume_label)

        form = QFormLayout()
        form.addRow("Microphone :", self.mic_combo)
        form.addRow("", TestButton(lambda: (lambda n=self.mic_combo.currentData(): test_microphone(n))))
        form.addRow("Haut-parleur :", self.speaker_combo)
        form.addRow("", TestButton(lambda: (lambda n=self.speaker_combo.currentData(),
                                            v=self.volume_slider.value(): test_speaker(n, v))))
        form.addRow("Volume de la voix :", volume_row)
        self.content.addLayout(form)
        self.resize(480, 260)

    @staticmethod
    def device_combo(kind, selected):
        """Périphérique du système en premier (choisi par défaut), puis les périphériques trouvés."""
        combo = QComboBox()
        combo.addItem("Périphérique du système", "")
        try:
            names = list_audio_devices(kind)
        except Exception:
            names = []
        for name in names:
            combo.addItem(name, name)
        combo.setCurrentIndex(max(combo.findData(selected or ""), 0))
        return combo

    def apply(self):
        update_settings({
            "micro": self.mic_combo.currentData(),
            "haut_parleur": self.speaker_combo.currentData(),
            "voice_volume": self.volume_slider.value(),
        })


class PermissionsDialog(ParametersDialog):
    """Autorisations : les outils toujours autorisés, retirables un par un."""

    def __init__(self, parent=None):
        super().__init__("Autorisations", parent)
        self.permissions_box = QWidget()
        self.permissions_layout = QVBoxLayout(self.permissions_box)
        self.permissions_layout.setContentsMargins(0, 0, 0, 0)
        form = QFormLayout()
        form.addRow(section_title("Autorisations mémorisées"))
        form.addRow(self.permissions_box)
        self.content.addLayout(form)
        self.refresh_permissions()
        self.resize(420, 220)

    def showEvent(self, event):
        """À chaque ouverture, la liste reprend les autorisations ajoutées depuis le chat."""
        super().showEvent(event)
        self.refresh_permissions()

    def refresh_permissions(self):
        """Une ligne par outil toujours autorisé, avec un bouton « Retirer »."""
        while self.permissions_layout.count():
            item = self.permissions_layout.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()
        names = load_always_allowed()
        if not names:
            self.permissions_layout.addWidget(QLabel("Aucune autorisation mémorisée."))
            return
        for name in names:
            row = QWidget()
            row_layout = QHBoxLayout(row)
            row_layout.setContentsMargins(0, 0, 0, 0)
            row_layout.addWidget(QLabel(name), 1)
            remove_btn = QPushButton("Retirer")
            remove_btn.clicked.connect(lambda _, n=name: self.remove_permission(n))
            row_layout.addWidget(remove_btn)
            self.permissions_layout.addWidget(row)

    def remove_permission(self, name):
        """Retire tout de suite une autorisation : l'outil redemandera ta confirmation."""
        try:
            save_always_allowed([n for n in load_always_allowed() if n != name])
        except (OSError, SettingsUnreadableError) as e:
            QMessageBox.warning(self, "Erreur", f"Sauvegarde impossible : {e}")
            return
        self.status.setText(f"Autorisation retirée : {name}.")
        self.refresh_permissions()

    def apply(self):
        """Les retraits sont enregistrés tout de suite : Appliquer relit seulement la liste."""
        self.refresh_permissions()


class EngineProvidersDialog(ParametersDialog):
    """Engine & Providers : mode Cloud (Claude) ou Local (Whisper, Ollama, Piper), clés API."""

    LOCAL_PROVIDERS = [("Ollama", True), ("LM Studio (bientôt)", False), ("llama.cpp (bientôt)", False)]
    LISTEN_ENGINES = ["Whisper"]   # moteurs d'écoute ; d'autres pourront s'ajouter ici
    VOICE_ENGINES = ["Piper"]      # moteurs de voix ; d'autres pourront s'ajouter ici
    CLAUDE_MODELS = ["claude-haiku-5-5", "claude-sonnet-5-5", "claude-opus-5-5"]

    def __init__(self, parent=None):
        super().__init__("Engine & Providers", parent)
        data = load_settings_data()
        mode, _, credentials = load_cloud_settings()
        url, model = load_settings_file()

        # Clés API : toutes les clés au même endroit, quel que soit le mode
        claude_key, claude_model = credentials["claude"]
        self.key_input = QLineEdit(claude_key)
        self.key_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.key_input.setPlaceholderText("Clé API Claude")
        self.brave_input = QLineEdit(load_brave_key())
        self.brave_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.brave_input.setPlaceholderText("Clé API Brave Search")
        keys_form = QFormLayout()
        keys_form.addRow(section_title("Clés API"))
        keys_form.addRow("Clé Claude :", self.key_input)
        keys_form.addRow("Clé Brave :", self.brave_input)
        self.content.addLayout(keys_form)

        self.mode_combo = QComboBox()
        self.mode_combo.addItem("Local", "local")
        self.mode_combo.addItem("Cloud", "cloud")
        self.mode_combo.setCurrentIndex(self.mode_combo.findData(mode))
        self.mode_combo.currentIndexChanged.connect(self.update_mode)
        mode_form = QFormLayout()
        mode_form.addRow("Mode :", self.mode_combo)
        self.content.addLayout(mode_form)

        # Mode Cloud : Claude, une clé (pour l'application et pour Claude Code) et le modèle
        self.cloud_box = QWidget()
        cloud_form = QFormLayout(self.cloud_box)
        cloud_form.setContentsMargins(0, 0, 0, 0)
        self.provider_combo = QComboBox()
        self.provider_combo.addItem("Claude", "claude")
        self.claude_model_combo = QComboBox()
        self.claude_model_combo.setEditable(True)
        self.claude_model_combo.addItems(self.CLAUDE_MODELS)
        self.claude_model_combo.setCurrentText(claude_model)
        self.claude_code_check = QCheckBox("Claude API")
        self.claude_code_check.setChecked(load_claude_code_api())
        self.claude_code_check.setToolTip("Coché : Claude Code utilise cette clé. Décoché : l'abonnement.")
        cloud_form.addRow(section_title("Claude"))
        cloud_form.addRow("Fournisseur :", self.provider_combo)
        cloud_form.addRow("Modèle :", self.claude_model_combo)
        self.content.addWidget(self.cloud_box)

        # Mode Local : écoute, réflexion, voix
        self.local_box = QWidget()
        local_form = QFormLayout(self.local_box)
        local_form.setContentsMargins(0, 0, 0, 0)

        self.whisper_combo = QComboBox()
        self.whisper_combo.addItems(WHISPER_SIZES)
        self.whisper_combo.setCurrentText(load_whisper_size())
        self.listen_engine_combo = QComboBox()
        self.listen_engine_combo.addItems(self.LISTEN_ENGINES)
        local_form.addRow(section_title("1. Écoute :"), self.listen_engine_combo)
        local_form.addRow("Taille du modèle :", self.whisper_combo)
        local_form.addRow("", TestButton(
            lambda: (lambda s=self.whisper_combo.currentText(): test_whisper(s))))

        self.local_provider_combo = QComboBox()
        for label, available in self.LOCAL_PROVIDERS:
            self.local_provider_combo.addItem(label)
            if not available:
                self.local_provider_combo.model().item(self.local_provider_combo.count() - 1).setEnabled(False)
        self.url_input = QLineEdit(url)
        self.ollama_combo = QComboBox()
        self.ollama_combo.setEditable(True)
        self.ollama_combo.addItem(model)
        self.ollama_combo.setCurrentText(model)
        refresh_btn = QPushButton("Rafraîchir la liste")
        refresh_btn.clicked.connect(lambda: self.refresh_models(silent=False))
        model_row = QHBoxLayout()
        model_row.addWidget(self.ollama_combo, 1)
        model_row.addWidget(refresh_btn)
        local_form.addRow(section_title("2. Réflexion — Ollama"))
        local_form.addRow("Fournisseur local :", self.local_provider_combo)
        local_form.addRow("Serveur :", self.url_input)
        local_form.addRow("Modèle Qwen :", model_row)
        local_form.addRow("", TestButton(
            lambda: (lambda u=self.url_input.text().strip() or DEFAULT_URL,
                     m=self.ollama_combo.currentText().strip(): test_ollama(u, m))))

        self.voice_combo = voice_combo(PIPER_VOICE)
        self.voice_engine_combo = QComboBox()
        self.voice_engine_combo.addItems(self.VOICE_ENGINES)
        local_form.addRow(section_title("3. Voix :"), self.voice_engine_combo)
        local_form.addRow("Voix :", self.voice_combo)
        local_form.addRow("", TestButton(
            lambda: (lambda v=self.voice_combo.currentData() or PIPER_VOICE: test_piper(v))))
        local_form.addRow("Claude Code :", self.claude_code_check)
        self.content.addWidget(self.local_box)

        self.update_mode()
        self.refresh_models(silent=True)
        self.resize(560, 640)

    def update_mode(self):
        cloud = self.mode_combo.currentData() == "cloud"
        self.cloud_box.setVisible(cloud)
        self.local_box.setVisible(not cloud)

    def refresh_models(self, silent=False):
        """Liste les modèles Qwen installés dans Ollama."""
        url = self.url_input.text().strip() or DEFAULT_URL
        current = self.ollama_combo.currentText().strip()
        try:
            names = [n for n in fetch_installed_models(url) if n.lower().startswith("qwen")]
        except Exception as e:
            if not silent:
                self.status.setText(f"Liste indisponible : {e}")
            return
        self.ollama_combo.clear()
        self.ollama_combo.addItems(names)
        if current:
            self.ollama_combo.setCurrentText(current)
        if not silent:
            self.status.setText(f"{len(names)} modèle(s) Qwen trouvé(s).")

    def apply(self):
        global PIPER_VOICE
        url = self.url_input.text().strip()
        model = self.ollama_combo.currentText().strip()
        if not url or not model:
            raise OSError("remplis l'adresse du serveur et le nom du modèle")
        values = {
            "mode": self.mode_combo.currentData(),
            "cloud_fournisseur": "claude",
            "cloud_claude_cle": self.key_input.text().strip(),
            "cloud_claude_modele": self.claude_model_combo.currentText().strip(),
            "claude_code_api": self.claude_code_check.isChecked(),
            "whisper_taille": self.whisper_combo.currentText(),
            "server_url": url,
            "model_name": model,
            "brave_api_key": self.brave_input.text().strip(),
        }
        voice = self.voice_combo.currentData()
        if voice:
            values["piper_voice"] = voice
        update_settings(values)
        if voice:
            PIPER_VOICE = voice


class GaugeWidget(QWidget):
    """Cadran rond : arc de fond, arc de valeur, graduations, pourcentage et libellé."""

    START_ANGLE = 225   # en degrés : l'arc part d'en bas à gauche
    SPAN_ANGLE = 270    # et tourne dans le sens horaire jusqu'en bas à droite
    TICKS = 28

    def __init__(self, label, parent=None, unit="%", min_size=80):
        super().__init__(parent)
        self.label = label
        self.unit = unit        # « % » pour les cadrans principaux, « °C » pour les températures
        self.value = None
        self.text = "--"
        self.setMinimumSize(min_size, min_size)

    def set_value(self, value):
        """Valeur de 0 à 100 (l'arc se remplit d'autant), ou texte comme « N/A » si indisponible."""
        if isinstance(value, (int, float)):
            self.value = max(0.0, min(100.0, float(value)))
            self.text = f"{self.value:.0f} {self.unit}"
        else:
            self.value = None
            self.text = str(value)
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        side = min(self.width(), self.height()) - 4
        cx, cy = self.width() / 2, self.height() / 2
        radius = side / 2
        accent = QColor(THEME["user"])

        # Petites graduations autour du cadran
        p.setPen(QPen(QColor(MUTED), 1))
        for i in range(self.TICKS):
            angle = math.radians(self.START_ANGLE - i * self.SPAN_ANGLE / (self.TICKS - 1))
            c, s = math.cos(angle), -math.sin(angle)
            inner = radius * 0.86
            p.drawLine(QPointF(cx + c * inner, cy + s * inner),
                       QPointF(cx + c * radius, cy + s * radius))

        # Arc de fond puis arc de valeur
        thickness = max(3.0, side * 0.07)
        arc_radius = radius * 0.72
        arc_rect = QRectF(cx - arc_radius, cy - arc_radius, arc_radius * 2, arc_radius * 2)
        pen = QPen(QColor("#2a2a38"), thickness)
        pen.setCapStyle(Qt.PenCapStyle.FlatCap)
        p.setPen(pen)
        p.drawArc(arc_rect, self.START_ANGLE * 16, -self.SPAN_ANGLE * 16)
        if self.value:
            pen.setColor(accent)
            p.setPen(pen)
            p.drawArc(arc_rect, self.START_ANGLE * 16,
                      -int(self.SPAN_ANGLE * self.value / 100 * 16))

        # Pourcentage au centre, libellé en dessous
        font = QFont(self.font())
        font.setPixelSize(max(9, int(side * 0.17)))
        font.setBold(True)
        p.setFont(font)
        p.setPen(accent)
        p.drawText(QRectF(cx - radius, cy - side * 0.16, side, side * 0.22),
                   Qt.AlignmentFlag.AlignCenter, self.text)
        font.setPixelSize(max(8, int(side * 0.085)))
        font.setBold(False)
        p.setFont(font)
        p.setPen(QColor(THEME["text"]))
        p.drawText(QRectF(cx - radius, cy + side * 0.07, side, side * 0.12),
                   Qt.AlignmentFlag.AlignCenter, self.label)


class SystemPanel(QWidget):
    """Cadre du bloc « SYSTEME » : coins coupés, bordure fine, titre et cadrans en triangle."""

    CUT = 12            # taille des coins coupés, en pixels
    TITLE_HEIGHT = 30
    MARGIN = 10         # marge à gauche, à droite et en bas (en haut : la bande du titre)
    GAP = 4             # entre un cadran principal et le petit cadran de température dessous
    # Taille des cadrans par rapport à la largeur du bloc (87 et 46 px pour un menu de 312 px)
    GAUGE_SCALE = 0.2975
    TEMP_SCALE = 0.1575

    def __init__(self, title, parent=None):
        super().__init__(parent)
        self.title = title
        self.gauges = {}
        self.temps = {}     # petits cadrans de température sous GPU et CPU
        for name in ("GPU", "CPU", "MEMOIRE"):
            self.gauges[name] = GaugeWidget(name, self)
        for name in ("GPU", "CPU"):
            self.temps[name] = GaugeWidget("TEMP", self, unit="°C", min_size=40)

    def gauge_sizes(self, width):
        """Côté des cadrans principaux et des petits cadrans pour cette largeur de bloc."""
        return round(width * self.GAUGE_SCALE), round(width * self.TEMP_SCALE)

    def content_height(self, width):
        """Hauteur occupée par les cadrans : le plus bas des petits cadrans de température
        (sous GPU et CPU) ou de MEMOIRE (qui descend d'un demi-cadran)."""
        main, temp = self.gauge_sizes(width)
        return max(main + self.GAP + temp, main + main // 2)

    def height_for(self, width):
        """Hauteur juste nécessaire : bande du titre, cadrans, marge du bas."""
        return self.TITLE_HEIGHT + self.content_height(width) + self.MARGIN

    def resizeEvent(self, event):
        """Triangle à base large : GPU en haut à gauche, CPU en haut à droite, écartés,
        MEMOIRE au centre, entre les deux, au niveau du bas des autres cadrans ;
        les petits cadrans de température sous GPU et CPU."""
        super().resizeEvent(event)
        main, temp = self.gauge_sizes(self.width())
        # Contenu centré verticalement sous le titre (aucun jeu à la hauteur juste nécessaire)
        content = self.content_height(self.width())
        top = self.TITLE_HEIGHT + max(0, (self.height() - self.TITLE_HEIGHT - self.MARGIN - content) // 2)
        left, right = self.MARGIN, self.width() - self.MARGIN - main
        self.gauges["GPU"].setGeometry(left, top, main, main)
        self.gauges["CPU"].setGeometry(right, top, main, main)
        self.gauges["MEMOIRE"].setGeometry((self.width() - main) // 2, top + main // 2, main, main)
        for name, x in (("GPU", left), ("CPU", right)):
            self.temps[name].setGeometry(x + (main - temp) // 2, top + main + self.GAP, temp, temp)

    def set_temperature(self, name, value):
        """Température en °C sur le petit cadran indiqué, ou « N/A » (cadran vide)."""
        self.temps[name].set_value(value)

    def apply_theme(self):
        for gauge in list(self.gauges.values()) + list(self.temps.values()):
            gauge.update()
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        accent = QColor(THEME["user"])
        c = self.CUT
        left, top = 0.5, 0.5
        right, bottom = self.width() - 0.5, self.height() - 0.5

        # Cadre aux quatre coins coupés en diagonale
        shape = QPolygonF([
            QPointF(left + c, top), QPointF(right - c, top),
            QPointF(right, top + c), QPointF(right, bottom - c),
            QPointF(right - c, bottom), QPointF(left + c, bottom),
            QPointF(left, bottom - c), QPointF(left, top + c),
        ])
        p.setPen(QPen(accent, 1))
        p.setBrush(QColor(THEME["card"]))
        p.drawPolygon(shape)

        # Petite ligne lumineuse en haut à gauche du titre : un halo puis un trait net
        glow = QColor(accent)
        glow.setAlpha(70)
        start, end = QPointF(left + c + 4, top + 1.5), QPointF(left + c + 40, top + 1.5)
        p.setPen(QPen(glow, 6))
        p.drawLine(start, end)
        p.setPen(QPen(accent, 2))
        p.drawLine(start, end)

        # Titre
        font = QFont(self.font())
        font.setPixelSize(FONT_SIZE)
        font.setBold(True)
        p.setFont(font)
        p.drawText(QRectF(left + c + 4, top + 6, self.width() - 2 * c, self.TITLE_HEIGHT - 8),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self.title)


class StatusPanel(QWidget):
    """Bloc « STATUT » : même cadre que le bloc système, une ligne libellé / valeur par indicateur."""

    CUT = SystemPanel.CUT
    TITLE_HEIGHT = SystemPanel.TITLE_HEIGHT
    paintEvent = SystemPanel.paintEvent     # même cadre aux coins coupés et même titre

    def __init__(self, title, names, parent=None):
        super().__init__(parent)
        self.title = title
        self.name_labels = []
        self.values = {}
        grid = QGridLayout(self)
        grid.setContentsMargins(14, self.TITLE_HEIGHT, 14, 12)
        grid.setVerticalSpacing(6)
        grid.setColumnStretch(1, 1)
        for row, name in enumerate(names):
            name_label = QLabel(name)
            value_label = QLabel("--")
            value_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            # Une valeur trop longue est coupée au lieu d'élargir le menu (texte complet en info-bulle)
            value_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            grid.addWidget(name_label, row, 0)
            grid.addWidget(value_label, row, 1)
            self.name_labels.append(name_label)
            self.values[name] = value_label

    def set_value(self, name, text):
        self.values[name].setText(text)
        self.values[name].setToolTip(text)

    def apply_theme(self):
        """Libellés en couleur de texte, valeurs en couleur d'accent, comme les cadrans."""
        for label in self.name_labels:
            label.setStyleSheet(
                f"background: transparent; color: {THEME['text']}; font-size: {FONT_SIZE - 1}px;"
            )
        for label in self.values.values():
            label.setStyleSheet(
                f"background: transparent; color: {THEME['user']}; "
                f"font-size: {FONT_SIZE - 1}px; font-weight: bold;"
            )
        self.update()


class TaskPanel(QWidget):
    """Bloc « TÂCHES » : les dernières tâches avec leur heure de début et leur état."""

    CUT = SystemPanel.CUT
    TITLE_HEIGHT = SystemPanel.TITLE_HEIGHT
    paintEvent = SystemPanel.paintEvent     # même cadre que les blocs SYSTEME et STATUT
    MAX_ROWS = 4
    cancel_requested = pyqtSignal(int)      # id de la tâche dont on a cliqué la croix

    def __init__(self, title, parent=None):
        super().__init__(parent)
        self.title = title
        self.tasks = []
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(14, self.TITLE_HEIGHT, 14, 12)
        self.grid.setVerticalSpacing(6)
        self.grid.setColumnStretch(0, 1)
        self.rebuild()

    def show_tasks(self, tasks):
        """Affiche ces tâches (les plus récentes d'abord) ; appelé à chaque changement d'état."""
        self.tasks = tasks[:self.MAX_ROWS]
        self.rebuild()

    def apply_theme(self):
        self.rebuild()
        self.update()

    def rebuild(self):
        while self.grid.count():
            item = self.grid.takeAt(0)
            if item.widget() is not None:
                item.widget().hide()        # sinon l'ancienne ligne reste visible jusqu'à sa suppression
                item.widget().deleteLater()
        size = FONT_SIZE - 1
        if not self.tasks:
            empty = QLabel("Aucune tâche pour l'instant.")
            empty.setStyleSheet(f"background: transparent; color: {MUTED}; font-size: {size}px;")
            self.grid.addWidget(empty, 0, 0, 1, 3)
            return
        state_colors = {
            TaskQueue.WAITING: MUTED,
            TaskQueue.RUNNING: THEME["user"],
            TaskQueue.DONE: THEME["user"],
            TaskQueue.FAILED: THEME["error"],
        }
        for row, task in enumerate(self.tasks):
            start = task["debut"].strftime("%H:%M") if task["debut"] else "--:--"
            name = QLabel(f"{start}  {task['libelle']}")
            name.setToolTip(task["libelle"])
            # Un libellé trop long est coupé au lieu d'élargir le menu
            name.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            name.setStyleSheet(f"background: transparent; color: {THEME['text']}; font-size: {size}px;")
            state = QLabel(task["etat"])
            state.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            state.setStyleSheet(
                f"background: transparent; color: {state_colors[task['etat']]}; "
                f"font-size: {size}px; font-weight: bold;"
            )
            self.grid.addWidget(name, row, 0)
            self.grid.addWidget(state, row, 1)
            # Croix d'annulation, seulement pour une tâche en attente ou en cours
            if task["etat"] in (TaskQueue.WAITING, TaskQueue.RUNNING):
                cross = QPushButton("✕")
                cross.setFixedSize(20, 20)
                cross.setCursor(Qt.CursorShape.PointingHandCursor)
                cross.setToolTip("Annuler cette tâche")
                cross.setStyleSheet(
                    f"QPushButton {{ background: transparent; border: none; color: {MUTED};"
                    f" font-size: {size}px; padding: 0; }}"
                    f" QPushButton:hover {{ color: {THEME['error']}; }}"
                )
                cross.clicked.connect(lambda _, i=task["id"]: self.cancel_requested.emit(i))
                self.grid.addWidget(cross, row, 2)


class AliaLogo(QWidget):
    """Logo circulaire de l'en-tête : un cercle fin et un point central lumineux."""

    SIZE = 56

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(self.SIZE, self.SIZE)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        accent = QColor(THEME["user"])
        center = QPointF(self.width() / 2, self.height() / 2)
        radius = self.SIZE / 2 - 2

        # Cercle extérieur fin, puis un anneau intérieur plus discret
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(accent, 1.5))
        p.drawEllipse(center, radius, radius)
        faint = QColor(accent)
        faint.setAlpha(90)
        p.setPen(QPen(faint, 1))
        p.drawEllipse(center, radius * 0.62, radius * 0.62)

        # Point central lumineux : un halo dégradé, puis un cœur net
        halo = QRadialGradient(center, radius * 0.45)
        glow = QColor(accent)
        glow.setAlpha(170)
        halo.setColorAt(0.0, glow)
        glow.setAlpha(0)
        halo.setColorAt(1.0, glow)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(halo)
        p.drawEllipse(center, radius * 0.45, radius * 0.45)
        p.setBrush(accent)
        p.drawEllipse(center, radius * 0.12, radius * 0.12)


class IcosahedronWidget(QWidget):
    """Icosaèdre en fil de fer de l'écran d'accueil, en perspective, qui tourne sur lui-même.

    Cycle selon l'état d'Alia : assemblé en veille, il commence à se désassembler en écoute,
    ses faces se détachent et tournent en réflexion, et il se reforme en parole.
    """

    # Vitesse de rotation en degrés par seconde, selon l'état
    SPEEDS = {"VEILLE": 8, "ÉCOUTE": 40, "RÉFLEXION": 16, "PAROLE": 12}
    # Désassemblage visé : 0 = faces jointes, 1 = faces détachées
    SPREADS = {"VEILLE": 0.0, "ÉCOUTE": 0.35, "RÉFLEXION": 1.0, "PAROLE": 0.0}
    # Vitesse de la transition (par seconde) : la reformation en parole est la plus rapide
    SPREAD_RATES = {"VEILLE": 1.5, "ÉCOUTE": 1.5, "RÉFLEXION": 1.5, "PAROLE": 8.0}
    FRAME_MS = 33                    # environ 30 images par seconde
    CAMERA = 4.0                     # distance de l'œil au centre (perspective)
    SIZE = 0.34                      # rayon affiché, par rapport au petit côté du widget
    SHRINK = 0.18                    # réduction des faces une fois détachées

    def __init__(self, parent=None):
        super().__init__(parent)
        self.state = "VEILLE"
        self.angle = 0.0
        self.phase = 0.0             # temps écoulé : pulsation, détachement et rotation des faces
        self.spread = 0.0            # désassemblage actuel, qui glisse vers SPREADS[state]
        self.last_tick = time.monotonic()
        self.vertices, self.faces = self.build_icosahedron()
        self.setMinimumSize(220, 220)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(self.FRAME_MS)

    @staticmethod
    def build_icosahedron():
        """Les 12 sommets (sur la sphère de rayon 1) et les 20 faces triangulaires."""
        phi = (1 + math.sqrt(5)) / 2
        raw = []
        for a in (-1, 1):
            for b in (-phi, phi):
                raw += [(0, a, b), (a, b, 0), (b, 0, a)]
        norm = math.sqrt(1 + phi * phi)
        vertices = [tuple(c / norm for c in v) for v in raw]
        # Deux sommets voisins sont à la distance de l'arête : c'est la plus courte
        edge = min(math.dist(vertices[0], v) for v in vertices[1:])
        near = lambda i, j: abs(math.dist(vertices[i], vertices[j]) - edge) < 1e-6
        faces = [(i, j, k) for i in range(12) for j in range(i + 1, 12) for k in range(j + 1, 12)
                 if near(i, j) and near(j, k) and near(i, k)]
        return vertices, faces

    def set_state(self, state):
        if state in self.SPEEDS and state != self.state:
            self.state = state
            self.update()

    def tick(self):
        now = time.monotonic()
        elapsed, self.last_tick = now - self.last_tick, now
        self.angle = (self.angle + self.SPEEDS[self.state] * elapsed) % 360
        self.phase += elapsed
        # Le désassemblage rejoint en douceur la valeur visée par l'état
        target = self.SPREADS[self.state]
        step = min(1.0, elapsed * self.SPREAD_RATES[self.state])
        self.spread += (target - self.spread) * step
        if abs(target - self.spread) < 0.002:
            self.spread = target
        self.update()

    @staticmethod
    def spin(v, axis, angle):
        """Tourne le vecteur v autour de l'axe (unitaire) d'un angle en radians (Rodrigues)."""
        c, s = math.cos(angle), math.sin(angle)
        dot = sum(a * b for a, b in zip(axis, v))
        cross = (axis[1] * v[2] - axis[2] * v[1],
                 axis[2] * v[0] - axis[0] * v[2],
                 axis[0] * v[1] - axis[1] * v[0])
        return tuple(v[i] * c + cross[i] * s + axis[i] * dot * (1 - c) for i in range(3))

    def turn(self, v):
        """Rotation de l'ensemble : autour de l'axe vertical, puis légère inclinaison."""
        yaw = math.radians(self.angle)
        tilt = math.radians(20 + self.angle * 0.37)
        x, y, z = v
        x, z = x * math.cos(yaw) + z * math.sin(yaw), -x * math.sin(yaw) + z * math.cos(yaw)
        y, z = y * math.cos(tilt) - z * math.sin(tilt), y * math.sin(tilt) + z * math.cos(tilt)
        return x, y, z

    def face_points(self, index, face):
        """Sommets d'une face, détachée et tournée selon le désassemblage, avant la rotation d'ensemble."""
        corners = [self.vertices[i] for i in face]
        centre = tuple(sum(c[k] for c in corners) / 3 for k in range(3))
        length = math.sqrt(sum(c * c for c in centre))
        axis = tuple(c / length for c in centre)
        # Assemblé (spread = 0) : la face est à sa place. En se détachant, elle s'écarte du
        # centre en respirant, rétrécit un peu et va-et-vient sur elle-même (jusqu'à 35° environ)
        s = self.spread
        offset = 1 + s * (0.12 + 0.05 * math.sin(self.phase * 0.5 + index * 1.3))
        turn = s * 0.6 * math.sin(self.phase * (0.6 + 0.1 * (index % 3)) + index * 1.7)
        shrink = 1 - self.SHRINK * s
        moved = []
        for corner in corners:
            local = tuple((corner[k] - centre[k]) * shrink for k in range(3))
            local = self.spin(local, axis, turn)
            moved.append(tuple(centre[k] * offset + local[k] for k in range(3)))
        return moved

    def edge_style(self, index, depth):
        """Couleur et épaisseur des arêtes d'une face ; depth va de 0 (arrière) à 1 (avant)."""
        if self.state == "PAROLE":
            color = QColor(assistant_color())
            alpha = 150 + 105 * depth          # toutes allumées, l'arrière un peu moins
        else:
            # Couleur choisie dans Customise Assistant sur toutes les faces, quel que soit l'état ;
            # sans choix, couleur du thème comme avant
            color = QColor(ASSISTANT_COLOR or THEME["user"])
            if self.state == "ÉCOUTE":
                color = color.lighter(130)
                alpha = 60 + 195 * depth
            elif self.state == "RÉFLEXION":
                # Les arêtes pulsent en opacité, avec un décalage d'une face à l'autre
                wave = 0.5 + 0.5 * math.sin(self.phase * 4 - index * 0.6)
                alpha = (40 + 190 * depth) * (0.25 + 0.75 * wave)
            else:
                alpha = 35 + 150 * depth       # veille : discret
        color.setAlpha(int(alpha))
        return color, 0.8 + 0.7 * depth

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setBrush(Qt.BrushStyle.NoBrush)
        cx, cy = self.width() / 2, self.height() / 2
        radius = min(self.width(), self.height()) * self.SIZE

        # Chaque face : ses trois sommets projetés en perspective et sa profondeur
        drawn = []
        for index, face in enumerate(self.faces):
            points, depth = [], 0.0
            for v in self.face_points(index, face):
                x, y, z = self.turn(v)
                scale = radius * self.CAMERA / (self.CAMERA - z)
                points.append(QPointF(cx + x * scale, cy - y * scale))
                depth += z / 3
            drawn.append((depth, index, points))

        # De l'arrière vers l'avant, pour que les arêtes claires passent par-dessus
        for depth, index, points in sorted(drawn):
            front = max(0.0, min(1.0, (depth + 1.1) / 2.2))
            color, width = self.edge_style(index, front)
            polygon = QPolygonF(points)
            if self.state == "PAROLE":
                halo = QColor(assistant_color())
                halo.setAlpha(int(15 + 45 * front))
                p.setPen(QPen(halo, 6))
                p.drawPolygon(polygon)
            p.setPen(QPen(color, width))
            p.drawPolygon(polygon)


class HomePanel(QWidget):
    """Zone centrale de l'accueil : icosaèdre animé et libellé d'état d'Alia."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.icosahedron = IcosahedronWidget()
        self.state_label = QLabel("VEILLE")
        self.state_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 0, 4, 0)
        layout.addWidget(self.icosahedron, 1)
        layout.addWidget(self.state_label)

    def set_state(self, state):
        self.icosahedron.set_state(state)
        self.state_label.setText(state)

    def apply_theme(self):
        self.state_label.setStyleSheet(
            f"background: transparent; color: {THEME['user']};"
            f" font-size: {FONT_SIZE + 5}px; font-weight: bold;"
        )
        font = self.state_label.font()
        font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 8)
        self.state_label.setFont(font)
        self.icosahedron.update()


class AliaWindow(QWidget):
    """Fenêtre principale d'Alia."""

    DAYS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]
    MONTHS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet",
              "août", "septembre", "octobre", "novembre", "décembre"]

    def __init__(self):
        super().__init__()
        self.setWindowTitle("Alia")
        self.resize(1280, 900)          # trois colonnes ; assez haut pour la bulle de chat

        # En-tête : logo à gauche, puis titre, « MARK I · » et définition empilés
        self.logo = AliaLogo()

        self.title_label = QLabel("A.L.I.A.")
        self.glow = QGraphicsDropShadowEffect()
        self.glow.setOffset(0, 0)
        self.glow.setBlurRadius(24)
        self.title_label.setGraphicsEffect(self.glow)

        self.mark_label = QLabel("MARK I ·")

        self.subtitle = QLabel("Assistant Local Intelligent Autonome")

        title_box = QVBoxLayout()
        title_box.setSpacing(0)
        title_box.addWidget(self.title_label)
        title_box.addWidget(self.mark_label)
        title_box.addWidget(self.subtitle)

        # Heure et date en haut à droite
        self.clock_label = QLabel()
        self.clock_label.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.date_label = QLabel()
        self.date_label.setAlignment(Qt.AlignmentFlag.AlignRight)
        clock_box = QVBoxLayout()
        clock_box.setSpacing(0)
        clock_box.addWidget(self.clock_label)
        clock_box.addWidget(self.date_label)
        # Météo sous la date : ville trouvée, température et description
        self.weather_label = QLabel("Météo…")
        self.weather_label.setAlignment(Qt.AlignmentFlag.AlignRight)
        clock_box.addWidget(self.weather_label)
        # Icône « Paramètres » sous la météo : ouvre, vers la droite, le menu des paramètres
        self.settings_btn = QPushButton()
        self.settings_btn.setIcon(QIcon(SETTINGS_ICON_PATH))
        self.settings_btn.setIconSize(self.settings_btn.iconSize() * 1.5)
        self.settings_btn.setToolTip("Paramètres")
        self.settings_btn.setStyleSheet("padding: 2px 6px;")
        self.settings_btn.clicked.connect(self.open_settings)
        self.settings_menu = QMenu(self)
        self.settings_menu.addAction("Customise Assistant",
                                     lambda: self.open_parameters(CustomiseAssistantDialog))
        self.settings_menu.addAction("Audio Devices",
                                     lambda: self.open_parameters(AudioDevicesDialog))
        self.settings_menu.addAction("Autorisations",
                                     lambda: self.open_parameters(PermissionsDialog))
        self.settings_menu.addAction("Engine & Providers",
                                     lambda: self.open_parameters(EngineProvidersDialog))
        clock_box.addSpacing(4)
        clock_box.addWidget(self.settings_btn, 0, Qt.AlignmentFlag.AlignRight)

        header = QHBoxLayout()
        header.setSpacing(12)
        header.addWidget(self.logo, 0, Qt.AlignmentFlag.AlignVCenter)
        header.addLayout(title_box)
        # Le bouton rend la colonne de droite plus haute : le titre reste groupé, centré
        header.setAlignment(title_box, Qt.AlignmentFlag.AlignVCenter)
        header.addStretch()
        header.addLayout(clock_box)

        self.chat = ChatTab()
        # Fenêtres de paramètres, créées à la première ouverture
        self.parameter_dialogs = {}

        # Menu latéral : environ un tiers de la largeur, les onglets le reste
        self.side_menu = QFrame()
        self.side_menu.setObjectName("sideMenu")
        self.menu_title = QLabel("Menu")

        # Bloc « SYSTEME » : quatre cadrans dessinés, en grille 2×2
        self.system_box = SystemPanel("SYSTEME")

        # Bloc « STATUT » : durée de session, modèle, mode et voix
        self.session_start = time.monotonic()
        self.status_box = StatusPanel("STATUT", ["Durée de session", "Modèle", "Mode", "Voix"])

        # Bloc « TÂCHES » : redessiné à chaque changement de la file, sans minuteur ;
        # la croix d'une tâche en attente ou en cours l'annule
        self.task_box = TaskPanel("TÂCHES")
        self.chat.tasks.changed.connect(
            lambda: self.task_box.show_tasks(self.chat.tasks.recent(TaskPanel.MAX_ROWS))
        )
        self.task_box.cancel_requested.connect(self.chat.tasks.cancel)

        menu_layout = QVBoxLayout(self.side_menu)
        menu_layout.addWidget(self.menu_title)
        menu_layout.addWidget(self.system_box)
        menu_layout.addWidget(self.status_box)
        menu_layout.addWidget(self.task_box)
        menu_layout.addStretch()

        # Colonne centrale : icosaèdre et état d'Alia, puis la bulle de chat
        self.home = HomePanel()

        # Bulle de chat : messages, cases, saisie et boutons ; environ un tiers de la hauteur
        # et 80 % de la largeur de la colonne
        self.chat_bubble = QFrame()
        self.chat_bubble.setObjectName("chatBubble")
        QVBoxLayout(self.chat_bubble).addWidget(self.chat)
        bubble_row = QHBoxLayout()
        bubble_row.addStretch(1)
        bubble_row.addWidget(self.chat_bubble, 8)
        bubble_row.addStretch(1)

        center = QVBoxLayout()
        center.addWidget(self.home, 2)
        center.addLayout(bubble_row, 1)

        # Colonne droite : cadre de même style et de même largeur que le menu,
        # avec les projets et les discussions (création, suppression, déplacement)
        self.right_panel = QFrame()
        self.right_panel.setObjectName("rightPanel")
        right_layout = QVBoxLayout(self.right_panel)
        right_layout.addWidget(self.chat.discussion_panel)
        right_layout.addStretch()

        body = QHBoxLayout()
        body.addWidget(self.side_menu, 1)
        body.addLayout(center, 2)
        body.addWidget(self.right_panel, 1)

        layout = QVBoxLayout(self)
        layout.addLayout(header)
        layout.addLayout(body)

        self.style_header()

        self.update_clock()
        self.clock_timer = QTimer(self)
        self.clock_timer.timeout.connect(self.update_clock)
        self.clock_timer.start(1000)

        # Indicateurs système : le GPU est lu en arrière-plan pour ne pas figer l'interface
        self.gpu_value = "--"
        self.gpu_temp = "--"
        self.gpu_busy = False
        # Température CPU : lue dans LibreHardwareMonitor, en arrière-plan aussi
        self.cpu_temp = "--"
        self.cpu_temp_busy = False
        self.cpu_temp_read_at = 0.0
        self.update_system_stats()
        self.stats_timer = QTimer(self)
        self.stats_timer.timeout.connect(self.update_system_stats)
        self.stats_timer.start(1000)

        # Météo réelle : au démarrage puis toutes les 30 minutes, en arrière-plan
        self.weather_worker = None
        self.refresh_weather()
        self.weather_timer = QTimer(self)
        self.weather_timer.timeout.connect(self.refresh_weather)
        self.weather_timer.start(METEO_REFRESH_MS)

        # Statut : modèle, mode et voix au démarrage (puis à chaque enregistrement des réglages),
        # durée de session chaque seconde
        self.update_status_info()
        self.update_session_time()
        self.session_timer = QTimer(self)
        self.session_timer.timeout.connect(self.update_session_time)
        self.session_timer.start(1000)

        # Accueil : l'état d'Alia, relu dix fois par seconde
        self.update_home()
        self.home_timer = QTimer(self)
        self.home_timer.timeout.connect(self.update_home)
        self.home_timer.start(100)

        # Charge le modèle de reconnaissance pendant que l'interface s'affiche
        self.preloader = PreloadWorker()
        self.preloader.start()

    def style_header(self):
        """Applique les couleurs et la taille du thème à l'en-tête."""
        # Fond transparent : sinon le halo lumineux entoure le rectangle de l'étiquette
        self.title_label.setStyleSheet(
            f"background: transparent; color: {THEME['user']}; "
            f"font-size: {FONT_SIZE + 9}px; font-weight: bold;"
        )
        self.glow.setColor(QColor(THEME["user"]))
        # « MARK I · » : petites majuscules espacées (l'espacement passe par la police,
        # la feuille de style Qt ne sait pas le faire)
        self.mark_label.setStyleSheet(
            f"color: {THEME['user']}; font-size: {FONT_SIZE - 3}px; font-weight: bold;"
        )
        mark_font = self.mark_label.font()
        mark_font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 3)
        self.mark_label.setFont(mark_font)
        # Sous-titre : même teinte que l'accent, mais désaturée et éclaircie
        accent = QColor(THEME["user"])
        pale = QColor.fromHslF(max(0.0, accent.hslHueF()), 0.45, 0.75)
        self.subtitle.setStyleSheet(f"color: {pale.name()}; font-size: {FONT_SIZE - 2}px;")
        self.logo.update()
        # Menu de gauche et cadre de droite : même style
        for frame in (self.side_menu, self.right_panel):
            frame.setStyleSheet(
                f"QFrame#{frame.objectName()} {{ background-color: {THEME['card']};"
                f" border: 1px solid {THEME['alia']}; border-radius: 6px; }}"
            )
        self.chat_bubble.setStyleSheet(
            f"QFrame#chatBubble {{ background-color: {THEME['card']};"
            f" border: 1px solid {THEME['user']}; border-radius: 16px; }}"
        )
        self.menu_title.setStyleSheet(
            f"background: transparent; color: {THEME['user']};"
            f" font-size: {FONT_SIZE + 3}px; font-weight: bold;"
        )
        self.weather_label.setStyleSheet(
            f"background: transparent; color: {THEME['text']}; font-size: {FONT_SIZE - 1}px;"
        )
        self.system_box.apply_theme()
        self.status_box.apply_theme()
        self.task_box.apply_theme()
        self.home.apply_theme()
        self.clock_label.setStyleSheet(
            f"background: transparent; color: {THEME['user']};"
            f" font-size: {FONT_SIZE + 7}px; font-weight: bold;"
        )
        self.date_label.setStyleSheet(
            f"background: transparent; color: {THEME['user']}; font-size: {FONT_SIZE - 1}px;"
        )

    def open_settings(self):
        """Ouvre le menu des paramètres à gauche de l'icône, sans la déplacer, pour rester dans la fenêtre."""
        btn = self.settings_btn
        menu_width = self.settings_menu.sizeHint().width()
        self.settings_menu.popup(btn.mapToGlobal(QPoint(-menu_width, 0)))

    def open_parameters(self, dialog_class):
        """Affiche une fenêtre de paramètres (ou la ramène devant si elle est déjà ouverte)."""
        dialog = self.parameter_dialogs.get(dialog_class)
        if dialog is None:
            dialog = dialog_class(self)
            dialog.applied.connect(self.apply_theme)
            self.parameter_dialogs[dialog_class] = dialog
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()

    def update_home(self):
        """Déduit l'état d'Alia de l'onglet Chat et met à jour l'accueil (sans rien y changer)."""
        chat = self.chat
        if chat.speaking:
            state = "PAROLE"
        elif chat.worker is not None or chat.transcriber is not None or chat.extracting:
            state = "RÉFLEXION"
        elif chat.listener is not None:
            state = "ÉCOUTE"
        else:
            state = "VEILLE"
        self.home.set_state(state)

    def update_clock(self):
        """Met à jour l'heure et la date affichées dans l'en-tête."""
        now = datetime.now()
        self.clock_label.setText(now.strftime("%H:%M:%S"))
        self.date_label.setText(
            f"{self.DAYS[now.weekday()]} {now.day} {self.MONTHS[now.month - 1]} {now.year}"
        )

    def update_system_stats(self):
        """Met à jour les indicateurs processeur, mémoire et GPU du menu."""
        gauges = self.system_box.gauges
        gauges["CPU"].set_value(psutil.cpu_percent())
        gauges["MEMOIRE"].set_value(psutil.virtual_memory().percent)
        gauges["GPU"].set_value(self.gpu_value)
        self.system_box.set_temperature("GPU", self.gpu_temp)
        self.system_box.set_temperature("CPU", self.cpu_temp)
        if not self.gpu_busy:
            self.gpu_busy = True
            threading.Thread(target=self.read_gpu_usage, daemon=True).start()
        # Lecture un peu plus espacée que le GPU
        now = time.monotonic()
        if not self.cpu_temp_busy and now - self.cpu_temp_read_at >= CPU_TEMP_REFRESH_SECONDS:
            self.cpu_temp_busy = True
            self.cpu_temp_read_at = now
            threading.Thread(target=self.read_cpu_temperature, daemon=True).start()

    def read_gpu_usage(self):
        """Lit l'utilisation et la température du GPU avec nvidia-smi (« N/A » si la commande échoue)."""
        try:
            out = subprocess.run(
                ["nvidia-smi", "--query-gpu=utilization.gpu,temperature.gpu",
                 "--format=csv,noheader,nounits"],
                capture_output=True, text=True, timeout=5, check=True,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            ).stdout
            usage, temperature = out.splitlines()[0].split(",")[:2]
            self.gpu_value = int(usage.strip())
            self.gpu_temp = int(temperature.strip())
        except (OSError, subprocess.SubprocessError, ValueError, IndexError):
            self.gpu_value = "N/A"
            self.gpu_temp = "N/A"
        finally:
            self.gpu_busy = False

    def read_cpu_temperature(self):
        """Lit la température du processeur sur le serveur web de LibreHardwareMonitor.

        LibreHardwareMonitor doit tourner, lancé en administrateur, avec son serveur web
        activé (Options > Remote Web Server > Run). « N/A » s'il ne répond pas.
        """
        try:
            response = requests.get(LHM_DATA_URL, timeout=3)
            response.raise_for_status()
            temperature = lhm_cpu_temperature(response.json())
            self.cpu_temp = temperature if temperature is not None else "N/A"
        except (requests.RequestException, ValueError):
            self.cpu_temp = "N/A"
        finally:
            self.cpu_temp_busy = False

    def refresh_weather(self):
        """Lance la récupération de la météo, sauf si une récupération est déjà en cours."""
        if self.weather_worker is not None:
            return
        self.weather_worker = WeatherWorker()
        self.weather_worker.finished.connect(self.on_weather_finished)
        self.weather_worker.start()

    def on_weather_finished(self):
        self.weather_label.setText(self.weather_worker.text)
        self.weather_worker = None

    def resizeEvent(self, event):
        """Bloc « SYSTEME » sur toute la largeur du menu, à la hauteur juste nécessaire."""
        super().resizeEvent(event)
        margins = self.side_menu.layout().contentsMargins()
        width = self.side_menu.width() - margins.left() - margins.right()
        self.system_box.setFixedHeight(self.system_box.height_for(width))

    def update_session_time(self):
        """Durée écoulée depuis le lancement d'Alia, au format HH:mm:ss."""
        elapsed = int(time.monotonic() - self.session_start)
        hours, rest = divmod(elapsed, 3600)
        minutes, seconds = divmod(rest, 60)
        self.status_box.set_value("Durée de session", f"{hours:02d}:{minutes:02d}:{seconds:02d}")

    def update_status_info(self):
        """Modèle Ollama, mode (et fournisseur en Cloud) et voix Piper, lus dans les réglages."""
        _, model = load_settings_file()
        self.status_box.set_value("Modèle", model)
        mode = load_cloud_settings()[0]
        if mode == "cloud":
            provider = load_settings_data().get("cloud_fournisseur")
            text = "Cloud"
            if provider in CLOUD_PROVIDERS:
                text += f" · {CLOUD_PROVIDERS[provider]['label']}"
        else:
            text = "Local"
        self.status_box.set_value("Mode", text)
        voice = os.path.splitext(os.path.basename(PIPER_VOICE))[0]
        self.status_box.set_value("Voix", voice)

    def apply_theme(self):
        """Applique le thème choisi à toute l'application, sans redémarrer."""
        QApplication.instance().setStyleSheet(build_app_style())
        self.style_header()
        self.update_status_info()
        self.chat.render()


def web_reply(history):
    """Réponse d'Alia pour la page web : même modèle Ollama et même consigne, sans outils."""
    url, model = load_settings_file()
    system_parts = [BASE_STYLE_RULE]
    if user_name_rule():
        system_parts.append(user_name_rule())
    facts = format_facts()
    if facts:
        system_parts.append(facts + "\n\n" + MEMORY_RULE)
    messages = [{"role": "system", "content": "\n\n".join(system_parts)}] + history
    response = requests.post(
        f"{url.rstrip('/')}/api/chat",
        json={"model": model, "messages": messages, "stream": False},
        timeout=120,
    )
    response.raise_for_status()
    return response.json().get("message", {}).get("content", "").strip()


if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setWindowIcon(QIcon(ICON_PATH))
    theme_name, font_size = load_theme_prefs()
    set_theme(theme_name, font_size)
    app.setStyleSheet(build_app_style())
    window = AliaWindow()
    window.show()
    # Serveur web en arrière-plan (adresse Tailscale, port 2020) : n'empêche pas l'interface
    threading.Thread(target=run_web_server, args=(SETTINGS_PATH, web_reply), daemon=True).start()
    sys.exit(app.exec())