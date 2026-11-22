"""Serveur web minimal pour discuter avec Alia depuis un autre appareil, via Tailscale.

- Écoute uniquement sur l'adresse Tailscale du PC (100.64.0.0/10), port 2020 ;
  jamais sur 0.0.0.0 : sans adresse Tailscale, le serveur ne démarre pas.
- Mot de passe : un code de 6 à 10 chiffres, haché avec hashlib.scrypt et un sel
  aléatoire, enregistré sous web_mot_de_passe_hash dans settings.json (jamais en clair).
- Trois échecs de connexion bloquent l'accès pendant 10 minutes (compteur en mémoire).
- Discussion sans outils ; l'historique reste en mémoire, par session.

Module standard seulement (http.server) : aucune dépendance à ajouter.
"""

import base64
import hashlib
import hmac
import html
import ipaddress
import json
import os
import re
import secrets
import shutil
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs

WEB_PORT = 2020
PASSWORD_KEY = "web_mot_de_passe_hash"
CODE_PATTERN = re.compile(r"[0-9]{6,10}")     # chiffres ASCII seulement, 6 à 10
MAX_FAILURES = 3
LOCK_SECONDS = 10 * 60
MAX_BODY_BYTES = 20_000
MAX_MESSAGE_CHARS = 2000
MAX_HISTORY = 40                               # messages gardés par session
SCRYPT_N, SCRYPT_R, SCRYPT_P = 2 ** 15, 8, 1
SCRYPT_MAXMEM = 64 * 1024 * 1024
COOKIE_NAME = "alia_session"
TAILSCALE_NETWORK = ipaddress.ip_network("100.64.0.0/10")
TAILSCALE_COMMANDS = [
    "tailscale",
    r"C:\Program Files\Tailscale\tailscale.exe",
    "/Applications/Tailscale.app/Contents/MacOS/Tailscale",
]


# ----- Adresse Tailscale -----

def find_tailscale_ip():
    """Adresse IPv4 Tailscale du PC, ou None. Jamais une autre interface."""
    try:
        import psutil
        for name, addresses in psutil.net_if_addrs().items():
            if "tailscale" not in name.lower():
                continue
            for addr in addresses:
                try:
                    if ipaddress.ip_address(addr.address) in TAILSCALE_NETWORK:
                        return addr.address
                except ValueError:
                    continue
    except ImportError:
        pass
    # Sinon (macOS : interface utunN), on demande l'adresse à la commande tailscale
    for command in TAILSCALE_COMMANDS:
        program = shutil.which(command) or (command if os.path.isabs(command) else None)
        if not program or not os.path.exists(program):
            continue
        try:
            out = subprocess.run(
                [program, "ip", "-4"], capture_output=True, text=True, timeout=5,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            ).stdout
        except (OSError, subprocess.SubprocessError):
            continue
        for line in out.split():
            try:
                if ipaddress.ip_address(line.strip()) in TAILSCALE_NETWORK:
                    return line.strip()
            except ValueError:
                continue
    return None


# ----- Mot de passe -----

def hash_code(code):
    """« scrypt$n$r$p$sel$hachage » (hexadécimal), avec un sel aléatoire de 16 octets."""
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(code.encode("ascii"), salt=salt, n=SCRYPT_N, r=SCRYPT_R,
                            p=SCRYPT_P, maxmem=SCRYPT_MAXMEM)
    return f"scrypt${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}${salt.hex()}${digest.hex()}"


def check_code(code, stored):
    """Vrai si le code correspond au hachage enregistré (comparaison à temps constant)."""
    try:
        kind, n, r, p, salt, expected = stored.split("$")
        if kind != "scrypt":
            return False
        digest = hashlib.scrypt(code.encode("ascii"), salt=bytes.fromhex(salt), n=int(n),
                                r=int(r), p=int(p), maxmem=SCRYPT_MAXMEM)
    except (ValueError, UnicodeEncodeError):
        return False
    return hmac.compare_digest(digest.hex(), expected)


# ----- Réglages -----

def read_settings(path):
    """Contenu de settings.json ; lève ValueError si le fichier existe mais ne se lit pas."""
    if not os.path.exists(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError) as e:
        raise ValueError(f"settings.json est illisible ({e})")
    if not isinstance(data, dict):
        raise ValueError("settings.json ne contient pas un objet JSON")
    return data


def stored_hash(path):
    try:
        return str(read_settings(path).get(PASSWORD_KEY) or "").strip()
    except ValueError:
        return ""


def save_hash(path, value):
    """Enregistre le hachage sans toucher aux autres réglages ; refuse un fichier illisible."""
    data = read_settings(path)
    data[PASSWORD_KEY] = value
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=4)


# ----- État partagé (en mémoire seulement) -----

class WebState:
    def __init__(self, settings_path, reply_fn, host_ip):
        self.settings_path = settings_path
        self.reply_fn = reply_fn
        self.host_ip = host_ip
        self.lock = threading.Lock()
        self.failures = 0
        self.locked_until = 0.0
        self.sessions = {}      # jeton -> historique [{role, content}]

    def lock_remaining(self):
        """Secondes de blocage restantes ; à l'expiration, le compteur repart à zéro."""
        with self.lock:
            if self.locked_until and time.monotonic() >= self.locked_until:
                self.locked_until = 0.0
                self.failures = 0
            return max(0.0, self.locked_until - time.monotonic())

    def register_failure(self):
        with self.lock:
            self.failures += 1
            if self.failures >= MAX_FAILURES:
                self.locked_until = time.monotonic() + LOCK_SECONDS

    def new_session(self):
        token = secrets.token_urlsafe(32)
        with self.lock:
            self.failures = 0
            self.sessions[token] = []
        return token


# ----- Pages -----

STYLE = """
body{background:#050508;color:#e6faff;font:16px system-ui,sans-serif;margin:0;padding:16px}
main{max-width:640px;margin:auto}
h1{color:#00f3ff;font-size:22px}
.card{background:#0d0d14;border:1px solid #00f3ff;border-radius:8px;padding:16px;margin:12px 0}
input,button{font:inherit;padding:10px;border-radius:6px;border:1px solid #00f3ff;
background:#0d0d14;color:#e6faff;box-sizing:border-box}
input{width:100%;margin:6px 0}
button{background:#1a1a2e;color:#00f3ff;font-weight:bold;cursor:pointer}
.msg{padding:10px 12px;border-radius:10px;margin:8px 0;white-space:pre-wrap}
.user{background:#0b2a33;border:1px solid #00f3ff;margin-left:15%}
.alia{background:#0d0d14;border:1px solid #5a6b7a;margin-right:15%}
.err{color:#ff5577}.muted{color:#5a6b7a;font-size:14px}
form.inline{display:flex;gap:8px}form.inline input{flex:1;margin:0}
"""


# Compte à rebours de la page « Accès bloqué » : le serveur donne le temps restant au moment
# de l'envoi (data-reste, en secondes), le script en déduit l'heure de fin avec l'horloge du
# navigateur, puis recalcule l'affichage chaque seconde et recharge la page à zéro.
COUNTDOWN_SCRIPT = (
    "(function(){var e=document.getElementById('reste');"
    "var fin=Date.now()+Number(e.dataset.reste)*1000;"
    "function tick(){var s=Math.ceil((fin-Date.now())/1000);"
    "if(s<=0){location.replace('/');return;}"
    "e.textContent=Math.floor(s/60)+' min '+('0'+s%60).slice(-2)+' s';"
    "setTimeout(tick,1000);}tick();})();"
)
# Seul ce script précis est autorisé par la politique de sécurité (empreinte SHA-256).
COUNTDOWN_HASH = base64.b64encode(hashlib.sha256(COUNTDOWN_SCRIPT.encode("utf-8")).digest()).decode()


def page(body, refresh=None):
    meta = f'<meta http-equiv="refresh" content="{int(refresh)}">' if refresh else ""
    return (
        "<!doctype html><html lang='fr'><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width, initial-scale=1'>"
        f"{meta}<title>Alia</title><style>{STYLE}</style></head>"
        f"<body><main><h1>A.L.I.A.</h1>{body}</main></body></html>"
    )


def error_line(message):
    return f"<p class='err'>{html.escape(message)}</p>" if message else ""


def create_page(message=""):
    return page(
        "<div class='card'><h2>Créer un mot de passe</h2>"
        "<p class='muted'>Un code de 6 à 10 chiffres, sans aucun autre caractère.</p>"
        f"{error_line(message)}"
        "<form method='post' action='/creer'>"
        "<input name='code' type='password' inputmode='numeric' autocomplete='new-password' "
        "placeholder='Code' required>"
        "<input name='confirmation' type='password' inputmode='numeric' "
        "autocomplete='new-password' placeholder='Confirme le code' required>"
        "<button>Créer</button></form></div>"
    )


def login_page(state, message=""):
    remaining = state.lock_remaining()
    if remaining > 0:
        minutes, seconds = divmod(int(remaining + 0.999), 60)
        return page(
            "<div class='card'><h2>Accès bloqué</h2>"
            f"<p class='err'>Trop de tentatives. Réessaie dans <span id='reste' "
            f"data-reste='{remaining:.3f}'>{minutes} min {seconds:02d} s</span>.</p>"
            f"</div><script>{COUNTDOWN_SCRIPT}</script>",
            refresh=remaining + 1,      # secours sans JavaScript : un seul rechargement, à la fin
        )
    return page(
        "<div class='card'><h2>Connexion</h2>"
        f"{error_line(message)}"
        "<form method='post' action='/connexion'>"
        "<input name='code' type='password' inputmode='numeric' autocomplete='current-password' "
        "placeholder='Code' required autofocus>"
        "<button>Entrer</button></form></div>"
    )


def chat_page(history, message=""):
    items = []
    for m in history:
        css = "user" if m["role"] == "user" else "alia"
        items.append(f"<div class='msg {css}'>{html.escape(m['content'])}</div>")
    if not items:
        items.append("<p class='muted'>Écris un message à Alia.</p>")
    return page(
        "<div class='card'>" + "".join(items) + f"{error_line(message)}</div>"
        "<form class='inline' method='post' action='/envoyer'>"
        f"<input name='message' maxlength='{MAX_MESSAGE_CHARS}' placeholder='Ton message' "
        "required autofocus autocomplete='off'><button>Envoyer</button></form>"
        "<form method='post' action='/deconnexion'><p><button>Se déconnecter</button></p></form>"
    )


# ----- Requêtes -----

class Handler(BaseHTTPRequestHandler):
    state = None            # WebState, fixé au démarrage
    server_version = "Alia"
    sys_version = ""

    def log_message(self, format, *args):
        pass                # pas de console dans l'exécutable : on n'écrit rien

    # Protection contre le « DNS rebinding » : seuls l'adresse Tailscale et les noms
    # MagicDNS (nom court sans point, ou *.ts.net) sont acceptés comme hôte.
    def host_allowed(self):
        host = (self.headers.get("Host") or "").lower()
        name = host.rsplit(":", 1)[0] if ":" in host else host
        return name == self.state.host_ip or name.endswith(".ts.net") or (name and "." not in name)

    def session_token(self):
        for part in (self.headers.get("Cookie") or "").split(";"):
            key, _, value = part.strip().partition("=")
            if key == COOKIE_NAME and value in self.state.sessions:
                return value
        return None

    def send_html(self, content, status=200, cookie=None):
        body = content.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy",
                         "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; "
                         f"script-src 'sha256-{COUNTDOWN_HASH}'")
        if cookie is not None:
            self.send_header("Set-Cookie", cookie)
        self.end_headers()
        self.wfile.write(body)

    def redirect(self, cookie=None):
        self.send_response(303)
        self.send_header("Location", "/")
        self.send_header("Content-Length", "0")
        if cookie is not None:
            self.send_header("Set-Cookie", cookie)
        self.end_headers()

    def read_form(self):
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length <= 0 or length > MAX_BODY_BYTES:
            return {}
        fields = parse_qs(self.rfile.read(length).decode("utf-8", errors="replace"))
        return {k: v[0] for k, v in fields.items()}

    def do_GET(self):
        if not self.host_allowed():
            return self.send_error(403)
        if self.path.split("?")[0] != "/":
            return self.send_error(404)
        if not stored_hash(self.state.settings_path):
            return self.send_html(create_page())
        token = self.session_token()
        if token is None:
            return self.send_html(login_page(self.state))
        return self.send_html(chat_page(self.state.sessions[token]))

    def do_POST(self):
        if not self.host_allowed():
            return self.send_error(403)
        routes = {"/creer": self.create, "/connexion": self.login,
                  "/envoyer": self.send_message, "/deconnexion": self.logout}
        action = routes.get(self.path)
        if action is None:
            return self.send_error(404)
        action(self.read_form())

    def session_cookie(self, token):
        return f"{COOKIE_NAME}={token}; HttpOnly; SameSite=Strict; Path=/"

    def create(self, form):
        state = self.state
        if stored_hash(state.settings_path):
            return self.redirect()          # déjà créé : on ne remplace jamais le code ici
        code, confirmation = form.get("code", ""), form.get("confirmation", "")
        if not CODE_PATTERN.fullmatch(code):
            return self.send_html(create_page(
                "Le code doit contenir uniquement des chiffres, entre 6 et 10."), 400)
        if not hmac.compare_digest(code, confirmation):
            return self.send_html(create_page("Les deux codes ne sont pas identiques."), 400)
        try:
            save_hash(state.settings_path, hash_code(code))
        except (OSError, ValueError) as e:
            return self.send_html(create_page(f"Enregistrement impossible : {e}."), 500)
        self.redirect(self.session_cookie(state.new_session()))

    def login(self, form):
        state = self.state
        stored = stored_hash(state.settings_path)
        if not stored:
            return self.redirect()
        if state.lock_remaining() > 0:
            return self.send_html(login_page(state), 429)   # bloqué : aucune vérification
        code = form.get("code", "")
        if CODE_PATTERN.fullmatch(code) and check_code(code, stored):
            return self.redirect(self.session_cookie(state.new_session()))
        state.register_failure()
        if state.lock_remaining() > 0:
            return self.send_html(login_page(state), 429)
        left = MAX_FAILURES - state.failures
        return self.send_html(login_page(
            state, f"Code incorrect. Encore {left} essai{'s' if left > 1 else ''} "
                   "avant un blocage de 10 minutes."), 401)

    def send_message(self, form):
        token = self.session_token()
        if token is None:
            return self.redirect()
        history = self.state.sessions[token]
        text = form.get("message", "").strip()[:MAX_MESSAGE_CHARS]
        if not text:
            return self.redirect()
        history.append({"role": "user", "content": text})
        try:
            reply = self.state.reply_fn(list(history)) or "(réponse vide)"
        except Exception as e:
            history.pop()
            return self.send_html(chat_page(history, f"Alia ne répond pas : {e}"), 502)
        history.append({"role": "assistant", "content": reply})
        del history[:-MAX_HISTORY]
        self.redirect()

    def logout(self, form):
        token = self.session_token()
        if token is not None:
            with self.state.lock:
                self.state.sessions.pop(token, None)
        self.redirect(f"{COOKIE_NAME}=; Max-Age=0; HttpOnly; SameSite=Strict; Path=/")


# ----- Démarrage -----

def run_web_server(settings_path, reply_fn):
    """Démarre le serveur sur l'adresse Tailscale (bloquant : à lancer dans un thread).

    reply_fn(historique) renvoie la réponse d'Alia. Sans adresse Tailscale, rien n'est ouvert.
    """
    host_ip = find_tailscale_ip()
    if host_ip is None:
        print("Serveur web non démarré : aucune adresse Tailscale trouvée.")
        return
    Handler.state = WebState(settings_path, reply_fn, host_ip)
    try:
        server = ThreadingHTTPServer((host_ip, WEB_PORT), Handler)
    except OSError as e:
        print(f"Serveur web non démarré : {e}")
        return
    server.daemon_threads = True
    print(f"Serveur web : http://{host_ip}:{WEB_PORT}")
    server.serve_forever()
