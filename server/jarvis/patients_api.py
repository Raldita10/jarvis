"""Rutas HTTP de los expedientes de pacientes (página /pacientes)."""
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, PlainTextResponse
from pydantic import BaseModel

from . import config
from .patients import Records, as_text, organize

STATIC = Path(__file__).parent / "static"
router = APIRouter()
_records: Records | None = None


def records() -> Records:
    global _records
    if _records is None:
        _records = Records()
    return _records


def check(request: Request) -> None:
    if config.ACCESS_KEY and request.query_params.get("key") != config.ACCESS_KEY:
        raise HTTPException(401, "Falta la clave")


class IngresoIn(BaseModel):
    texto: str
    nombre: str = ""
    cama: str = ""


@router.get("/pacientes")
async def page():
    return FileResponse(STATIC / "pacientes.html")


@router.post("/api/pacientes/ingresar")
async def ingresar(body: IngresoIn, request: Request):
    """Recibe papelería pegada, la ordena y la guarda en el expediente que corresponda."""
    check(request)
    if not body.texto.strip():
        raise HTTPException(400, "No mandaste texto")
    items = await organize(body.texto)
    if body.nombre or body.cama:  # lo que escribes a mano manda sobre lo detectado
        items = items[:1]
    return {"guardados": [records().add(it, body.nombre, body.cama) for it in items]}


@router.get("/api/pacientes")
async def buscar(request: Request, q: str = "", todos: bool = False):
    """q = nombre (o parte), número de cama ('3', 'cama 3') o expediente."""
    check(request)
    return {"pacientes": records().search(q, todos)}


@router.get("/api/pacientes/{pid}")
async def ver(pid: int, request: Request):
    check(request)
    p = records().get(pid)
    if not p:
        raise HTTPException(404, "No existe ese paciente")
    return p


@router.get("/api/pacientes/{pid}/texto", response_class=PlainTextResponse)
async def ver_texto(pid: int, request: Request):
    check(request)
    p = records().get(pid)
    if not p:
        raise HTTPException(404, "No existe ese paciente")
    return as_text(p)


@router.patch("/api/pacientes/{pid}")
async def editar(pid: int, request: Request):
    """Corrige datos: {"cama": "4"}, {"activo": false} para dar de alta, {"secciones": {...}}."""
    check(request)
    p = records().update(pid, await request.json())
    if not p:
        raise HTTPException(404, "No existe ese paciente")
    return p


@router.delete("/api/pacientes/{pid}")
async def borrar(pid: int, request: Request):
    check(request)
    if not records().delete(pid):
        raise HTTPException(404, "No existe ese paciente")
    return {"ok": True}


@router.delete("/api/documentos/{doc_id}")
async def borrar_documento(doc_id: int, request: Request):
    check(request)
    if not records().delete_document(doc_id):
        raise HTTPException(404, "No existe ese documento")
    return {"ok": True}
