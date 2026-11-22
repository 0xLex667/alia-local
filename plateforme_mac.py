"""Fonctions propres à macOS utilisées par Alia.

Mêmes noms et mêmes signatures que plateforme_windows.py : lecture audio avec afplay,
volume avec osascript, ouverture de TextEdit et Calculator, arrêt de lecture avec
pkill afplay. Aucune commande ne passe par un shell.
"""

import subprocess
import sys
import time

# Programmes Windows de la liste autorisée (TOOL_APPS dans main.py) -> applications macOS.
# Un programme absent de cette table n'est jamais lancé.
MAC_APPS = {
    "notepad.exe": "TextEdit",
    "calc.exe": "Calculator",
}

# Codes des touches multimédia Windows -> commande AppleScript équivalente
_VOLUME_SCRIPTS = {
    0xAF: "set volume output volume ((output volume of (get volume settings)) + 2)",
    0xAE: "set volume output volume ((output volume of (get volume settings)) - 2)",
    0xAD: "set volume output muted (not (output muted of (get volume settings)))",
}


def _osascript(script):
    """Exécute une commande AppleScript ; lève une exception si elle échoue."""
    subprocess.run(["osascript", "-e", script], check=True,
                   capture_output=True, timeout=5)


def launch_application(label, program):
    """Ouvre l'équivalent macOS d'un programme de la liste autorisée. Renvoie un message pour le modèle."""
    app = MAC_APPS.get(program)
    if app is None:
        return f"Impossible d'ouvrir {label} : aucune application macOS équivalente."
    try:
        # Liste d'arguments, sans shell : seule l'application de la table est ouverte
        subprocess.Popen(["open", "-a", app])
    except OSError as e:
        return f"Impossible d'ouvrir {label} : {e}"
    return f"{label} a été ouvert."


def press_media_key(vk_code):
    """Équivalent d'une touche multimédia de volume (environ 2 %), avec osascript."""
    script = _VOLUME_SCRIPTS.get(vk_code)
    if script is None:
        raise ValueError(f"Touche multimédia inconnue : {vk_code:#x}")
    _osascript(script)


def change_volume(action):
    """Monte, baisse ou coupe le volume de macOS. Renvoie un message pour le modèle."""
    if sys.platform != "darwin":
        return "Le réglage du volume n'est disponible que sous macOS."
    try:
        # Un seul appel à osascript : environ 10 %, comme cinq appuis sous Windows
        if action == "monter":
            _osascript("set volume output volume ((output volume of (get volume settings)) + 10)")
            return "Volume augmenté."
        if action == "baisser":
            _osascript("set volume output volume ((output volume of (get volume settings)) - 10)")
            return "Volume baissé."
        if action == "couper":
            press_media_key(0xAD)
            return "Son coupé ou rétabli."
    except Exception as e:
        return f"Impossible de régler le volume : {e}"
    return "Action de volume inconnue."


def stop_speaking():
    """Arrête la lecture en cours, si elle existe (pkill afplay)."""
    try:
        subprocess.run(["pkill", "afplay"], capture_output=True, timeout=5)
    except Exception:
        pass


def play_wav_until(path, duration, should_stop, on_start=None):
    """Lit un fichier WAV avec afplay, jusqu'à sa fin ou jusqu'à ce que should_stop() soit vrai.

    on_start() est appelé juste avant le début de la lecture. Lève RuntimeError si
    afplay est introuvable ou si la lecture échoue.
    """
    if on_start is not None:
        on_start()
    try:
        player = subprocess.Popen(["afplay", path],
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError as e:
        raise RuntimeError(f"afplay introuvable : {e}")
    end = time.monotonic() + duration
    while time.monotonic() < end and not should_stop() and player.poll() is None:
        time.sleep(0.05)
    # Coupe le son si la lecture continue encore (arrêt demandé)
    if player.poll() is None:
        player.terminate()
        try:
            player.wait(timeout=2)
        except subprocess.TimeoutExpired:
            player.kill()
