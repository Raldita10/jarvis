"""Expedientes: ordenar papelería, unir notas al mismo paciente y buscar por nombre o cama."""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from jarvis import config, patients, patients_api

HISTORIA = """Paciente cama 1: María Elena López, 54 años, femenino
Expediente: 123456
Motivo de consulta: dolor abdominal en hipocondrio derecho
Padecimiento actual:
Inicia hace 3 días con dolor tipo cólico posterior a ingesta de colecistoquinéticos.
Antecedentes: DM2 de 10 años de evolución en tratamiento con metformina.
Alergias: penicilina
Exploración física: Murphy positivo.
Diagnóstico: Colecistitis aguda litiásica
Plan: ayuno, ceftriaxona, valoración por cirugía
"""

EVOLUCION = """Cama 1
Nota de evolución 04/12/2026
Paciente con mejoría del dolor, tolera líquidos.
Plan: iniciar dieta blanda
"""

VARIOS = """Cama 2: Juan Pérez, 67 años, masculino
MC: disnea
Dx: neumonía adquirida en la comunidad
Cama 3: Ana Ruiz, 30 años, femenino
MC: cefalea
Dx: migraña
"""


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "PACIENTES_IA", False)
    monkeypatch.setattr(config, "ACCESS_KEY", "")
    monkeypatch.setattr(patients_api, "_records", patients.Records(tmp_path / "p.db"))
    app = FastAPI()
    app.include_router(patients_api.router)
    return TestClient(app)


def test_rules_split_sections():
    r = patients.organize_rules(HISTORIA)
    assert r["cama"] == "1" and r["nombre"] == "María Elena López"
    assert r["edad"] == "54" and r["sexo"] == "Femenino" and r["expediente"] == "123456"
    s = r["secciones"]
    assert s["motivo"].startswith("dolor abdominal")
    assert "cólico" in s["padecimiento"]
    assert "metformina" in s["antecedentes"]
    assert s["alergias"] == "penicilina"
    assert s["diagnosticos"] == "Colecistitis aguda litiásica"
    assert "ceftriaxona" in s["plan"]
    assert "otros" not in s


def test_split_several_patients():
    blocks = patients.split_patients(VARIOS)
    assert len(blocks) == 2 and blocks[1].startswith("Cama 3")


def test_bed_normalization():
    assert patients.clean_bed("Cama 01") == "1"
    assert patients.clean_bed("12b") == "12B"


def test_full_flow(client):
    g = client.post("/api/pacientes/ingresar", json={"texto": HISTORIA}).json()["guardados"]
    assert g[0]["nuevo"] and g[0]["tipo"] == "Historia clínica"
    g2 = client.post("/api/pacientes/ingresar", json={"texto": EVOLUCION}).json()["guardados"]
    assert not g2[0]["nuevo"] and g2[0]["id"] == g[0]["id"] and g2[0]["tipo"] == "Nota de evolución"
    client.post("/api/pacientes/ingresar", json={"texto": VARIOS})

    by_bed = client.get("/api/pacientes", params={"q": "cama 1"}).json()["pacientes"]
    assert [p["nombre"] for p in by_bed] == ["María Elena López"]
    assert client.get("/api/pacientes", params={"q": "3"}).json()["pacientes"][0]["nombre"] == "Ana Ruiz"
    by_name = client.get("/api/pacientes", params={"q": "juan perez"}).json()["pacientes"]
    assert by_name[0]["cama"] == "2" and "neumonía" in by_name[0]["diagnosticos"]
    assert len(client.get("/api/pacientes").json()["pacientes"]) == 3

    # Por registro: con o sin guiones, o diciendo "registro"
    for q in ["123456", "123-456", "registro 123456", "exp 123456", "1234"]:
        assert [p["nombre"] for p in client.get("/api/pacientes", params={"q": q}).json()["pacientes"]] \
            == ["María Elena López"], q
    assert client.get("/api/pacientes", params={"q": "cama 123456"}).json()["pacientes"] == []

    p = client.get(f"/api/pacientes/{g[0]['id']}").json()
    assert p["secciones"]["plan"] == "iniciar dieta blanda"   # el plan más nuevo
    assert p["secciones"]["motivo"].startswith("dolor abdominal")  # la historia se conserva
    assert p["evolucion"][0]["fecha"] == "2026-12-04" and "tolera líquidos" in p["evolucion"][0]["texto"]
    assert len(p["documentos"]) == 2
    assert "EVOLUCIÓN" in client.get(f"/api/pacientes/{g[0]['id']}/texto").text

    # Alta: deja de salir en la búsqueda normal
    client.patch(f"/api/pacientes/{g[0]['id']}", json={"activo": False})
    assert client.get("/api/pacientes", params={"q": "1"}).json()["pacientes"] == []
    assert client.get("/api/pacientes", params={"q": "1", "todos": True}).json()["pacientes"]


def test_manual_bed_and_name(client):
    texto = "Motivo de consulta: fiebre\nDiagnóstico: IVU"
    g = client.post("/api/pacientes/ingresar", json={"texto": texto, "cama": "7", "nombre": "Pedro Gil"}).json()
    assert g["guardados"][0]["cama"] == "7" and g["guardados"][0]["nombre"] == "Pedro Gil"


def test_access_key(client, monkeypatch):
    monkeypatch.setattr(config, "ACCESS_KEY", "secreta")
    assert client.get("/api/pacientes").status_code == 401
    assert client.get("/api/pacientes?key=secreta").status_code == 200


def test_search_like_hospital_form(client):
    texto = """Cama 7: Pedro Ramírez Soto, 50 años, masculino
No. Registro Médico: 555-123
Nuevo registro 202600001
Motivo de consulta: dolor abdominal"""
    client.post("/api/pacientes/ingresar", json={"texto": texto})
    for q in ["ramirez", "Pedro Ramírez", "555123", "555-123", "registro 555123", "202600001", "7", "cama 7"]:
        res = client.get("/api/pacientes", params={"q": q}).json()["pacientes"]
        assert [p["nombre"] for p in res] == ["Pedro Ramírez Soto"], q
    assert client.get("/api/pacientes", params={"q": "8"}).json()["pacientes"] == []
