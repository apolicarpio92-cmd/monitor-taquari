import os
import re
import threading
import time
import unicodedata

import requests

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



HANDLE = "@ProjetoValeVivo"
CHANNEL_URL = "https://www.youtube.com/" + HANDLE + "/streams"
TTL = 1800
_lock = threading.Lock()
_cache = []
_atualizado = 0.0
_channel_id = None

# Match titles conservatively; never use an unrelated camera as fallback.
ALIASES = {
    "18": ("santa tereza", "santa teresa", "carreiro e antas", "antas e carreiro", "inicio do rio taquari"),
    "3": ("ponte encantado", "ponte de encantado", "encantado mucum", "mucum encantado", "ponte da ers 129"),
    "13": ("roca sales",),
    "17": ("colinas",),
    "5": ("cruzeiro do sul", "casa do morro", "cruzeiro estrela"),
    "15": ("bom retiro do sul", "barragem e eclusa", "barragem eclusa"),
}


def _normalizar(texto):
    texto = unicodedata.normalize("NFKD", texto.lower())
    texto = "".join(c for c in texto if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", " ", texto).strip()


def _api(endpoint, key, **params):
    try:
        response = requests.get(
            "https://www.googleapis.com/youtube/v3/" + endpoint,
            params=dict(params, key=key), timeout=(4, 12),
        )
        data = response.json()
    except (requests.RequestException, ValueError):
        # Never log exception URLs: they may contain the API key.
        raise RuntimeError("Falha de conexao ou resposta invalida") from None
    if not response.ok:
        reasons = data.get("error", {}).get("errors", [])
        reason = reasons[0].get("reason", "") if reasons else ""
        reason = re.sub(r"[^a-zA-Z0-9_-]", "", reason)[:80]
        raise RuntimeError(f"HTTP {response.status_code} {reason}")
    return data


def _listar(key):
    global _channel_id
    if not _channel_id:
        data = _api("channels", key, part="id", forHandle=HANDLE)
        items = data.get("items", [])
        if len(items) != 1:
            raise RuntimeError("Canal oficial nao localizado")
        _channel_id = items[0]["id"]
    data = _api("search", key, part="snippet", channelId=_channel_id,
                type="video", eventType="live", videoEmbeddable="true",
                maxResults=50)
    ids = [x.get("id", {}).get("videoId", "") for x in data.get("items", [])]
    ids = list(dict.fromkeys(v for v in ids if re.fullmatch(r"[A-Za-z0-9_-]{11}", v)))
    if not ids:
        return []
    data = _api("videos", key, part="snippet,status,liveStreamingDetails",
                id=",".join(ids))
    return [v for v in data.get("items", [])
            if v.get("snippet", {}).get("channelId") == _channel_id
            and v.get("snippet", {}).get("liveBroadcastContent") == "live"
            and v.get("status", {}).get("embeddable") is True
            and not v.get("liveStreamingDetails", {}).get("actualEndTime")]


def _identificar(title):
    normal = _normalizar(title)
    if "belvedere" in normal:
        return None
    match = re.match(r"^\s*(?:c[âa]mera\s*)?#\s*(\d+)\b", title, re.I)
    if match:
        return match.group(1) if match.group(1) in ALIASES else None
    matches = [cid for cid, terms in ALIASES.items()
               if any(" " + term + " " in " " + normal + " " for term in terms)]
    return matches[0] if len(matches) == 1 else None


def coletar_cameras_vale_vivo(forcar=False):
    global _cache, _atualizado
    with _lock:
        if _cache and not forcar and time.monotonic() - _atualizado < TTL:
            return [dict(x) for x in _cache]
        anteriores = {x["id"]: x for x in _cache}
        encontrados = {}
        erro = False
        try:
            key = os.environ.get("YOUTUBE_API_KEY", "").strip()
            if not key:
                raise RuntimeError("YOUTUBE_API_KEY nao configurada")
            for video in _listar(key):
                title = video["snippet"]["title"]
                cid = _identificar(title)
                print("[CAMERAS] YouTube:", title, "=>", cid, flush=True)
                if cid:
                    encontrados.setdefault(cid, []).append(video)
        except RuntimeError as exc:
            erro = True
            print("[CAMERAS] YouTube:", str(exc), flush=True)
        dados = []
        for camera in CAMERAS:
            cid = camera["id"]
            item = dict(camera, fonte="Vale Vivo 24h", pagina=CHANNEL_URL,
                        video_id=None, status="indisponivel",
                        observacao="Nenhuma transmissao ao vivo identificada.")
            candidatos = encontrados.get(cid, [])
            if len(candidatos) == 1:
                vid = candidatos[0]["id"]
                item.update(video_id=vid, status="ao_vivo",
                            pagina="https://www.youtube.com/watch?v=" + vid,
                            observacao="Ao vivo confirmado pela API oficial.")
            elif erro:
                item.update(video_id=anteriores.get(cid, {}).get("video_id"),
                            observacao="Falha na consulta; status nao confirmado.")
            elif len(candidatos) > 1:
                item["observacao"] = "Identificacao ambigua; player nao selecionado."
            dados.append(item)
        _cache = dados
        _atualizado = time.monotonic()
        print("[CAMERAS] Resultado:", sum(x["status"] == "ao_vivo" for x in dados),
              "/", len(dados), flush=True)
        return [dict(x) for x in dados]


if __name__ == "__main__":
    for camera in coletar_cameras_vale_vivo():
        print(camera["nome"], camera["status"])
