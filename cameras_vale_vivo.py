import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urljoin, urlsplit, parse_qs

import requests
from bs4 import BeautifulSoup

CAMERAS = [
    {
        "id": "18",
        "nome": "Santa Tereza",
        "titulo": "Início do Rio Taquari",
        "descricao": "Encontro dos rios Antas e Carreiro",
    },
    {
        "id": "3",
        "nome": "Encantado / Muçum",
        "titulo": "Ponte da ERS-129",
        "descricao": (
            "Vista do Rio Taquari entre Encantado e Muçum"
        ),
    },
    {
        "id": "13",
        "nome": "Roca Sales",
        "titulo": "Ponte do Rio Taquari",
        "descricao": (
            "Vista do Rio Taquari e da ponte em Roca Sales"
        ),
    },
    {
        "id": "17",
        "nome": "Colinas",
        "titulo": "Rio Taquari em Colinas",
        "descricao": (
            "Vista da ERS-129 e do Rio Taquari"
        ),
    },
    {
        "id": "5",
        "nome": "Cruzeiro / Estrela",
        "titulo": "Rio Taquari em Cruzeiro do Sul",
        "descricao": (
            "Vista da Casa do Morro para o Rio Taquari e Estrela"
        ),
    },

    {
        "id": "15",
        "nome": "Bom Retiro do Sul",
        "titulo": "Barragem e Eclusa de Bom Retiro do Sul",
        "descricao": (
            "Vista do Rio Taquari na barragem e eclusa"
        ),
    },

]


CENTRAL_URL = "https://valevivo.app/cameras-ao-vivo/"
BASE_URL = "https://valevivo.app/camera-ao-vivo/"
PAGINAS = {
    "18": "18-inicio-do-rio-taquari-no-encontro-do-carreiro-e-antas/",
    "3": "camera-teste-lajeado-encantado/",
    "13": "13-vista-de-arroio-do-meio-lajeado-estrela-e-teutonia/",
    "17": "17-colinas-vista-a-ers-129-e-ao-rio-taquari/",
    "5": "vista-da-casa-do-morro-para-o-rio-taquari-e-estrela-camera-em-cruzeiro-do-sul/",
    "15": "15-barragem-eclusa-de-bom-retiro-do-sul/",
}
TTL = 300
_lock = threading.Lock()
_cache = []
_atualizado = 0.0


def _html(url):
    response = requests.get(url, timeout=(3, 6), headers={
        "User-Agent": "MonitorTaquari/3.0 (public camera directory)"
    })
    response.raise_for_status()
    return BeautifulSoup(response.text, "html.parser")


def _video_id(url):
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    if host in ("youtube.com", "www.youtube.com", "m.youtube.com",
                "youtube-nocookie.com", "www.youtube-nocookie.com"):
        if parts.path.startswith(("/embed/", "/live/")):
            value = parts.path.split("/")[2]
        else:
            value = parse_qs(parts.query).get("v", [""])[0]
    elif host == "youtu.be":
        value = parts.path.strip("/")
    else:
        return None
    return value if re.fullmatch(r"[A-Za-z0-9_-]{11}", value) else None


def _catalogo():
    paginas = {}
    try:
        soup = _html(CENTRAL_URL)
        for link in soup.select("a[href]"):
            url = urljoin(CENTRAL_URL, link["href"])
            parts = urlsplit(url)
            if parts.hostname != "valevivo.app" or not parts.path.startswith("/camera-ao-vivo/"):
                continue
            texto = link.get_text(" ", strip=True)
            match = re.search(r"#\s*(\d+)\b", texto)
            if match:
                paginas[match.group(1)] = (url, "desconectada" in texto.lower())
    except Exception as exc:
        print("[CAMERAS] Central Vale Vivo:", exc, flush=True)
    return paginas


def _consultar(camera, catalogo, anterior):
    item = dict(camera)
    url, offline = catalogo.get(camera["id"], (urljoin(BASE_URL, PAGINAS[camera["id"]]), False))
    item.update(pagina=url, fonte="Vale Vivo 24h", video_id=None,
                status="indisponivel", observacao="Transmissão não confirmada.")
    if offline:
        item.update(status="desconectada", observacao="Desconectada na central oficial.")
        return item
    try:
        soup = _html(url)
        for frame in soup.select("iframe"):
            for attr in ("src", "data-src", "data-lazy-src"):
                video = _video_id(urljoin(url, frame.get(attr) or ""))
                if video:
                    item.update(video_id=video, status="disponivel",
                                observacao="Player encontrado na página oficial.")
                    return item
        item["observacao"] = "Nenhum player identificado na página oficial."
    except Exception as exc:
        item["video_id"] = anterior.get("video_id")
        print("[CAMERAS]", camera["nome"], str(exc), flush=True)
    return item


def coletar_cameras_vale_vivo(forcar=False):
    global _cache, _atualizado
    with _lock:
        if _cache and not forcar and time.monotonic() - _atualizado < TTL:
            return [dict(item) for item in _cache]
        catalogo = _catalogo()
        anteriores = {item["id"]: item for item in _cache}
        with ThreadPoolExecutor(max_workers=6) as executor:
            _cache = list(executor.map(
                lambda camera: _consultar(camera, catalogo, anteriores.get(camera["id"], {})),
                CAMERAS,
            ))
        _atualizado = time.monotonic()
        return [dict(item) for item in _cache]


def testar():
    for item in coletar_cameras_vale_vivo(forcar=True):
        print(item["nome"], item["status"], item["video_id"], item["pagina"])


if __name__ == "__main__":
    testar()
