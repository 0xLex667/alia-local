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
    QInputDialog, QMenu, QSlider, QGridLayout, QSizePolicy,
)
from PyQt6.QtCore import QObject, QThread, pyqtSignal, Qt, QTimer, QPointF, QRectF
from PyQt6.QtGui import QColor, QIcon, QPainter, QPen, QFont, QPolygonF, QRadialGradient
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

DEFAULT_URL = "http://localhost:11434"
DEFAULT_MODEL = "qwen3.5:4b"

# Fournisseurs du mode Cloud : adresse du service et modèle proposé par défaut.
# À VÉRIFIER sur la documentation officielle de chaque service avant d'écrire les appels :
# les adresses et surtout les noms de modèles changent régulièrement.
CLOUD_PROVIDERS = {
    "claude": {
        "label": "Claude",
        "url": "https://api.anthropic.com/v1/messages",
        "model": "claude-opus-5-5",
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

# Voix : reconnaissance locale (faster-whisper)
WHISPER_MODEL = "small"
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


# Lus une fois au démarrage : un changement dans settings.json demande de relancer Alia
PIPER_EXE, PIPER_VOICE = load_piper_paths()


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

    def run(self):
        try:
            os.makedirs(self.folder, exist_ok=True)
            # acceptEdits : Claude Code peut créer et modifier des fichiers, pas lancer de commandes
            result = subprocess.run(
                ["claude", "-p", "--permission-mode", "acceptEdits", self.consigne],
                cwd=self.folder, stdin=subprocess.DEVNULL,
                capture_output=True, text=True, encoding="utf-8", errors="replace",
                timeout=CLAUDE_TIMEOUT_SECONDS,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            output = (result.stdout or "").strip()
            if result.returncode != 0:
                details = (result.stderr or "").strip() or output
                output = f"Claude Code s'est arrêté avec une erreur (code {result.returncode}).\n{details}"
            self.output = output or "Claude Code n'a rien renvoyé."
            self.success = result.returncode == 0
        except FileNotFoundError:
            self.output = "Claude Code introuvable : vérifie que la commande claude est installée."
        except subprocess.TimeoutExpired:
            self.output = "Claude Code n'a pas terminé en cinq minutes : il a été arrêté."
        except OSError as e:
            self.output = f"Impossible de lancer Claude Code : {e}"


class TaskQueue(QObject):
    """File de tâches en mémoire : une seule tâche à la fois, dans l'ordre d'arrivée.

    Rien n'est enregistré dans un fichier : la liste disparaît à la fermeture d'Alia.
    Le signal changed est émis à chaque ajout et à chaque changement d'état.
    """

    changed = pyqtSignal()

    WAITING, RUNNING, DONE, FAILED = "en attente", "en cours", "terminée", "échouée"
    MAX_KEPT = 50   # au-delà, les plus anciennes tâches finies sont oubliées

    def __init__(self, parent=None):
        super().__init__(parent)
        self.tasks = []         # {id, libelle, etat, debut}, dans l'ordre d'arrivée
        self._starters = {}     # id -> fonction qui lance le travail de la tâche
        self._next_id = 1
        self._current = None

    def add(self, label, start):
        """Ajoute une tâche et la lance dès que c'est son tour.

        start(done) lance le travail ; il doit appeler done(True) ou done(False) à la fin.
        """
        task = {"id": self._next_id, "libelle": label, "etat": self.WAITING, "debut": None}
        self._next_id += 1
        self.tasks.append(task)
        self._starters[task["id"]] = start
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

    def _finish(self, task, ok):
        if task is not self._current:
            return
        task["etat"] = self.DONE if ok else self.FAILED
        self._current = None
        self.changed.emit()
        self._run_next()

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
            samplerate=SAMPLE_RATE, channels=1, dtype="float32", callback=callback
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
            samplerate=SAMPLE_RATE, channels=1, dtype="float32", callback=self._callback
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
_WHISPER_LOCK = threading.Lock()


def get_whisper_model():
    """Charge le modèle de reconnaissance une seule fois, sur le processeur.

    Le processeur est utilisé pour ne pas prendre de place sur la carte graphique,
    qui fait tourner le modèle de langage. Le verrou évite un double chargement
    si le démarrage et la première transcription arrivent en même temps.
    """
    global _WHISPER_MODEL
    with _WHISPER_LOCK:
        if _WHISPER_MODEL is None:
            from faster_whisper import WhisperModel
            _WHISPER_MODEL = WhisperModel(WHISPER_MODEL, device="cpu", compute_type="int8")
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
            play_wav_until(wav_path, duration, lambda: self._stop_requested,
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
            "Clé Brave manquante. Ajoute-la dans l'onglet Réglages, puis enregistre."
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
        raise WebSearchError("Clé Brave refusée. Vérifie-la dans l'onglet Réglages.")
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

# Une fonction par service. Pas encore implémentées : aucune ne fait d'appel réseau.
# Pour Claude, l'appel devra passer par le SDK officiel (pip install anthropic).

def call_claude_api(api_key, model, messages):
    """Envoie la discussion à Claude (Anthropic). Pas encore implémenté."""
    return "Mode Cloud (Claude) non implémenté pour l'instant. Repasse en mode Local dans les Réglages."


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

            # Mode Cloud : la structure est prête, l'appel au serveur reste à écrire
            if self.mode == "cloud":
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

        layout = QVBoxLayout(self)
        layout.addLayout(project_row)
        layout.addLayout(conv_row)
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
        return self.tasks.add(label, lambda done: self.start_claude_project(folder, consigne, done))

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


class SettingsTab(QWidget):
    """Onglet de réglages : serveur, modèle, clé de recherche web, thème, taille du texte et volume de la voix."""

    theme_changed = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        url, model = load_settings_file()
        theme_name, font_size = load_theme_prefs()
        mode, provider, credentials = load_cloud_settings()

        self.mode_combo = QComboBox()
        self.mode_combo.addItem("Local", "local")
        self.mode_combo.addItem("Cloud", "cloud")
        self.mode_combo.setCurrentIndex(self.mode_combo.findData(mode))
        self.mode_combo.currentIndexChanged.connect(self.update_mode_rows)

        # Mode Cloud : choix du fournisseur, puis une clé API et un modèle par fournisseur
        self.provider_combo = QComboBox()
        for name, info in CLOUD_PROVIDERS.items():
            self.provider_combo.addItem(info["label"], name)
        self.provider_combo.setCurrentIndex(self.provider_combo.findData(provider))
        self.provider_combo.currentIndexChanged.connect(self.update_mode_rows)

        self.cloud_inputs = {}
        for name, info in CLOUD_PROVIDERS.items():
            api_key, model_name = credentials[name]
            key_input = QLineEdit(api_key)
            key_input.setEchoMode(QLineEdit.EchoMode.Password)
            key_input.setPlaceholderText(f"Clé API {info['label']}")
            model_input = QLineEdit(model_name)
            model_input.setPlaceholderText(info["model"])
            self.cloud_inputs[name] = (key_input, model_input)

        self.url_input = QLineEdit(url)

        self.model_combo = QComboBox()
        self.model_combo.setEditable(True)
        self.model_combo.addItem(model)
        self.model_combo.setCurrentText(model)

        self.refresh_btn = QPushButton("Rafraîchir la liste")
        self.refresh_btn.clicked.connect(self.refresh_models)

        self.key_input = QLineEdit(load_brave_key())
        self.key_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.key_input.setPlaceholderText("Clé API Brave Search")

        self.theme_combo = QComboBox()
        self.theme_combo.addItems(list(THEMES.keys()))
        self.theme_combo.setCurrentText(theme_name)

        self.size_combo = QComboBox()
        self.size_combo.addItems(list(FONT_SIZES.keys()))
        size_label = next(k for k, v in FONT_SIZES.items() if v == font_size)
        self.size_combo.setCurrentText(size_label)

        self.volume_slider = QSlider(Qt.Orientation.Horizontal)
        self.volume_slider.setRange(10, 100)
        self.volume_slider.setValue(load_voice_volume())
        self.volume_label = QLabel(f"{self.volume_slider.value()} %")
        self.volume_slider.valueChanged.connect(
            lambda v: self.volume_label.setText(f"{v} %")
        )
        volume_row = QHBoxLayout()
        volume_row.addWidget(self.volume_slider, 1)
        volume_row.addWidget(self.volume_label)

        self.status = QLabel("")

        save_btn = QPushButton("Enregistrer")
        save_btn.clicked.connect(self.save_settings)

        model_row = QHBoxLayout()
        model_row.addWidget(self.model_combo, 1)
        model_row.addWidget(self.refresh_btn)

        form = QFormLayout()
        form.addRow("Mode de fonctionnement :", self.mode_combo)
        form.addRow("Serveur API :", self.url_input)
        form.addRow("Modèle Ollama :", model_row)
        form.addRow("Fournisseur :", self.provider_combo)
        for name, (key_input, model_input) in self.cloud_inputs.items():
            label = CLOUD_PROVIDERS[name]["label"]
            form.addRow(f"Clé API {label} :", key_input)
            form.addRow(f"Modèle {label} :", model_input)
        form.addRow("Clé Brave :", self.key_input)
        form.addRow("Thème :", self.theme_combo)
        form.addRow("Taille du texte :", self.size_combo)
        form.addRow("Volume de la voix :", volume_row)

        # Autorisations mémorisées (« Toujours autoriser »), retirables une par une
        self.permissions_box = QWidget()
        self.permissions_layout = QVBoxLayout(self.permissions_box)
        self.permissions_layout.setContentsMargins(0, 0, 0, 0)
        form.addRow("Autorisations mémorisées :", self.permissions_box)
        self.refresh_permissions()

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(save_btn, alignment=Qt.AlignmentFlag.AlignRight)
        layout.addWidget(self.status)
        layout.addStretch()

        self.form = form
        self.local_rows = [self.url_input, model_row]
        self.update_mode_rows()

        self.refresh_models(silent=True)

    def showEvent(self, event):
        """À chaque ouverture de l'onglet, la liste reprend les autorisations ajoutées depuis le chat."""
        super().showEvent(event)
        self.refresh_permissions()

    def refresh_permissions(self):
        """Affiche une ligne par outil toujours autorisé, avec un bouton « Retirer »."""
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

    def update_mode_rows(self):
        """Mode Local : champs Ollama. Mode Cloud : le fournisseur, puis seulement ses champs."""
        cloud = self.mode_combo.currentData() == "cloud"
        for row in self.local_rows:
            self.form.setRowVisible(row, not cloud)
        self.form.setRowVisible(self.provider_combo, cloud)
        selected = self.provider_combo.currentData()
        for name, (key_input, model_input) in self.cloud_inputs.items():
            visible = cloud and name == selected
            self.form.setRowVisible(key_input, visible)
            self.form.setRowVisible(model_input, visible)

    def refresh_models(self, silent=False):
        """Demande à Ollama la liste des modèles installés et la affiche."""
        url = self.url_input.text().strip() or DEFAULT_URL
        current = self.model_combo.currentText().strip()
        try:
            names = fetch_installed_models(url)
        except Exception as e:
            if not silent:
                self.status.setText(f"Liste indisponible : {e}")
            return

        self.model_combo.blockSignals(True)
        self.model_combo.clear()
        self.model_combo.addItems(names)
        if current:
            self.model_combo.setCurrentText(current)
        self.model_combo.blockSignals(False)
        if not silent:
            self.status.setText(f"{len(names)} modèle(s) trouvé(s).")

    def save_settings(self):
        url = self.url_input.text().strip()
        model = self.model_combo.currentText().strip()
        key = self.key_input.text().strip()
        theme = self.theme_combo.currentText()
        font_size = FONT_SIZES[self.size_combo.currentText()]
        if not url or not model:
            self.status.setText("Remplis l'adresse du serveur et le nom du modèle.")
            return
        try:
            save_settings_file(url, model, key, theme, font_size)
            save_voice_volume(self.volume_slider.value())
            save_cloud_settings(
                self.mode_combo.currentData(),
                self.provider_combo.currentData(),
                {name: (key_input.text().strip(), model_input.text().strip())
                 for name, (key_input, model_input) in self.cloud_inputs.items()},
            )
        except OSError as e:
            QMessageBox.warning(self, "Erreur", f"Sauvegarde impossible : {e}")
            return
        set_theme(theme, font_size)
        self.status.setText("Paramètres enregistrés. Effectifs au prochain message.")
        self.theme_changed.emit()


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
    # Triangle : GPU en haut à gauche, CPU en haut à droite, MEMOIRE en bas au milieu.
    # Grille de 4 colonnes : chaque cadran principal en occupe 2, d'où la même taille pour les trois.
    LAYOUT = (("GPU", 0, 0), ("CPU", 0, 2), ("MEMOIRE", 1, 1))
    # Petits cadrans de température (0 à 100 °C), dans les coins libres du bas :
    # sous la moitié gauche du GPU et sous la moitié droite du CPU
    TEMP_LAYOUT = (("GPU", 1, 0), ("CPU", 1, 3))

    def __init__(self, title, parent=None):
        super().__init__(parent)
        self.title = title
        self.gauges = {}
        self.temps = {}     # petits cadrans de température sous GPU et CPU
        grid = QGridLayout(self)
        grid.setContentsMargins(10, self.TITLE_HEIGHT, 10, 10)
        for column in range(4):
            grid.setColumnStretch(column, 1)
        for name, row, column in self.LAYOUT:
            gauge = GaugeWidget(name)
            grid.addWidget(gauge, row, column, 1, 2)
            self.gauges[name] = gauge
        for name, row, column in self.TEMP_LAYOUT:
            temp = GaugeWidget("température", unit="°C", min_size=40)
            grid.addWidget(temp, row, column)
            self.temps[name] = temp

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
                item.widget().deleteLater()
        size = FONT_SIZE - 1
        if not self.tasks:
            empty = QLabel("Aucune tâche pour l'instant.")
            empty.setStyleSheet(f"background: transparent; color: {MUTED}; font-size: {size}px;")
            self.grid.addWidget(empty, 0, 0, 1, 2)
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


class AliaWindow(QWidget):
    """Fenêtre principale d'Alia."""

    DAYS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]
    MONTHS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet",
              "août", "septembre", "octobre", "novembre", "décembre"]

    def __init__(self):
        super().__init__()
        self.setWindowTitle("Alia")
        self.resize(960, 720)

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

        header = QHBoxLayout()
        header.setSpacing(12)
        header.addWidget(self.logo, 0, Qt.AlignmentFlag.AlignVCenter)
        header.addLayout(title_box)
        header.addStretch()
        header.addLayout(clock_box)

        self.chat = ChatTab()
        self.settings = SettingsTab()
        self.settings.theme_changed.connect(self.apply_theme)

        tabs = QTabWidget()
        tabs.addTab(self.chat, "Chat")
        tabs.addTab(self.settings, "Réglages")

        # Menu latéral : environ un tiers de la largeur, les onglets le reste
        self.side_menu = QFrame()
        self.side_menu.setObjectName("sideMenu")
        self.menu_title = QLabel("Menu")

        # Bloc « SYSTEME » : quatre cadrans dessinés, en grille 2×2
        self.system_box = SystemPanel("SYSTEME")

        # Bloc « STATUT » : durée de session, modèle, mode et voix
        self.session_start = time.monotonic()
        self.status_box = StatusPanel("STATUT", ["Durée de session", "Modèle", "Mode", "Voix"])

        # Bloc « TÂCHES » : redessiné à chaque changement de la file, sans minuteur
        self.task_box = TaskPanel("TÂCHES")
        self.chat.tasks.changed.connect(
            lambda: self.task_box.show_tasks(self.chat.tasks.recent(TaskPanel.MAX_ROWS))
        )

        menu_layout = QVBoxLayout(self.side_menu)
        menu_layout.addWidget(self.menu_title)
        menu_layout.addWidget(self.system_box)
        menu_layout.addWidget(self.status_box)
        menu_layout.addWidget(self.task_box)
        menu_layout.addStretch()

        body = QHBoxLayout()
        body.addWidget(self.side_menu, 1)
        body.addWidget(tabs, 2)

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
        self.side_menu.setStyleSheet(
            f"QFrame#sideMenu {{ background-color: {THEME['card']};"
            f" border: 1px solid {THEME['alia']}; border-radius: 6px; }}"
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
        self.clock_label.setStyleSheet(
            f"background: transparent; color: {THEME['user']};"
            f" font-size: {FONT_SIZE + 7}px; font-weight: bold;"
        )
        self.date_label.setStyleSheet(
            f"background: transparent; color: {THEME['user']}; font-size: {FONT_SIZE - 1}px;"
        )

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
        self.system_box.set_temperature("CPU", "N/A")
        if not self.gpu_busy:
            self.gpu_busy = True
            threading.Thread(target=self.read_gpu_usage, daemon=True).start()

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
        """Garde le bloc « SYSTEME » carré quand la largeur du menu change."""
        super().resizeEvent(event)
        self.system_box.setFixedHeight(self.system_box.width())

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