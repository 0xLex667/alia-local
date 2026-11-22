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
from PyQt6.QtWidgets import (
    QApplication, QWidget, QVBoxLayout, QHBoxLayout, QFormLayout,
    QLabel, QLineEdit, QPushButton, QTabWidget, QMessageBox,
    QComboBox, QFrame, QScrollArea, QGraphicsDropShadowEffect, QCheckBox,
    QInputDialog, QMenu, QSlider,
)
from PyQt6.QtCore import QThread, pyqtSignal, Qt, QTimer
from PyQt6.QtGui import QColor, QIcon
from memoire import save_fact, forget_fact, format_facts

if getattr(sys, "frozen", False):
    BASE_DIR = os.path.dirname(sys.executable)  # dossier de Alia.exe
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ICON_PATH = os.path.join(BASE_DIR, "alia.ico")

DEFAULT_URL = "http://localhost:11434"
DEFAULT_MODEL = "qwen3.5:4b"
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

# Synthèse vocale : Piper
PIPER_EXE = r"E:\venv\Scripts\piper.exe"
PIPER_VOICE = r"E:\models\fr_FR-siwis-medium.onnx"
DEFAULT_VOICE_VOLUME = 50       # en pourcentage, entre 10 et 100
VOICE_REPLY_RULE = (
    "Tu es en conversation vocale : ta réponse sera lue à voix haute. "
    "Réponds en deux ou trois phrases maximum, sans liste, sans Markdown "
    "et sans code."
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
]

# --- Thèmes ---
THEMES = {
    "Cyan (défaut)": {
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
DEFAULT_THEME = "Cyan (défaut)"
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
    border: 2px solid {t['user']};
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
    try:
        # Liste d'arguments, sans shell : seul le programme de la liste est lancé
        subprocess.Popen([program])
    except OSError as e:
        return f"Impossible d'ouvrir {label} : {e}"
    return f"{label} a été ouvert."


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


def press_media_key(vk_code):
    """Envoie une touche multimédia à Windows (volume)."""
    import ctypes

    key_up = 0x0002
    ctypes.windll.user32.keybd_event(vk_code, 0, 0, 0)
    ctypes.windll.user32.keybd_event(vk_code, 0, key_up, 0)


def change_volume(action):
    """Monte, baisse ou coupe le volume de Windows. Renvoie un message pour le modèle."""
    if sys.platform != "win32":
        return "Le réglage du volume n'est disponible que sous Windows."
    VK_VOLUME_MUTE, VK_VOLUME_DOWN, VK_VOLUME_UP = 0xAD, 0xAE, 0xAF
    try:
        if action == "monter":
            for _ in range(5):          # environ 2 % par appui
                press_media_key(VK_VOLUME_UP)
            return "Volume augmenté."
        if action == "baisser":
            for _ in range(5):
                press_media_key(VK_VOLUME_DOWN)
            return "Volume baissé."
        if action == "couper":
            press_media_key(VK_VOLUME_MUTE)
            return "Son coupé ou rétabli."
    except Exception as e:
        return f"Impossible de régler le volume : {e}"
    return "Action de volume inconnue."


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


def stop_speaking():
    """Arrête la lecture en cours, si elle existe."""
    try:
        import winsound
        winsound.PlaySound(None, winsound.SND_PURGE)
    except Exception:
        pass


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
                "Piper ou la voix introuvable. Vérifie PIPER_EXE et PIPER_VOICE dans main.py."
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
            import winsound

            duration = wav_duration(wav_path)
            self.playback_started.emit()
            # Lecture asynchrone : le thread reste libre de surveiller l'arrêt
            winsound.PlaySound(wav_path, winsound.SND_FILENAME | winsound.SND_ASYNC)
            end = time.monotonic() + duration
            while time.monotonic() < end and not self._stop_requested:
                time.sleep(0.05)
            # Coupe le son si la lecture continue encore (arrêt demandé)
            winsound.PlaySound(None, winsound.SND_PURGE)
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
            Qt.TextFormat.MarkdownText if kind == "alia" else Qt.TextFormat.PlainText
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
        system_parts = []
        if facts:
            instruction = (
                "Quand l'utilisateur te demande ce que tu sais de lui, "
                "réponds directement avec ces informations, sans hésiter."
            )
            system_parts.append(facts + "\n\n" + instruction)
        if self.conversation_active:
            system_parts.append(VOICE_REPLY_RULE)
        if system_parts:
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

    def ask_permission(self, label, action_text):
        """Demande ta confirmation avant une action qui ouvre quelque chose."""
        answer = QMessageBox.question(
            self, "Autoriser Alia",
            f"Alia veut {action_text} « {label} ». Autoriser ?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        return answer == QMessageBox.StandardButton.Yes

    def confirm_and_open_app(self, key):
        if key not in TOOL_APPS:
            return "Application non autorisée, aucune action effectuée."
        label, _ = TOOL_APPS[key]
        if not self.ask_permission(label, "ouvrir"):
            return f"L'utilisateur a refusé d'ouvrir {label}."
        return open_allowed_application(key)

    def confirm_and_open_site(self, key):
        if key not in TOOL_SITES:
            return "Site non autorisé, aucune action effectuée."
        label, _ = TOOL_SITES[key]
        if not self.ask_permission(label, "ouvrir le site"):
            return f"L'utilisateur a refusé d'ouvrir {label}."
        return open_allowed_site(key)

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
        form.addRow("Serveur API :", self.url_input)
        form.addRow("Modèle Ollama :", model_row)
        form.addRow("Clé Brave :", self.key_input)
        form.addRow("Thème :", self.theme_combo)
        form.addRow("Taille du texte :", self.size_combo)
        form.addRow("Volume de la voix :", volume_row)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(save_btn, alignment=Qt.AlignmentFlag.AlignRight)
        layout.addWidget(self.status)
        layout.addStretch()

        self.refresh_models(silent=True)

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
        except OSError as e:
            QMessageBox.warning(self, "Erreur", f"Sauvegarde impossible : {e}")
            return
        set_theme(theme, font_size)
        self.status.setText("Paramètres enregistrés. Effectifs au prochain message.")
        self.theme_changed.emit()


class AliaWindow(QWidget):
    """Fenêtre principale d'Alia."""

    def __init__(self):
        super().__init__()
        self.setWindowTitle("Alia")
        self.resize(640, 720)

        self.title_label = QLabel("A.L.I.A.")
        self.title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.glow = QGraphicsDropShadowEffect()
        self.glow.setOffset(0, 0)
        self.glow.setBlurRadius(24)
        self.title_label.setGraphicsEffect(self.glow)

        self.subtitle = QLabel("Assistant Local Intelligent Autonome")
        self.subtitle.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.chat = ChatTab()
        self.settings = SettingsTab()
        self.settings.theme_changed.connect(self.apply_theme)

        tabs = QTabWidget()
        tabs.addTab(self.chat, "Chat")
        tabs.addTab(self.settings, "Réglages")

        layout = QVBoxLayout(self)
        layout.addWidget(self.title_label)
        layout.addWidget(self.subtitle)
        layout.addWidget(tabs)

        self.style_header()

        # Charge le modèle de reconnaissance pendant que l'interface s'affiche
        self.preloader = PreloadWorker()
        self.preloader.start()

    def style_header(self):
        """Applique les couleurs et la taille du thème à l'en-tête."""
        self.title_label.setStyleSheet(
            f"color: {THEME['user']}; font-size: {FONT_SIZE + 9}px; font-weight: bold;"
        )
        self.glow.setColor(QColor(THEME["user"]))
        self.subtitle.setStyleSheet(f"color: {MUTED}; font-size: {FONT_SIZE - 2}px;")

    def apply_theme(self):
        """Applique le thème choisi à toute l'application, sans redémarrer."""
        QApplication.instance().setStyleSheet(build_app_style())
        self.style_header()
        self.chat.render()


if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setWindowIcon(QIcon(ICON_PATH))
    theme_name, font_size = load_theme_prefs()
    set_theme(theme_name, font_size)
    app.setStyleSheet(build_app_style())
    window = AliaWindow()
    window.show()
    sys.exit(app.exec())