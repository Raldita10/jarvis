"""Expedientes de pacientes: pega la papelería y Jarvis la ordena por paciente y cama.

Cada texto que pegas (historia clínica, nota de evolución, laboratorios...) se guarda tal
cual y además se separa en secciones: motivo de consulta, padecimiento actual,
antecedentes, exploración física, diagnósticos, plan, evolución, etc. Luego buscas por
nombre o por número de cama y ves todo junto.

Todo se queda en tu PC: una base SQLite en server/data/ y, si está prendido, el modelo
local de Ollama para ordenar textos sin encabezados claros. Nada sale a internet.
"""
from __future__ import annotations

import json
import logging
import re
import sqlite3
import unicodedata
from datetime import datetime
from pathlib import Path

import httpx

from . import config

log = logging.getLogger(__name__)

# (clave, título, encabezados que la identifican; ya sin acentos y en minúsculas)
SECTIONS: list[tuple[str, str, list[str]]] = [
    ("motivo", "Motivo de consulta", ["motivo de consulta", "motivo de ingreso", "motivo", "mc"]),
    ("padecimiento", "Padecimiento actual", [
        "padecimiento actual", "enfermedad actual", "historia de la enfermedad actual",
        "padecimiento", "pa", "hea"]),
    ("antecedentes", "Antecedentes", [
        "antecedentes personales patologicos", "antecedentes personales no patologicos",
        "antecedentes heredofamiliares", "antecedentes heredo familiares",
        "antecedentes gineco obstetricos", "antecedentes ginecoobstetricos",
        "antecedentes quirurgicos", "antecedentes", "app", "apnp", "ahf", "ago", "ago"]),
    ("alergias", "Alergias", ["alergias", "alergicos"]),
    ("medicamentos", "Medicamentos previos", ["medicamentos", "medicamentos actuales", "farmacos"]),
    ("signos", "Signos vitales", ["signos vitales", "sv", "constantes vitales"]),
    ("exploracion", "Exploración física", [
        "exploracion fisica", "examen fisico", "exploracion", "ef"]),
    ("laboratorios", "Laboratorios y estudios", [
        "laboratorios", "laboratorio", "labs", "paraclinicos", "estudios de laboratorio",
        "estudios de gabinete", "gabinete", "imagen", "imagenologia", "estudios", "resultados"]),
    ("diagnosticos", "Diagnósticos", [
        "diagnosticos", "diagnostico", "impresion diagnostica", "idx", "dx"]),
    ("evolucion", "Evolución", [
        "nota de evolucion", "evolucion", "subjetivo", "objetivo", "analisis"]),
    ("plan", "Plan / tratamiento", [
        "plan de manejo", "plan", "tratamiento", "indicaciones", "manejo", "tx"]),
    ("pronostico", "Pronóstico", ["pronostico"]),
    ("pendientes", "Pendientes", ["pendientes", "por hacer"]),
    ("otros", "Otros datos", []),
]
SECTION_TITLES = {key: title for key, title, _ in SECTIONS}
# Secciones que se sustituyen con lo más nuevo; la evolución va como línea de tiempo.
FICHA_KEYS = [k for k, _, _ in SECTIONS if k != "evolucion"]
ID_FIELDS = ["nombre", "cama", "edad", "sexo", "expediente"]


# ------------------------------------------------------------------ utilidades

def norm(text: str) -> str:
    """Minúsculas y sin acentos, para comparar."""
    text = unicodedata.normalize("NFD", text or "")
    text = "".join(c for c in text if unicodedata.category(c) != "Mn")
    return re.sub(r"\s+", " ", text.lower()).strip()


def clean_bed(value) -> str:
    """'Cama 01', 'c-1', '1' -> '1'. Conserva letras: '12B' -> '12B'."""
    m = re.search(r"(\d+)\s*([a-zA-Z]?)\b", str(value or ""))
    return f"{int(m.group(1))}{m.group(2).upper()}" if m else ""


def now() -> str:
    return datetime.now().isoformat(timespec="minutes")


# ------------------------------------------------------------------ organizar por reglas

_HEADERS = sorted(((alias, key) for key, _, aliases in SECTIONS for alias in aliases),
                  key=lambda x: -len(x[0]))
_BED_RE = re.compile(r"\bcama\s*(?:#|no\.?|n[°º]\.?|num(?:ero)?\.?)?\s*:?\s*(\d+\s*[a-z]?)\b", re.I)
_BED_LINE = re.compile(r"^\W*(?:paciente\s*(?:de\s*la\s*)?)?cama\s*(?:#|no\.?|n[°º]\.?|num(?:ero)?\.?)?"
                       r"\s*:?\s*\d+", re.I)
_DATE_RE = re.compile(r"\b(\d{1,2})[/\-.](\d{1,2})[/\-.](\d{2,4})\b")


def _header(line: str) -> tuple[str, str] | None:
    """Si la línea empieza con un encabezado conocido, devuelve (sección, resto)."""
    raw = re.sub(r"^[\s\-*•#>·]+", "", line)
    n = norm(raw)
    for alias, key in _HEADERS:
        if not n.startswith(alias):
            continue
        rest_n = n[len(alias):]
        if rest_n == "" and len(alias) > 3:
            return key, ""
        if re.match(r"\s*[:\-–.)]", rest_n):
            sep = re.search(r"[:\-–.)]", raw)
            return key, raw[sep.end():].lstrip(" :-–").strip()
    return None


def _identity(text: str) -> dict:
    """Saca nombre, cama, edad, sexo y expediente de las primeras líneas."""
    ident: dict[str, str] = {}
    head_lines = []
    for line in text.strip().splitlines()[:8]:
        if _header(line):
            break
        head_lines.append(line)
    head = "\n".join(head_lines)
    if m := _BED_RE.search(head):
        ident["cama"] = clean_bed(m.group(1))
    for line in head.splitlines():
        n = norm(line)
        if m := re.search(r"\b(?:nombre|paciente)\s*:\s*([^,;\n]+)", line, re.I):
            name = re.sub(r"^\s*cama\s*\S+\s*", "", m.group(1), flags=re.I).strip(" .-")
            if name and not re.match(r"^cama\b", norm(name)):
                ident.setdefault("nombre", name)
        elif _BED_LINE.match(line) and "nombre" not in ident:
            # "Cama 1: Juan Pérez, 45 años, masculino"
            after = _BED_RE.split(line, maxsplit=1)[-1]
            first = re.split(r"[,;]", re.sub(r"^\s*[:\-–.)]\s*", "", after))[0].strip(" .-")
            if first and not re.search(r"\d|\banos?\b|masculino|femenino", norm(first)) \
                    and _header(first) is None:
                ident["nombre"] = first
        if m := re.search(r"\bedad\s*:\s*(\d{1,3})", n) or re.search(r"\b(\d{1,3})\s*(?:anos|ano|a)\b", n):
            ident.setdefault("edad", m.group(1))
        if m := re.search(r"\bsexo\s*:\s*(\w+)", n):
            ident.setdefault("sexo", {"f": "Femenino", "m": "Masculino"}.get(m.group(1), m.group(1).capitalize()))
        elif m := re.search(r"\b(masculino|femenino|hombre|mujer)\b", n):
            ident.setdefault("sexo", {"hombre": "Masculino", "mujer": "Femenino"}.get(m.group(1), m.group(1).capitalize()))
        if m := re.search(r"\b(?:expediente|registro(?: m[eé]dico)?|historia cl[ií]nica|nss|folio)\s*(?:no\.?|#)?\s*:?\s*([\w\-/]+\d[\w\-/]*)", line, re.I):
            ident.setdefault("expediente", m.group(1))
    return ident


def _date(text: str) -> str:
    m = _DATE_RE.search(text)
    if not m:
        return ""
    d, mo, y = (int(g) for g in m.groups())
    y = y + 2000 if y < 100 else y
    try:
        return datetime(y, mo, d).date().isoformat()
    except ValueError:
        return ""


def split_patients(text: str) -> list[str]:
    """Si en un mismo texto vienen varios pacientes ("Cama 1 ...", "Cama 2 ..."), los separa."""
    lines = text.strip().splitlines()
    starts = [i for i, line in enumerate(lines) if _BED_LINE.match(line)]
    if len(starts) < 2:
        return [text.strip()] if text.strip() else []
    starts[0] = 0  # lo que va antes del primer "Cama" se queda con el primer paciente
    bounds = starts + [len(lines)]
    return ["\n".join(lines[a:b]).strip() for a, b in zip(bounds, bounds[1:]) if "\n".join(lines[a:b]).strip()]


def organize_rules(text: str) -> dict:
    """Ordena un texto de un solo paciente usando los encabezados que trae."""
    sections: dict[str, list[str]] = {}
    current = "otros"
    for line in text.splitlines():
        found = _header(line)
        if found:
            current, rest = found
            if rest:
                sections.setdefault(current, []).append(rest)
            else:
                sections.setdefault(current, [])
        elif line.strip():
            sections.setdefault(current, []).append(line.rstrip())
    out = {k: "\n".join(v).strip() for k, v in sections.items() if "\n".join(v).strip()}
    ident = _identity(text)
    # Las líneas de identificación no hacen falta repetidas en "otros".
    if "otros" in out:
        keep = [l for l in out["otros"].splitlines()
                if not (_BED_LINE.match(l) or re.match(r"^\W*(nombre|paciente|edad|sexo|expediente)\s*:", norm(l)))]
        out["otros"] = "\n".join(keep).strip()
        if not out["otros"]:
            del out["otros"]
    if "evolucion" not in out and re.search(r"\bnota de evolucion\b|\bevolucion\b", norm(text[:200])):
        out["evolucion"] = out.pop("otros", text.strip())
    return {**ident, "fecha": _date(text), "secciones": out}


# ------------------------------------------------------------------ organizar con IA local

_AI_SCHEMA = {
    "type": "object",
    "properties": {"pacientes": {"type": "array", "items": {
        "type": "object",
        "properties": {
            **{f: {"type": "string"} for f in ID_FIELDS + ["fecha"]},
            "secciones": {"type": "object", "properties": {k: {"type": "string"} for k in SECTION_TITLES}},
        },
        "required": ["nombre", "cama", "secciones"],
    }}},
    "required": ["pacientes"],
}

_AI_PROMPT = (
    "Eres un asistente que ordena papelería médica de un hospital. Te paso texto de uno o "
    "varios pacientes. Devuelve JSON con la lista 'pacientes'. Para cada paciente llena "
    "nombre, cama (solo el número), edad, sexo, expediente y fecha (AAAA-MM-DD) si aparecen, "
    "y en 'secciones' reparte el texto en estas claves: "
    + ", ".join(f"{k} ({t})" for k, t in SECTION_TITLES.items())
    + ". REGLAS: copia el texto tal cual, sin resumir, sin corregir y sin inventar nada. "
    "Si algo no aparece, deja la cadena vacía. Lo que no encaje va en 'otros'."
)


async def organize_ai(text: str) -> list[dict] | None:
    try:
        async with httpx.AsyncClient(base_url=config.OLLAMA_URL, timeout=180) as client:
            r = await client.post("/api/chat", json={
                "model": config.OLLAMA_MODEL, "stream": False, "think": False,
                "format": _AI_SCHEMA, "options": {"temperature": 0},
                "messages": [{"role": "system", "content": _AI_PROMPT},
                             {"role": "user", "content": text}],
            })
            r.raise_for_status()
            data = json.loads(r.json()["message"]["content"])
    except (httpx.HTTPError, KeyError, ValueError) as e:
        log.info("IA local no disponible para ordenar (%s); uso reglas", e.__class__.__name__)
        return None
    result = []
    for p in data.get("pacientes") or []:
        secs = {k: str(v).strip() for k, v in (p.get("secciones") or {}).items()
                if k in SECTION_TITLES and str(v or "").strip()}
        item = {f: str(p.get(f) or "").strip() for f in ID_FIELDS + ["fecha"]}
        item["cama"] = clean_bed(item["cama"])
        item["secciones"] = secs
        if secs or item["nombre"] or item["cama"]:
            result.append(item)
    return result or None


async def organize(text: str) -> list[dict]:
    """Devuelve una lista de pacientes ya ordenados por secciones."""
    blocks = split_patients(text)
    if not blocks:
        return []
    if config.PACIENTES_IA:
        ai = await organize_ai(text)
        if ai:
            for item, block in zip(ai, blocks if len(blocks) == len(ai) else [text] * len(ai)):
                item["texto"] = block
            return ai
    return [{**organize_rules(b), "texto": b} for b in blocks]


# ------------------------------------------------------------------ base de datos

class Records:
    def __init__(self, path: str | Path | None = None) -> None:
        self.path = Path(path or config.PACIENTES_DB)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS pacientes (
                id INTEGER PRIMARY KEY, nombre TEXT DEFAULT '', cama TEXT DEFAULT '',
                edad TEXT DEFAULT '', sexo TEXT DEFAULT '', expediente TEXT DEFAULT '',
                secciones TEXT DEFAULT '{}', activo INTEGER DEFAULT 1,
                creado TEXT, actualizado TEXT);
            CREATE TABLE IF NOT EXISTS documentos (
                id INTEGER PRIMARY KEY, paciente_id INTEGER REFERENCES pacientes(id) ON DELETE CASCADE,
                fecha TEXT, tipo TEXT, texto TEXT, secciones TEXT, creado TEXT);
        """)
        self.db.execute("PRAGMA foreign_keys = ON")

    # -- búsqueda

    def _row(self, row: sqlite3.Row) -> dict:
        d = dict(row)
        d["secciones"] = json.loads(d["secciones"] or "{}")
        d["activo"] = bool(d["activo"])
        return d

    def find_match(self, nombre: str, cama: str) -> dict | None:
        """Paciente activo con el mismo nombre; si no hay nombre, el que ocupa la cama."""
        rows = [self._row(r) for r in self.db.execute("SELECT * FROM pacientes WHERE activo = 1")]
        if nombre:
            n = norm(nombre)
            for p in rows:
                pn = norm(p["nombre"])
                if pn and (pn == n or pn.startswith(n + " ") or n.startswith(pn + " ")):
                    return p
            # Paciente sin nombre aún en esa cama: se le asigna.
            return next((p for p in rows if cama and p["cama"] == cama and not p["nombre"]), None)
        if cama:
            return next((p for p in rows if p["cama"] == cama), None)
        return None

    def search(self, q: str = "", include_discharged: bool = False) -> list[dict]:
        q = (q or "").strip()
        sql = "SELECT * FROM pacientes" + ("" if include_discharged else " WHERE activo = 1")
        rows = [self._row(r) for r in self.db.execute(sql)]
        if q:
            rows = [p for p in rows if _matches(p, q)]
        rows.sort(key=lambda p: (not p["activo"], _bed_key(p["cama"]), norm(p["nombre"])))
        return [{k: p[k] for k in ("id", *ID_FIELDS, "activo", "actualizado")} |
                {"diagnosticos": p["secciones"].get("diagnosticos", ""),
                 "motivo": p["secciones"].get("motivo", "")} for p in rows]

    def get(self, pid: int) -> dict | None:
        row = self.db.execute("SELECT * FROM pacientes WHERE id = ?", (pid,)).fetchone()
        if not row:
            return None
        p = self._row(row)
        docs = []
        for d in self.db.execute(
                "SELECT * FROM documentos WHERE paciente_id = ? ORDER BY fecha, id", (pid,)):
            d = dict(d)
            d["secciones"] = json.loads(d["secciones"] or "{}")
            docs.append(d)
        p["documentos"] = docs
        p["evolucion"] = [{"fecha": d["fecha"], "documento_id": d["id"], "texto": d["secciones"]["evolucion"]}
                          for d in docs if d["secciones"].get("evolucion")]
        p["titulos"] = SECTION_TITLES
        return p

    # -- guardar

    def add(self, item: dict, nombre: str = "", cama: str = "") -> dict:
        """Guarda un documento ya organizado y lo une al expediente del paciente."""
        nombre = (nombre or item.get("nombre") or "").strip()
        cama = clean_bed(cama or item.get("cama") or "")
        secs = {k: v for k, v in (item.get("secciones") or {}).items() if v}
        fecha = item.get("fecha") or now()[:10]
        aviso = ""
        p = self.find_match(nombre, cama)
        stamp = now()
        if p is None:
            if cama and (other := self.find_match("", cama)):
                aviso = (f"La cama {cama} ya estaba asignada a {other['nombre'] or 'otro paciente'}. "
                         "Si ya se fue, dale de alta.")
            cur = self.db.execute(
                "INSERT INTO pacientes (nombre, cama, edad, sexo, expediente, creado, actualizado)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (nombre, cama, item.get("edad", ""), item.get("sexo", ""), item.get("expediente", ""),
                 stamp, stamp))
            p = self._row(self.db.execute("SELECT * FROM pacientes WHERE id = ?", (cur.lastrowid,)).fetchone())
            nuevo = True
        else:
            nuevo = False
        updates = {"nombre": nombre, "cama": cama, "edad": item.get("edad", ""),
                   "sexo": item.get("sexo", ""), "expediente": item.get("expediente", "")}
        for k, v in updates.items():
            if v and (k == "cama" or not p[k] or k == "edad"):
                p[k] = v
        merged = dict(p["secciones"])
        for k, v in secs.items():
            if k == "otros" and merged.get("otros") and v not in merged["otros"]:
                merged["otros"] = f"{merged['otros']}\n\n{v}"  # se acumula, no se sustituye
            elif k in FICHA_KEYS:
                merged[k] = v
        self.db.execute(
            "UPDATE pacientes SET nombre=?, cama=?, edad=?, sexo=?, expediente=?, secciones=?, actualizado=?"
            " WHERE id=?",
            (p["nombre"], p["cama"], p["edad"], p["sexo"], p["expediente"],
             json.dumps(merged, ensure_ascii=False), stamp, p["id"]))
        self.db.execute(
            "INSERT INTO documentos (paciente_id, fecha, tipo, texto, secciones, creado) VALUES (?, ?, ?, ?, ?, ?)",
            (p["id"], fecha, doc_type(secs), item.get("texto", ""), json.dumps(secs, ensure_ascii=False), stamp))
        self.db.commit()
        return {"id": p["id"], "nombre": p["nombre"], "cama": p["cama"], "nuevo": nuevo,
                "tipo": doc_type(secs), "secciones": list(secs), "aviso": aviso}

    def update(self, pid: int, fields: dict) -> dict | None:
        p = self.get(pid)
        if not p:
            return None
        for k in ID_FIELDS:
            if k in fields:
                p[k] = clean_bed(fields[k]) if k == "cama" else str(fields[k]).strip()
        if isinstance(fields.get("secciones"), dict):
            for k, v in fields["secciones"].items():
                if k in FICHA_KEYS:
                    if str(v).strip():
                        p["secciones"][k] = str(v).strip()
                    else:
                        p["secciones"].pop(k, None)
        if "activo" in fields:
            p["activo"] = bool(fields["activo"])
        self.db.execute(
            "UPDATE pacientes SET nombre=?, cama=?, edad=?, sexo=?, expediente=?, secciones=?, activo=?,"
            " actualizado=? WHERE id=?",
            (p["nombre"], p["cama"], p["edad"], p["sexo"], p["expediente"],
             json.dumps(p["secciones"], ensure_ascii=False), int(p["activo"]), now(), pid))
        self.db.commit()
        return self.get(pid)

    def delete(self, pid: int) -> bool:
        self.db.execute("DELETE FROM documentos WHERE paciente_id = ?", (pid,))
        cur = self.db.execute("DELETE FROM pacientes WHERE id = ?", (pid,))
        self.db.commit()
        return cur.rowcount > 0

    def delete_document(self, doc_id: int) -> bool:
        cur = self.db.execute("DELETE FROM documentos WHERE id = ?", (doc_id,))
        self.db.commit()
        return cur.rowcount > 0


def _digits(text: str) -> str:
    return re.sub(r"\D", "", text or "")


def _registros(p: dict) -> set[str]:
    """Números de registro/expediente del paciente (también los que vengan en 'otros')."""
    nums = {_digits(p["expediente"])}
    nums |= {_digits(m) for m in re.findall(r"\d[\d\-/]{4,}\d", p["secciones"].get("otros", ""))}
    return {n for n in nums if len(n) >= 4}


def _matches(p: dict, q: str) -> bool:
    """Busca por cama ('7', 'cama 7'), registro ('555123', '555-123', 'reg 555123') o nombre."""
    nq = norm(q)
    if m := re.fullmatch(r"cama\s*(?:#|no\.?|n[°º]\.?)?\s*(\d+\s*[a-z]?)", nq):
        return p["cama"].upper() == clean_bed(m.group(1)).upper()
    if m := re.fullmatch(r"(?:registro|reg|expediente|exp|historia clinica|hc|no)\.?\s*(?:no\.?|#)?\s*:?\s*([\d\-/ ]+)", nq):
        return any(r == _digits(m.group(1)) for r in _registros(p))
    if re.fullmatch(r"[\d\-/ ]+[a-z]?", nq):
        digits = _digits(nq)
        by_bed = re.fullmatch(r"\d+\s*[a-z]?", nq) and p["cama"].upper() == clean_bed(nq).upper()
        by_reg = len(digits) >= 3 and any(r == digits or (len(digits) >= 4 and r.startswith(digits))
                                          for r in _registros(p))
        return bool(by_bed or by_reg)
    return all(w in norm(f"{p['nombre']} {p['expediente']}") for w in nq.split())


def doc_type(secs: dict) -> str:
    if secs.keys() & {"motivo", "padecimiento", "antecedentes"}:
        return "Historia clínica"
    if "evolucion" in secs:
        return "Nota de evolución"
    if set(secs) <= {"laboratorios", "otros"} and "laboratorios" in secs:
        return "Laboratorios"
    return "Nota"


def _bed_key(cama: str) -> tuple:
    m = re.match(r"(\d+)(.*)", cama or "")
    return (0, int(m.group(1)), m.group(2)) if m else (1, 0, cama or "")


def as_text(p: dict) -> str:
    """Expediente en texto plano (para copiar o mandar por Telegram)."""
    lines = [f"CAMA {p['cama'] or '—'} · {p['nombre'] or 'Sin nombre'}"]
    extra = ", ".join(x for x in (f"{p['edad']} años" if p["edad"] else "", p["sexo"],
                                  f"Exp. {p['expediente']}" if p["expediente"] else "") if x)
    if extra:
        lines.append(extra)
    for key in FICHA_KEYS:
        if p["secciones"].get(key):
            lines += ["", SECTION_TITLES[key].upper(), p["secciones"][key]]
    if p.get("evolucion"):
        lines += ["", "EVOLUCIÓN"]
        for e in p["evolucion"]:
            lines += [f"[{e['fecha']}]", e["texto"]]
    return "\n".join(lines)
