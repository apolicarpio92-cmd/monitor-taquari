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
_handle = HANDLE
_estados = {}
CHANNEL_URL = "https://www.youtube.com/" + HANDLE + "/streams"
PAGINAS_OFICIAIS = {
    "3": "https://valevivo.app/camera-ao-vivo/camera-teste-lajeado-encantado/",
    "5": "https://valevivo.app/camera-ao-vivo/vista-da-casa-do-morro-para-o-rio-taquari-e-estrela-camera-em-cruzeiro-do-sul/",
    "13": "https://valevivo.app/camera-ao-vivo/13-vista-de-arroio-do-meio-lajeado-estrela-e-teutonia/",
    "15": "https://valevivo.app/camera-ao-vivo/15-barragem-eclusa-de-bom-retiro-do-sul/"
}
TTL = 1800
_lock = threading.Lock()
_cache = []
_atualizado = 0.0
_channel_id = None
_uploads_id = None
SEARCH_TTL = 7200
_last_search = None
_search_ids = []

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


def _listar_canal(key):
    global _channel_id, _uploads_id, _last_search, _search_ids
    if not _channel_id:
        data = _api("channels", key, part="id,contentDetails", forHandle=_handle)
        items = data.get("items", [])
        if len(items) != 1:
            raise RuntimeError("Canal oficial nao localizado")
        _channel_id = items[0]["id"]
        _uploads_id = items[0].get("contentDetails", {}).get("relatedPlaylists", {}).get("uploads")

    # Revalidate previously discovered streams even if search omits them.
    ids = {x["video_id"] for x in _cache if x.get("video_id")}
    ids.update(_search_ids)
    if _last_search is None or time.monotonic() - _last_search >= SEARCH_TTL:
        _last_search = time.monotonic()
        try:
            novos = set()
            token = None
            for _ in range(2):
                params = dict(part="snippet", channelId=_channel_id,
                              type="video", eventType="live", maxResults=50)
                if token:
                    params["pageToken"] = token
                data = _api("search", key, **params)
                novos.update(x.get("id", {}).get("videoId", "") for x in data.get("items", []))
                token = data.get("nextPageToken")
                print("[CAMERAS] Pesquisa:", len(data.get("items", [])),
                      "proxima pagina:", bool(token), flush=True)
                if not token:
                    break
            _search_ids = list(novos)
            ids.update(novos)
        except RuntimeError as exc:
            print("[CAMERAS] Pesquisa:", str(exc), flush=True)

    # Low-quota complementary discovery, including older live broadcasts.
    if _uploads_id:
        token = None
        for _ in range(4):
            params = dict(part="snippet,contentDetails", playlistId=_uploads_id,
                          maxResults=50)
            if token:
                params["pageToken"] = token
            try:
                data = _api("playlistItems", key, **params)
            except RuntimeError as exc:
                print("[CAMERAS] Uploads:", str(exc), flush=True)
                break
            for entry in data.get("items", []):
                title = entry.get("snippet", {}).get("title", "")
                if _identificar(title):
                    ids.add(entry.get("contentDetails", {}).get("videoId", ""))
            token = data.get("nextPageToken")
            if not token:
                break

    ids = sorted(v for v in ids if re.fullmatch(r"[A-Za-z0-9_-]{11}", v))
    print("[CAMERAS] IDs candidatos:", len(ids), flush=True)
    validos = []
    for i in range(0, len(ids), 50):
        data = _api("videos", key, part="snippet,status,liveStreamingDetails",
                    id=",".join(ids[i:i+50]))
        for v in data.get("items", []):
            snippet = v.get("snippet", {})
            status = v.get("status", {})
            live = v.get("liveStreamingDetails", {})
            cid = _identificar(snippet.get("title", ""))
            if not cid or snippet.get("channelId") != _channel_id:
                continue
            if (snippet.get("liveBroadcastContent") != "live"
                    or live.get("actualEndTime")
                    or status.get("embeddable") is not True):
                print("[CAMERAS] Descartada:", cid, snippet.get("title", ""),
                      "live:", snippet.get("liveBroadcastContent"),
                      "embed:", status.get("embeddable"),
                      "encerrada:", bool(live.get("actualEndTime")), flush=True)
                continue
            validos.append(v)
    return validos


def _listar(key):
    global _channel_id, _uploads_id, _last_search, _search_ids, _handle
    validos = {}
    erros = []
    sucesso = False
    for handle in (HANDLE, "@AHoraOficial"):
        _handle = handle
        _channel_id, _uploads_id, _last_search, _search_ids = _estados.get(
            handle, (None, None, None, []))
        try:
            videos = _listar_canal(key)
            sucesso = True
            print("[CAMERAS] Canal:", handle, "validas:", len(videos), flush=True)
            for video in videos:
                validos[video["id"]] = video
        except RuntimeError as exc:
            erros.append(str(exc))
            print("[CAMERAS] Canal:", handle, str(exc), flush=True)
        finally:
            _estados[handle] = (_channel_id, _uploads_id, _last_search, _search_ids)
    if not sucesso:
        raise RuntimeError("; ".join(erros))
    # Prefer the previously confirmed stream if both channels carry the same camera.
    anteriores = {x["id"]: x.get("video_id") for x in _cache}
    grupos = {}
    for v in validos.values():
        cid = _identificar(v["snippet"]["title"])
        grupos.setdefault(cid, []).append(v)
    resultado = []
    for cid, grupo in grupos.items():
        anterior = next((v for v in grupo if v["id"] == anteriores.get(cid)), None)
        if anterior:
            resultado.append(anterior)
        else:
            resultado.extend(grupo)
    return resultado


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
            item = dict(camera, fonte="Vale Vivo 24h", pagina=PAGINAS_OFICIAIS.get(cid, CHANNEL_URL),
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
