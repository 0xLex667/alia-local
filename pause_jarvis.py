import subprocess
import time
from datetime import datetime

import psutil

# --- Configuration ---------------------------------------------------
CHECK_INTERVAL = 5  # secondes entre deux vérifications
MODEL = "qwen3.5:4b"  # modèle à décharger

# Noms des exécutables de jeux à surveiller (en minuscules).
# Ajoute ici les jeux auxquels tu joues.
# NE PAS mettre steam.exe ni epicgameslauncher.exe : ils tournent
# déjà en permanence et déclencheraient la pause en boucle.
GAME_EXECUTABLES = {
    "cs2.exe",
    # "mon_jeu.exe",
}
# ---------------------------------------------------------------------


def log(message):
    print(f"[{datetime.now():%H:%M:%S}] {message}", flush=True)


def running_games():
    """Retourne l'ensemble des jeux de la liste qui tournent en ce moment."""
    found = set()
    for proc in psutil.process_iter(["name"]):
        try:
            name = (proc.info["name"] or "").lower()
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
        if name in GAME_EXECUTABLES:
            found.add(name)
    return found


def stop_model():
    """Décharge le modèle de la mémoire vidéo avec 'ollama stop'."""
    try:
        result = subprocess.run(
            ["ollama", "stop", MODEL],
            capture_output=True,
            text=True,
            timeout=30,
        )
    except FileNotFoundError:
        log("Erreur : la commande 'ollama' est introuvable dans le PATH.")
        return
    except subprocess.TimeoutExpired:
        log("Erreur : 'ollama stop' a mis trop de temps à répondre.")
        return

    if result.returncode == 0:
        log(f"Modèle {MODEL} déchargé, la carte graphique est libre.")
    else:
        log(f"Échec de 'ollama stop' : {result.stderr.strip()}")


def main():
    log("Surveillance démarrée.")
    log(f"Jeux surveillés : {', '.join(sorted(GAME_EXECUTABLES))}")
    already_handled = set()

    while True:
        current = running_games()

        # Jeux apparus depuis la dernière vérification
        new_games = current - already_handled
        if new_games:
            log(f"Jeu détecté : {', '.join(sorted(new_games))}")
            stop_model()

        # On oublie les jeux fermés pour pouvoir les redétecter
        already_handled = current
        time.sleep(CHECK_INTERVAL)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        log("Surveillance arrêtée.")