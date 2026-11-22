"""Fonctions propres à Windows utilisées par Alia.

Lecture audio (winsound), volume (touches multimédia), lancement des applications
et arrêt de la lecture. winsound et ctypes ne sont importés qu'au moment de l'appel :
ce module peut donc être importé sur n'importe quel système, et chaque fonction se
comporte hors de Windows exactement comme avant son déplacement.
"""

import subprocess
import sys
import time


def launch_application(label, program):
    """Lance un programme de la liste autorisée. Renvoie un message pour le modèle."""
    try:
        # Liste d'arguments, sans shell : seul le programme de la liste est lancé
        subprocess.Popen([program])
    except OSError as e:
        return f"Impossible d'ouvrir {label} : {e}"
    return f"{label} a été ouvert."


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


def stop_speaking():
    """Arrête la lecture en cours, si elle existe."""
    try:
        import winsound
        winsound.PlaySound(None, winsound.SND_PURGE)
    except Exception:
        pass


def play_wav_until(path, duration, should_stop, on_start=None):
    """Lit un fichier WAV sans bloquer le son, jusqu'à sa fin ou jusqu'à ce que should_stop() soit vrai.

    on_start() est appelé juste avant le début de la lecture. Lève ImportError hors de
    Windows (winsound absent) et RuntimeError si la lecture échoue.
    """
    import winsound

    if on_start is not None:
        on_start()
    # Lecture asynchrone : l'appelant reste libre de demander l'arrêt
    winsound.PlaySound(path, winsound.SND_FILENAME | winsound.SND_ASYNC)
    end = time.monotonic() + duration
    while time.monotonic() < end and not should_stop():
        time.sleep(0.05)
    # Coupe le son si la lecture continue encore (arrêt demandé)
    winsound.PlaySound(None, winsound.SND_PURGE)
