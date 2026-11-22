import json
import os
from datetime import datetime

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
MEMORY_PATH = os.path.join(BASE_DIR, "memoire.json")


def _normalize_key(key):
    return key.strip().lower().replace(" ", "_")[:40]


def load_facts():
    """Renvoie les informations retenues, sous forme de dictionnaire."""
    if os.path.exists(MEMORY_PATH):
        try:
            with open(MEMORY_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                return data
        except (OSError, json.JSONDecodeError):
            pass
    return {}


def _write_facts(facts):
    with open(MEMORY_PATH, "w", encoding="utf-8") as f:
        json.dump(facts, f, indent=4, ensure_ascii=False)


def save_fact(key, value):
    """Retient une information. Renvoie un message pour le modèle."""
    key = _normalize_key(key or "")
    value = (value or "").strip()[:300]
    if not key or not value:
        return "Information incomplète, rien n'a été retenu."
    facts = load_facts()
    facts[key] = {"value": value, "date": datetime.now().strftime("%Y-%m-%d")}
    _write_facts(facts)
    return f"Information retenue : {key} = {value}."


def forget_fact(key):
    """Oublie une information. Renvoie un message pour le modèle."""
    key = _normalize_key(key or "")
    facts = load_facts()
    if key in facts:
        del facts[key]
        _write_facts(facts)
        return f"Information oubliée : {key}."
    return f"Je ne savais rien sur « {key} »."


def format_facts():
    """Texte à placer dans le contexte du modèle. Vide s'il n'y a rien à dire."""
    facts = load_facts()
    if not facts:
        return ""
    lines = [f"- {k} : {v.get('value', '')}" for k, v in facts.items()]
    return (
        "Informations que tu connais sur l'utilisateur. Utilise-les naturellement, "
        "sans les répéter inutilement :\n" + "\n".join(lines)
    )