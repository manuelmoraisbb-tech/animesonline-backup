#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
backup_v2.py - BACKUP v2 do teu site animesonline.cloud
So biblioteca padrao. Funciona com v1 (Dooplay) + v2 (AnimeQ) + qualquer CDN.

  python backup_v2.py local v2.zip -o backup.json
  python backup_v2.py local ./paginas/ -o backup.json
  python backup_v2.py site -o backup.json
  python backup_v2.py site --max-paginas 0 -o backup.json   # 0 = ate acabar
  python backup_v2.py ver backup.json
  python backup_v2.py links backup.json -o links.csv
"""
import argparse, email, gzip, html, json, re, sys, time, zipfile
from email import policy
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlparse, unquote
from urllib.request import Request, urlopen
from urllib.error import HTTPError

BASE = "https://animesonline.cloud"
UA = ("Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0 Mobile Safari/537.36")

# ---------- VIDEO UNIVERSAL ----------
# pega TUDO: mp4, m3u8, mpd, webm, mkv, mov, flv - com ou sem query string
RE_MEDIA = re.compile(
    r"https?://[^\s\"'<>\\()]+?\.(?:mp4|m3u8|mpd|webm|mkv|mov|flv)"
    r"(?:\?[^\s\"'<>\\()]*)?", re.I)
# jwplayer / players embrulhados
RE_JW = re.compile(r"https?://animesonline\.cloud/jwplayer\?source=([^&\s\"'<>]+)", re.I)
# iframe / embed generico
RE_IFRAME = re.compile(r'<iframe[^>]+src=["\']([^"\']+)', re.I)
RE_SOURCE = re.compile(r'<source[^>]+src=["\']([^"\']+)', re.I)
RE_VIDEO_SRC = re.compile(r'<video[^>]+src=["\']([^"\']+)', re.I)
# qualquer data-* que pareca URL de video
RE_DATA_URL = re.compile(r'data-(?:server|src|url|video|file)[^=]*=["\'](https?://[^"\']+)', re.I)
RE_CR = re.compile(r"https?://(?:www\.)?crunchyroll\.com[^\s\"'<>\\()]+", re.I)
RE_EP = re.compile(r"(?:epis[oó]dio|episode|ep\.?)[\s:#-]*(\d+(?:\.\d+)?)", re.I)

def limpar(t): return html.unescape(t or "").replace("\\/", "/")
def sem_tags(x): return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", x or "")).strip()
def limpa_url(u): return (u or "").strip().rstrip("\\.,;)'\"").replace("&amp;", "&")
def num(x):
    try:
        f = float(x); return int(f) if f.is_integer() else f
    except Exception: return x
def cdn_de(u):
    try: return urlparse(u).hostname or ""
    except Exception: return ""
def tipo_video(u):
    low = u.lower()
    if ".m3u8" in low: return "m3u8"
    if ".mpd" in low: return "mpd"
    if ".webm" in low: return "webm"
    if ".mkv" in low: return "mkv"
    if ".mp4" in low: return "mp4"
    if "jwplayer" in low: return "jwplayer"
    if "/embed/" in low or "/player/" in low or "iframe" in low: return "embed"
    return "outro"

def extrair_todos_videos(t):
    """Retorna lista dedup de {tipo, cdn, url, origem} - QUALQUER CDN"""
    t2 = limpar(t)
    achados = []  # (url, origem)
    # 1. jwplayer - desembrulha e guarda os 2: o player e o mp4 dentro
    for m in RE_JW.finditer(t2):
        achados.append((limpa_url(m.group(0)), "jwplayer"))
        achados.append((limpa_url(unquote(m.group(1))), "jwplayer-interno"))
    # 2. <source src> e <video src> - AnimeQ v2
    for m in RE_SOURCE.finditer(t2): achados.append((limpa_url(m.group(1)), "source-tag"))
    for m in RE_VIDEO_SRC.finditer(t2): achados.append((limpa_url(m.group(1)), "video-tag"))
    # 3. <iframe src>
    for m in RE_IFRAME.finditer(t2):
        u = limpa_url(m.group(1))
        if u.startswith("http") and "cloudflare" not in u.lower() and "google.com/recaptcha" not in u.lower():
            achados.append((u, "iframe"))
    # 4. data-server / data-src etc
    for m in RE_DATA_URL.finditer(t2): achados.append((limpa_url(m.group(1)), "data-attr"))
    # 5. Qualquer URL de media solta no HTML / JS
    for m in RE_MEDIA.finditer(t2): achados.append((limpa_url(m.group(0)), "media-solta"))

    # dedup + limpa lixo
    vistos, out = set(), []
    for url, origem in achados:
        if not url.startswith("http"): continue
        low = url.lower()
        # ignora imagens, css, js, thumbs
        if low.endswith((".jpg", ".jpeg", ".png", ".webp", ".gif", ".css", ".js", ".svg")): continue
        if "cloudflare" in low or "recaptcha" in low or "googletagmanager" in low: continue
        # normaliza para dedup (tira nocache)
        chave = url.split("?nocache")[0].split("&nocache")[0]
        if chave in vistos: continue
        vistos.add(chave)
        out.append({"tipo": tipo_video(url), "cdn": cdn_de(url), "url": url, "origem": origem})
    # ordena: mp4/m3u8 primeiro, depois resto
    ordem = {"mp4": 0, "m3u8": 1, "mpd": 2, "webm": 3, "mkv": 4, "jwplayer": 5, "embed": 6}
    out.sort(key=lambda x: ordem.get(x["tipo"], 9))
    return out

# ---------- HTTP ----------
def pedir(url):
    req = Request(url, headers={"User-Agent": UA, "Accept": "text/html,application/xhtml+xml"})
    try:
        r = urlopen(req, timeout=25); status = r.status
    except HTTPError as e:
        r, status = e, e.code
    raw = r.read()
    if (r.headers.get("Content-Encoding") or "").lower() == "gzip":
        try: raw = gzip.decompress(raw)
        except Exception: pass
    return status, raw.decode("utf-8", "replace")

def baixar(url):
    s, t = pedir(url)
    if s >= 400: raise Exception(f"HTTP {s} em {url}")
    return t

# ---------- ler MHTML ----------
def texto_de_bytes(raw):
    if raw[:300].lstrip().startswith(b"From:") and b"MIME-Version" in raw[:2000]:
        out = []
        for p in email.message_from_bytes(raw, policy=policy.default).walk():
            loc = p.get("Content-Location")
            if loc and not str(loc).startswith("cid:"): out.append(str(loc))
            if p.get_content_maintype() == "text" or p.get_content_type() in ("application/javascript", "application/json"):
                out.append((p.get_payload(decode=True) or b"").decode(p.get_content_charset() or "utf-8", "replace"))
        return "\n".join(out)
    return raw.decode("utf-8", "replace")

def url_original(t):
    m = re.search(r"Snapshot-Content-Location:\s*(\S+)", t)
    if m: return m.group(1).strip()
    m = re.search(r'<meta[^>]+property=["\']og:url["\'][^>]+content=["\']([^"\']+)', t, re.I)
    if m: return m.group(1)
    m = re.search(r'<link[^>]+rel=["\']canonical["\'][^>]+href=["\']([^"\']+)', t, re.I)
    return m.group(1) if m else ""

def titulo(t):
    m = re.search(r"<title>([^<]+)</title>", t, re.I)
    return html.unescape(m.group(1)).strip() if m else ""

def meta(t, nome):
    m = re.search(rf'<meta[^>]+(?:property|name)=["\']{re.escape(nome)}["\'][^>]+content=["\']([^"\']+)', t, re.I)
    return html.unescape(m.group(1)).strip() if m else ""

def crunchyroll_em(t):
    m = RE_CR.search(limpar(t))
    return limpa_url(m.group(0)) if m else ""

def detectar_audio(texto, url, nome):
    hay = (texto + " " + url + " " + nome).lower()
    if "dublado" in hay: return "dublado"
    if "legendado" in hay: return "legendado"
    if "dual" in hay or "dublado e legendado" in hay: return "dual"
    return ""

# ---------- parsing generos / info ----------
def extrair_generos(t):
    gens = []
    # 1. tags AnimeQ: <ul class="...animeq-hero-tags"><li><a>Nome</a>
    for m in re.finditer(r'animeq-hero-tags.*?</ul>', t, re.I | re.S):
        for g in re.findall(r'<a[^>]*>([^<]+)</a>', m.group(0)):
            g = sem_tags(g)
            if g and g not in gens: gens.append(g)
    # 2. links /genero/ /genre/ /tag/ /categoria/
    for m in re.finditer(r'href=["\']https?://[^"\']+/(?:genero|genre|tag|categoria|category)/[^"\']+["\'][^>]*>([^<]+)</a>', t, re.I):
        g = sem_tags(m.group(1))
        if g and g not in gens and len(g) < 40: gens.append(g)
    # 3. <span class="genre"> / .genres
    for m in re.finditer(r'class=["\'][^"\']*(?:genre|genero)[^"\']*["\'][^>]*>([^<]+)<', t, re.I):
        g = sem_tags(m.group(1))
        if g and g not in gens: gens.append(g)
    return gens

def extrair_info(t):
    info = {}
    texto = sem_tags(t)
    # Ano
    m = re.search(r"Ano de Lan[çc]amento:\s*(\d{4})", texto, re.I)
    if m: info["ano"] = m.group(1)
    else:
        m = re.search(r"\b(19|20)\d{2}\b", texto)
        if m: info["ano"] = m.group(0)
    # Status
    for pat, label in [(r"Status:\s*([^\n|]+)", "status"), (r"Em exibi[çc][aã]o", "status"), (r"Conclu[íi]do", "status")]:
        m = re.search(pat, texto, re.I)
        if m:
            info["status"] = sem_tags(m.group(1) if m.lastindex else m.group(0))[:40]
            break
    # Tipo: TV / Filme / OVA / ONA / Especial
    for palavra in ["TV", "Filme", "Movie", "OVA", "ONA", "Especial", "Special"]:
        if re.search(rf"\b{palavra}\b", texto, re.I):
            info["tipo_detectado"] = palavra; break
    # Avaliacao / nota
    m = re.search(r"(?:Nota|Rating|Pontua[çc][aã]o)[:\s]*([0-9][.,][0-9]|[0-9]/10)", texto, re.I)
    if m: info["avaliacao"] = m.group(1)
    # Temporada
    m = re.search(r"Temporada[:\s]*([^\n|]+)", texto, re.I)
    if m: info["temporada"] = sem_tags(m.group(1))[:30]
    return info

# ---------- parsing episodios ----------
class ParserEps(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True); self.eps=[]; self._a=None
    def handle_starttag(self, tag, attrs):
        a=dict(attrs)
        if tag=="a" and a.get("href") and "/episodio/" in a["href"]:
            self._a=[a["href"], [], a.get("title") or ""]
        elif tag=="img" and self._a is not None and a.get("alt"):
            self._a[1].append(a["alt"])
    def handle_data(self, d):
        if self._a is not None: self._a[1].append(d)
    def handle_endtag(self, tag):
        if tag=="a" and self._a:
            href, buf, title = self._a
            texto = sem_tags(" ".join(buf) or title)
            m = RE_EP.search(texto) or RE_EP.search(href)
            n = num(m.group(1)) if m else None
            url = urljoin(BASE, href).split("#")[0].rstrip("/")
            if "/feed" in url or "#respond" in url: self._a=None; return
            if n is not None and url not in [e["url"] for e in self.eps]:
                self.eps.append({"episodio": n, "nome": texto or f"Episodio {n}", "url": url})
            self._a=None

def parse_anime(t, origem):
    url = url_original(t) or origem
    tt = titulo(t).replace(" Online", "").strip()
    nome = re.sub(r"\s+Dublado.*$", " Dublado", tt).strip() or tt
    nome = re.sub(r"\s+Legendado.*$", " Legendado", nome).strip() or nome
    sinopse = meta(t, "og:description") or meta(t, "description") or ""
    m = re.search(r"Sinopse[:\s]*(.{60,2000})", sem_tags(t), re.I | re.S)
    if m: sinopse = m.group(1).strip()[:2000]
    p = ParserEps()
    try: p.feed(t)
    except Exception: pass
    eps = sorted(p.eps, key=lambda e: (e["episodio"] is None, e["episodio"] or 0))
    for e in eps: e.update({"imagem":"", "data":"", "crunchyroll":"", "videos":[], "mp4":None, "player":None})
    info = extrair_info(t)
    return {"nome": nome,
            "slug": urlparse(url).path.strip("/").rsplit("/",1)[-1],
            "tipo": info.get("tipo_detectado", "TV"),
            "audio": detectar_audio(t, url, tt),
            "ano": info.get("ano", ""),
            "status": info.get("status", ""),
            "temporada": info.get("temporada", ""),
            "avaliacao": info.get("avaliacao", ""),
            "url": url,
            "poster": meta(t, "og:image"),
            "descricao": sinopse,
            "generos": extrair_generos(t),
            "tags": extrair_generos(t),
            "info": info,
            "detalhado": True,
            "links_externos": {"crunchyroll": crunchyroll_em(t), "oficial": ""},
            "episodios": eps}

def parse_episodio(t, origem):
    url = url_original(t) or origem
    tt = titulo(t); m = RE_EP.search(tt); n = num(m.group(1)) if m else None
    if n is None: n = num(RE_EP.search(url).group(1)) if RE_EP.search(url) else None
    nome_anime = re.sub(r"\s+Dublado\s+Epis[óo]dio.*$", "", tt, flags=re.I).strip()
    nome_anime = re.sub(r"\s+Legendado\s+Epis[óo]dio.*$", "", nome_anime, flags=re.I).strip()
    nome_anime = re.sub(r"\s+[—–-]\s+Epis[óo]dio.*$", "", nome_anime, flags=re.I).strip()
    videos = extrair_todos_videos(t)
    mp4 = next((v["url"] for v in videos if v["tipo"] == "mp4"), None)
    player = next((v["url"] for v in videos if v["tipo"] in ("jwplayer", "embed")), None)
    # nome do episodio completo: "Episodio 02 - De-me Mais um Dia" vem de data-post-episode
    m2 = re.search(r'data-post-episode=["\']([^"\']+)', t)
    nome_ep = m2.group(1) if m2 else tt
    return nome_anime, {"episodio": n, "nome": nome_ep, "url": url,
        "imagem": meta(t, "og:image"), "data": "", "crunchyroll": crunchyroll_em(t),
        "videos": videos, "mp4": mp4, "player": player}

def juntar(animes, nome_anime, ep):
    chave=None
    for k,v in animes.items():
        if v["nome"].lower() in nome_anime.lower() or nome_anime.lower() in v["nome"].lower():
            chave=k; break
    if chave is None:
        chave = BASE+"/anime/"+nome_anime.lower().replace(" ","-")
        animes[chave]={"nome": nome_anime, "slug": nome_anime.lower().replace(" ","-"),
            "tipo":"TV","audio":"dublado","ano":"","status":"","temporada":"","avaliacao":"",
            "url":chave,"poster":ep["imagem"],"descricao":"","generos":[],"tags":[],
            "info":{},"detalhado":False,
            "links_externos":{"crunchyroll":"","oficial":""},"episodios":[]}
    ja={e["url"]:e for e in animes[chave]["episodios"]}
    if ep["url"] in ja:
        antigo = ja[ep["url"]]
        # funde videos sem duplicar
        urls_vistos = {v["url"] for v in antigo.get("videos", [])}
        for v in ep.get("videos", []):
            if v["url"] not in urls_vistos: antigo["videos"].append(v)
        for k,v in ep.items():
            if v and k != "videos": antigo[k]=v
        if not antigo.get("mp4"): antigo["mp4"]=ep.get("mp4")
        if not antigo.get("player"): antigo["player"]=ep.get("player")
    else:
        animes[chave]["episodios"].append(ep)

# ---------- deteccao de proxima pagina ----------
def tem_proxima(t, pagina_atual):
    """True se ainda houver botao de proxima pagina"""
    low = t.lower()
    # 1. <link rel="next">
    if 'rel="next"' in low or "rel='next'" in low: return True
    # 2. class next / pagination
    if re.search(r'class=["\'][^"\']*\bnext\b', low): return True
    # 3. texto "Proxima" / "Next" / "›" / "→" num <a>
    if re.search(r'<a[^>]+>(?:\s*(?:pr[óo]xima|next|seguinte)\s*|[^<]*›[^<]*|[^<]*→[^<]*)</a>', t, re.I): return True
    # 4. /anime/page/{N+1} linkado na pagina
    prox = f"/anime/page/{pagina_atual+1}"
    if prox in t: return True
    return False

# ---------- modo LOCAL ----------
def cmd_local(a):
    entradas=[]
    for src in a.entradas:
        p=Path(src)
        if p.is_dir():
            for f in sorted(p.rglob("*")):
                if f.is_file() and f.suffix.lower() in (".txt",".html",".mhtml",".htm"):
                    entradas.append((str(f), texto_de_bytes(f.read_bytes())))
        elif p.is_file() and p.suffix.lower()==".zip":
            with zipfile.ZipFile(p) as z:
                for n in z.namelist():
                    if n.lower().endswith((".txt",".html",".mhtml",".htm")):
                        entradas.append((n, texto_de_bytes(z.read(n))))
        elif p.is_file():
            entradas.append((str(p), texto_de_bytes(p.read_bytes())))
    animes={}
    for nome, texto in entradas:
        url=url_original(texto)
        if "/episodio/" in url:
            na, ep = parse_episodio(texto, nome); juntar(animes, na, ep)
            print(f"  ep {ep['episodio']}: {na} -> {len(ep['videos'])} video(s)")
        elif "/anime/" in url and "/page/" not in url:
            an=parse_anime(texto, nome)
            if an["url"] in animes:
                old=animes[an["url"]]; por={e["url"]:e for e in old["episodios"]}
                for e in an["episodios"]:
                    if e["url"] in por: e.update({k:v for k,v in por[e["url"]].items() if v})
                old.update({k:v for k,v in an.items() if v or k=="episodios"}); animes[an["url"]]=old
            else: animes[an["url"]]=an
            print(f"  anime: {an['nome']} ({len(an['episodios'])} eps) generos={an['generos'][:3]} audio={an['audio']}")
        elif "/anime" in url:
            # pagina de lista - extrai slugs para o backup saber que existem
            for m in re.finditer(r'href=["\'](https?://animesonline\.cloud/anime/[^"\']+)', texto):
                u = m.group(1).split("#")[0].split("?")[0].rstrip("/")
                if "/page/" in u or "/feed" in u: continue
                slug = u.rsplit("/",1)[-1]
                if slug and slug not in [x["slug"] for x in animes.values()]:
                    print(f"  lista: achou anime {slug} (so na lista, sem pagina detalhada)")
    salvar(animes, a.o)

# ---------- modo SITE ----------
def cmd_site(a):
    animes={}
    # Fase 1: varrer o catalogo pagina por pagina ate nao haver proxima
    pagina = 1
    vistos_pagina = set()
    print(f"Backup do catalogo {BASE}/anime ...")
    while True:
        if a.max_paginas and pagina > a.max_paginas: break
        url_lista = BASE+"/anime" if pagina == 1 else f"{BASE}/anime/page/{pagina}"
        try:
            t = baixar(url_lista)
        except Exception as e:
            print(f"  [erro] lista pag {pagina}: {e}"); break
        # extrai animes da lista
        slugs=set()
        for m in re.finditer(r'href=["\'](https?://animesonline\.cloud/anime/[^"\']+)', t):
            u = m.group(1).split("#")[0].split("?")[0].rstrip("/")
            if "/page/" in u or "/feed" in u: continue
            slugs.add(u)
        slugs = sorted(slugs - vistos_pagina)
        print(f"  lista pag {pagina}: {len(slugs)} animes novos")
        if not slugs and pagina > 1:
            print("  lista vazia - fim do catalogo"); break
        vistos_pagina.update(slugs)
        # Fase 2: detalhe de cada anime da pagina
        for u in slugs:
            try:
                ta = baixar(u); time.sleep(a.delay)
                an = parse_anime(ta, u)
                if an["url"] in animes:
                    old=animes[an["url"]]; por={e["url"]:e for e in old["episodios"]}
                    for e in an["episodios"]:
                        if e["url"] in por: e.update({k:v for k,v in por[e["url"]].items() if v})
                    old.update({k:v for k,v in an.items() if v or k=="episodios"})
                else: animes[an["url"]]=an
                print(f"    {an['nome']} ({len(an['episodios'])} eps) {an['audio']} {an['generos'][:2]}")
            except Exception as e:
                print(f"    [erro] {u}: {e}")
        salvar(animes, a.o)
        # Fase 3: ainda ha proxima?
        if not tem_proxima(t, pagina):
            print(f"  Sem botao proxima na pag {pagina} - fim do catalogo")
            break
        pagina += 1
        time.sleep(a.delay)
    # Fase 4: videos dos episodios (so os que ainda nao tem video)
    print(f"\nFase videos: a abrir episodios...")
    for an in list(animes.values()):
        for e in an["episodios"]:
            if e.get("videos"): continue
            try:
                te = baixar(e["url"]); time.sleep(a.delay)
                _, ep2 = parse_episodio(te, e["url"])
                e["videos"]=ep2["videos"]; e["mp4"]=ep2["mp4"]; e["player"]=ep2["player"]
                if ep2["videos"]: print(f"  {an['nome']} ep {e['episodio']}: {len(ep2['videos'])} video(s)")
            except Exception as ex:
                print(f"  [erro ep] {e['url']}: {ex}")
        salvar(animes, a.o)
    salvar(animes, a.o)

def salvar(animes, saida):
    lista=sorted(animes.values(), key=lambda x: x["nome"].lower())
    for an in lista: an["episodios"].sort(key=lambda e: (e["episodio"] is None, e["episodio"] or 0))
    db={"site":BASE,"backup_em":time.strftime("%Y-%m-%d %H:%M:%S"),
        "total_animes":len(lista),
        "total_episodios":sum(len(x["episodios"]) for x in lista),
        "total_videos":sum(len(e.get("videos",[])) for x in lista for e in x["episodios"]),
        "animes":lista}
    Path(saida).write_text(json.dumps(db, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nBACKUP guardado em {saida}: {db['total_animes']} animes, {db['total_episodios']} eps, {db['total_videos']} videos")

def cmd_ver(a):
    db=json.loads(Path(a.ficheiro).read_text(encoding="utf-8"))
    print(f"Site: {db.get('site')} | Backup: {db.get('backup_em')}")
    print(f"Animes: {db.get('total_animes')} | Eps: {db.get('total_episodios')} | Videos: {db.get('total_videos')}\n")
    for an in db["animes"]:
        print(f"- {an['nome']} | {an.get('audio')} | {an.get('ano')} | {an.get('status')} | generos={an.get('generos')} | {len(an['episodios'])} eps | Crunchyroll={an.get('links_externos',{}).get('crunchyroll') or '-'}")
        for e in an["episodios"][:2]:
            print(f"    ep {e['episodio']}: {len(e.get('videos',[]))} video(s) -> {[v['cdn']+':'+v['tipo'] for v in e.get('videos',[])]}")

def cmd_links(a):
    db=json.loads(Path(a.ficheiro).read_text(encoding="utf-8"))
    linhas=["anime,episodio,url_pagina,tipo_video,cdn,url_video,crunchyroll"]
    for an in db["animes"]:
        for e in an["episodios"]:
            if not e.get("videos"):
                linhas.append(f"\"{an['nome']}\",{e['episodio']},{e['url']},,,,{e.get('crunchyroll') or ''}")
            for v in e.get("videos", []):
                linhas.append(f"\"{an['nome']}\",{e['episodio']},{e['url']},{v['tipo']},{v['cdn']},{v['url']},{e.get('crunchyroll') or ''}")
    Path(a.o).write_text("\n".join(linhas), encoding="utf-8")
    print(f"CSV guardado em {a.o} ({len(linhas)-1} linhas)")

def main():
    ap=argparse.ArgumentParser(description="Backup v2 - universal, catalogo completo")
    sub=ap.add_subparsers(dest="cmd", required=True)
    s=sub.add_parser("local", help="Backup de MHTML/HTML/zip guardados")
    s.add_argument("entradas", nargs="+"); s.add_argument("-o", default="backup.json"); s.set_defaults(f=cmd_local)
    s=sub.add_parser("site", help="Backup do site: catalogo todo ate acabar a proxima")
    s.add_argument("--max-paginas", type=int, default=0, help="0 = ate nao haver proxima")
    s.add_argument("--delay", type=float, default=1.0)
    s.add_argument("-o", default="backup.json"); s.set_defaults(f=cmd_site)
    s=sub.add_parser("ver", help="Ver resumo"); s.add_argument("ficheiro"); s.set_defaults(f=cmd_ver)
    s=sub.add_parser("links", help="Backup -> CSV"); s.add_argument("ficheiro"); s.add_argument("-o", default="links.csv"); s.set_defaults(f=cmd_links)
    a=ap.parse_args(); a.f(a)

if __name__=="__main__": main()