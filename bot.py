#!/usr/bin/env python3
"""Drop bot: controlla capi e marche su negozi Shopify e avvisa su Telegram.

Avvisi:
  - capo in lista: taglia tornata disponibile, prezzo sceso, prezzo sotto il tuo massimo
  - marche: prodotti nuovi, prodotti appena messi in saldo, inizio dei saldi

Solo libreria standard di Python. Configurazione in config.json, memoria in state.json.
Variabili d'ambiente: TELEGRAM_TOKEN, TELEGRAM_CHAT_ID (senza: stampa gli avvisi a schermo).
"""
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

QUI = os.path.dirname(os.path.abspath(__file__))
CONFIG = os.path.join(QUI, "config.json")
STATE = os.path.join(QUI, "state.json")
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126 Safari/537.36"
MAX_RIGHE = 15  # righe massime per messaggio di marca
# I server di GitHub sono negli USA: senza questo cookie Shopify mostra i prezzi del mercato USA, non quelli italiani
COOKIE_IT = "localization=IT; cart_currency=EUR"


# ---------------------------------------------------------------- rete
def get_json(url, tentativi=3):
    # alcuni negozi (es. Nude Project) ignorano il cookie: forza il mercato italiano
    if "/products" in url and "country=" not in url:
        url += ("&" if "?" in url else "?") + "country=IT"
    for i in range(tentativi):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json", "Cookie": COOKIE_IT})
            with urllib.request.urlopen(req, timeout=25) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code == 404:
                raise
            err = e
        except Exception as e:  # rete, timeout, json
            err = e
        time.sleep(2 * (i + 1))
    raise err


CHAT = {"id": None}


def trova_chat(token):
    """Se il chat id non è impostato, lo prende dall'ultima persona che ha scritto /start al bot."""
    try:
        with urllib.request.urlopen(f"https://api.telegram.org/bot{token}/getUpdates", timeout=20) as r:
            upd = json.loads(r.read().decode()).get("result", [])
        for u in reversed(upd):
            msg = u.get("message") or {}
            if msg.get("chat", {}).get("type") == "private":
                return str(msg["chat"]["id"])
    except Exception as e:
        print("Non trovo il chat id:", e, file=sys.stderr)
    return None


CERVELLO_URL = "https://script.google.com/macros/s/AKfycbwvPNaTZ6P-V83P4-_UaMsSNh8fTQx5VsG5LMuWYbEHWN1AMWAJ5MfjGtv3lZWmsVjknA/exec"


def cervello(testo):
    """Copia l'avviso nella dashboard Cervello (card Drop-bot + notifica push). Serve il segreto CERVELLO_KEY."""
    key = os.environ.get("CERVELLO_KEY")
    if not key:
        return
    import re
    pulito = re.sub(r"<[^>]+>", "", testo).strip()
    righe = [r for r in pulito.splitlines() if r.strip()]
    titolo = (righe[0] if righe else "Drop-bot")[:110]
    corpo = "\n".join(righe[1:])[:1400]
    body = json.dumps({"fn": "pushBot", "k": key, "args": ["drop", titolo, corpo]}).encode()
    try:
        req = urllib.request.Request(CERVELLO_URL, data=body, headers={"Content-Type": "text/plain"})
        urllib.request.urlopen(req, timeout=30).read()
    except Exception as e:
        print("Errore Cervello:", e, file=sys.stderr)


def telegram(testo):
    cervello(testo)
    token = os.environ.get("TELEGRAM_TOKEN")
    chat = os.environ.get("TELEGRAM_CHAT_ID") or CHAT["id"]
    if not token or not chat:
        print("---- AVVISO (Telegram non configurato) ----\n" + testo + "\n")
        return
    data = urllib.parse.urlencode({
        "chat_id": chat, "text": testo[:4000], "parse_mode": "HTML",
        "disable_web_page_preview": "true",
    }).encode()
    try:
        urllib.request.urlopen(f"https://api.telegram.org/bot{token}/sendMessage", data=data, timeout=20)
    except Exception as e:
        print("Errore Telegram:", e, file=sys.stderr)


# ---------------------------------------------------------------- utilità
def esc(s):
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def euro(x):
    return f"{x:.2f}".replace(".", ",") + " €"


def prezzo(v):
    """Prezzo da products.json (stringa '76.00') o da .js (centesimi int)."""
    if v in (None, "", 0, "0"):
        return None
    if isinstance(v, int):
        return v / 100
    return float(v)


def base_url(url):
    p = urllib.parse.urlparse(url)
    return f"{p.scheme}://{p.netloc}"


def handle_da_url(url):
    path = urllib.parse.urlparse(url).path.rstrip("/")
    if "/products/" not in path:
        raise ValueError(f"Non è il link di un prodotto Shopify: {url}")
    return path.split("/products/")[1].split("/")[0]


def taglia(variante):
    """Il nome della taglia: la prima opzione che sembra una taglia, altrimenti il titolo."""
    titolo = variante.get("title") or ""
    for k in ("option1", "option2", "option3"):
        val = (variante.get(k) or "").strip()
        if val and (val.upper() in TAGLIE or val.replace(".", "").replace(",", "").isdigit()):
            return val
    return titolo


TAGLIE = {"XXXS", "XXS", "XS", "S", "M", "L", "XL", "XXL", "XXXL", "2XL", "3XL", "OS", "ONE SIZE", "U", "TU"}


# ---------------------------------------------------------------- capi in lista
def get_text(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*", "Cookie": COOKIE_IT})
    with urllib.request.urlopen(req, timeout=25) as r:
        return r.read().decode("utf-8")


def turbo_decode(testo):
    """Decodifica il formato 'turbo-stream' dei siti Shopify Hydrogen (es. Eme Studios)."""
    A = json.loads(testo.split("\n")[0])
    memo = {}

    def D(i):
        if not isinstance(i, int) or isinstance(i, bool):
            return i
        if i < 0:
            return None
        if i in memo:
            return memo[i]
        v = A[i]
        if isinstance(v, list):
            o = []
            memo[i] = o
            o.extend(D(x) for x in v)
        elif isinstance(v, dict):
            o = {}
            memo[i] = o
            for k, x in v.items():
                o[A[int(k[1:])]] = D(x)
        else:
            o = v
            memo[i] = o
        return o

    return D(0)


def leggi_shopify(url):
    sito, handle = base_url(url), handle_da_url(url)
    p = get_json(f"{sito}/products/{handle}.js")
    var = [{"id": str(v["id"]), "taglia": taglia(v), "disp": bool(v.get("available")),
            "prezzo": prezzo(v.get("price")), "link": f"{url}?variant={v['id']}"} for v in p.get("variants", [])]
    return p.get("title", handle), var


def leggi_eme(url):
    path = urllib.parse.urlparse(url).path.rstrip("/")
    dati = turbo_decode(get_text(f"{base_url(url)}{path}.data"))
    p = None
    for chiave, val in dati.items():
        if chiave.endswith("product/[handle]/layout") and isinstance(val, dict):
            p = (val.get("data") or {}).get("productDetail")
    if not p:
        raise ValueError("struttura Eme cambiata: dettaglio prodotto non trovato")
    var = [{"id": str(v["variantId"]).split("/")[-1], "taglia": v.get("value", "?"),
            "disp": bool(v.get("availableForSale")), "prezzo": float(v["price"]["amount"]), "link": url}
           for v in p.get("variantOptions", [])]
    return p.get("title", path), var


def leggi_zara(url):
    pulito = url.split("?")[0]
    j = get_json(pulito + "?ajax=true")
    p = j["product"]
    colori = p["detail"]["colors"]
    var = []
    for c in colori:
        for s in c.get("sizes", []):
            nome_t = s.get("name", "?")
            etichetta = f"{nome_t} ({c.get('name', '')})" if len(colori) > 1 else nome_t
            var.append({"id": f"zara-{s.get('sku') or (c.get('id'), s.get('id'))}", "taglia": nome_t,
                        "etichetta": etichetta,
                        "disp": s.get("availability") in ("in_stock", "low_on_stock"),
                        "prezzo": (s.get("price") or c.get("price") or 0) / 100, "link": pulito})
    return p.get("name", "Zara").title(), var


def leggi_prodotto(url):
    host = urllib.parse.urlparse(url).netloc
    if "zara.com" in host:
        return leggi_zara(url)
    if "emestudios.com" in host:
        return leggi_eme(url)
    return leggi_shopify(url.split("?")[0])


def controlla_capo(item, stato, taglie_default=()):
    url = item["url"]
    nome, varianti = leggi_prodotto(url)
    if not varianti:
        raise ValueError("nessuna taglia trovata")
    vogliate = {t.upper() for t in item.get("taglie", taglie_default)}  # vuoto = tutte
    pmax = item.get("prezzo_max")
    avvisi = []
    mem = stato.setdefault("capi", {})

    for v in varianti:
        t = v["taglia"]
        if vogliate and t.upper() not in vogliate:
            continue
        key = v["id"]
        ora = {"disp": v["disp"], "prezzo": v["prezzo"]}
        prima = mem.get(key)
        mem[key] = ora | {"sotto_max": bool(pmax and ora["prezzo"] and ora["prezzo"] <= pmax)}
        if prima is None:
            continue  # prima volta: solo memorizzo
        link = f'<a href="{v["link"]}">{esc(nome)} – taglia {esc(v.get("etichetta", t))}</a>'
        righe = []
        solo_sconti = item.get("solo_sconti")
        if solo_sconti:
            pass
        elif ora["disp"] and not prima["disp"]:
            righe.append(f"🔥 <b>TORNATA DISPONIBILE</b> a {euro(ora['prezzo'])}")
        elif not ora["disp"] and prima["disp"]:
            righe.append("⚫ Esaurita di nuovo")
        if ora["prezzo"] and prima["prezzo"] and ora["prezzo"] < prima["prezzo"] - 0.009:
            sconto = round(100 * (1 - ora["prezzo"] / prima["prezzo"]))
            dispo = "disponibile ✅" if ora["disp"] else "ancora esaurita ❌"
            righe.append(f"💸 <b>Prezzo sceso</b> del {sconto}%: {euro(prima['prezzo'])} → <b>{euro(ora['prezzo'])}</b> ({dispo})")
        if mem[key]["sotto_max"] and not prima.get("sotto_max"):
            righe.append(f"🎯 Sotto il tuo prezzo massimo di {euro(pmax)}")
        if righe:
            avvisi.append("\n".join(righe) + f"\n{link}")
    return avvisi


# ---------------------------------------------------------------- marche
def catalogo(sito, max_pagine=20):
    prodotti = []
    for pagina in range(1, max_pagine + 1):
        dati = get_json(f"{sito}/products.json?limit=250&page={pagina}")
        lotto = dati.get("products", [])
        prodotti += lotto
        if len(lotto) < 250:
            break
        time.sleep(1)
    return prodotti


def info_prodotto(p, taglie=()):
    varianti = p.get("variants", [])
    if taglie:
        mie = [v for v in varianti if taglia(v).upper() in taglie]
        # prodotti senza taglie (accessori, taglia unica) restano inclusi
        if mie or any(taglia(v).upper() in TAGLIE - {"OS", "ONE SIZE", "U", "TU"} for v in varianti):
            varianti = mie
    prezzi = [prezzo(v.get("price")) for v in varianti if prezzo(v.get("price"))]
    barrati = [prezzo(v.get("compare_at_price")) for v in varianti]
    in_saldo = any(b and pr and b > pr + 0.009 for b, pr in zip(barrati, prezzi))
    return {
        "nome": p.get("title", p.get("handle")),
        "tipo": p.get("product_type", ""),
        "prezzo": min(prezzi) if prezzi else None,
        "saldo": in_saldo,
        "disp": any(v.get("available") for v in varianti),
    }


def catalogo_eme(sito, pagine=()):
    """Eme Studios (Shopify Hydrogen): prodotti in vetrina letti dai dati .data delle pagine."""
    ora = {}
    for pg in [""] + list(pagine):
        dati = turbo_decode(get_text(f"{sito}{('/' + pg) if pg else ''}.data"))
        visti = set()

        def cammina(o, d=0):
            if not isinstance(o, (dict, list)) or id(o) in visti or d > 18:
                return
            visti.add(id(o))
            if isinstance(o, dict):
                if isinstance(o.get("handle"), str) and ("availableForSale" in o or o.get("priceRange")):
                    pr = float(((o.get("priceRange") or {}).get("minVariantPrice") or {}).get("amount") or 0) or None
                    cp = float(((o.get("compareAtPriceRange") or {}).get("minVariantPrice") or {}).get("amount") or 0) or None
                    ora[o["handle"]] = {"nome": o.get("title", o["handle"]), "prezzo": pr,
                                        "saldo": bool(cp and pr and cp > pr + 0.009),
                                        "disp": bool(o.get("availableForSale"))}
                for x in o.values():
                    cammina(x, d + 1)
            else:
                for x in o:
                    cammina(x, d + 1)

        cammina(dati)
    if not ora:
        raise ValueError("nessun prodotto trovato: forse il sito è cambiato")
    return ora


ASOS_TAGLIE = {"XS": "5183", "S": "4425", "M": "4413", "L": "5159", "XL": "5171", "XXL": "5123"}


def controlla_asos(marca, stato, taglie_default=()):
    """ASOS: una categoria (es. 7617 = maglioni e cardigan uomo), filtrata per taglia. Avvisa di novità e sconti forti."""
    cat = marca["categoria"]
    taglie = [t.upper() for t in marca.get("taglie", taglie_default)]
    ids_taglie = ",".join(ASOS_TAGLIE[t] for t in taglie if t in ASOS_TAGLIE)
    pmax = marca.get("prezzo_max") or 10 ** 6
    sconto_min = marca.get("sconto_min", 30)
    base = (f"https://www.asos.com/api/product/search/v2/categories/{cat}?store=IT&lang=it-IT&currency=EUR"
            f"&country=IT&sizeSchema=EU&sort=freshness" + (f"&size={ids_taglie}" if ids_taglie else ""))
    prodotti, offset = [], 0
    while offset < 4000:
        dati = get_json(f"{base}&offset={offset}&limit=200")
        lotto = dati.get("products", [])
        prodotti += lotto
        offset += 200
        if len(lotto) < 200 or offset >= dati.get("itemCount", 0):
            break
        time.sleep(1)
    if not prodotti:
        raise ValueError("ASOS non ha restituito prodotti")

    ora = {}
    for p in prodotti:
        pr = (p.get("price") or {})
        cur = (pr.get("current") or {}).get("value")
        prev = (pr.get("previous") or {}).get("value") or (pr.get("rrp") or {}).get("value")
        sconto = round(100 * (1 - cur / prev)) if cur and prev and prev > cur else 0
        ora[str(p["id"])] = {"n": p.get("name", "?"), "p": cur, "s": sconto, "u": p.get("url", "")}

    chiave = f"asos:{cat}"
    mem_tutte = stato.setdefault("marche", {})
    prima_volta = chiave not in mem_tutte
    mem = mem_tutte.setdefault(chiave, {})
    nome = marca.get("nome", "ASOS")
    nuovi, saldi = [], []
    for pid, i in ora.items():
        prec = mem.get(pid)
        if prec and prec.get("a") is not None:
            i["a"] = prec["a"]          # ricorda l'ultimo prezzo già avvisato
        if not i["p"] or i["p"] > pmax:
            continue
        link = f'<a href="https://www.asos.com/it/{i["u"]}">{esc(i["n"])}</a>'
        if prec is None:
            nuovi.append(f"• {link} – {euro(i['p'])}" + (f" (-{i['s']}%)" if i["s"] else ""))
        elif i["s"] >= sconto_min and (prec.get("s", 0) < sconto_min or i["p"] < (prec.get("p") or 0) * 0.9):
            # ASOS a volte alterna prezzo pieno e scontato: avvisa solo se è più basso dell'ultimo avviso
            gia = prec.get("a")
            if gia is None or i["p"] < gia * 0.9:
                saldi.append(f"• {link} – <b>{euro(i['p'])}</b> (-{i['s']}%)")
                i["a"] = i["p"]
    mem_tutte[chiave] = {pid: {k: i[k] for k in ("p", "s", "a") if k in i} for pid, i in ora.items()} | {
        pid: v for pid, v in mem.items() if pid not in ora}
    if prima_volta:
        return [f"✅ Ora controllo <b>{esc(nome)}</b>: {len(ora)} prodotti in M/L in memoria. "
                f"Ti avviso di novità e sconti da -{sconto_min}% sotto {euro(pmax)}."]
    avvisi = []
    if nuovi and marca.get("nuovi_prodotti", True):
        extra = f"\n…e altri {len(nuovi) - MAX_RIGHE}" if len(nuovi) > MAX_RIGHE else ""
        avvisi.append(f"🆕 <b>Nuovi su {esc(nome)}</b>\n" + "\n".join(nuovi[:MAX_RIGHE]) + extra)
    if saldi:
        extra = f"\n…e altri {len(saldi) - MAX_RIGHE}" if len(saldi) > MAX_RIGHE else ""
        avvisi.append(f"🏷️ <b>Sconti forti su {esc(nome)}</b>\n" + "\n".join(saldi[:MAX_RIGHE]) + extra)
    return avvisi


def controlla_zara_cat(marca, stato):
    """Zara: una categoria (es. 2432265 = maglieria uomo). Avvisa dei capi appena scontati e dell'inizio saldi."""
    cat = marca["categoria"]
    j = get_json(f"https://www.zara.com/it/it/category/{cat}/products?ajax=true")
    ora = {}
    for g in j.get("productGroups", []):
        for e in g.get("elements", []):
            for c in e.get("commercialComponents", []):
                if not c.get("name") or not c.get("price"):
                    continue
                seo = c.get("seo") or {}
                old = c.get("oldPrice")
                sconto = round(100 * (1 - c["price"] / old)) if old and old > c["price"] else 0
                ora[str(c["id"])] = {"n": c["name"].capitalize(), "p": c["price"] / 100, "s": sconto,
                                     "u": f"https://www.zara.com/it/it/{seo.get('keyword', '')}-p{seo.get('seoProductId', '')}.html"}
    if not ora:
        raise ValueError("Zara non ha restituito prodotti")
    chiave = f"zara:{cat}"
    mem_tutte = stato.setdefault("marche", {})
    prima_volta = chiave not in mem_tutte
    mem = mem_tutte.get(chiave, {})
    sconto_min = marca.get("sconto_min", 20)
    pmax = marca.get("prezzo_max") or 10 ** 6
    nome = marca.get("nome", "Zara")
    saldi = []
    for pid, i in ora.items():
        prec = mem.get(pid)
        if prec is None or i["p"] > pmax or i["s"] < sconto_min:
            continue
        if prec.get("s", 0) < sconto_min or i["p"] < prec.get("p", 0) * 0.9:
            saldi.append(f'• <a href="{i["u"]}">{esc(i["n"])}</a> – <b>{euro(i["p"])}</b> (-{i["s"]}%)')
    n_ora = sum(1 for i in ora.values() if i["s"] >= sconto_min)
    n_prima = sum(1 for v in mem.values() if v.get("s", 0) >= sconto_min)
    mem_tutte[chiave] = {pid: {"p": i["p"], "s": i["s"]} for pid, i in ora.items()} | {
        pid: v for pid, v in mem.items() if pid not in ora}
    if prima_volta:
        return [f"✅ Ora controllo <b>{esc(nome)}</b>: {len(ora)} prodotti. Ti avviso degli sconti da -{sconto_min}%."]
    avvisi = []
    if n_ora / len(ora) >= 0.3 and n_prima / len(ora) < 0.3:
        avvisi.append(f"🚨 <b>SALDI INIZIATI su {esc(nome)}</b>: {n_ora} capi scontati su {len(ora)}.\n{marca.get('sito', '')}")
        saldi = saldi[:5]
    if saldi:
        extra = f"\n…e altri {len(saldi) - MAX_RIGHE}" if len(saldi) > MAX_RIGHE else ""
        avvisi.append(f"🏷️ <b>In sconto su {esc(nome)}</b>\n" + "\n".join(saldi[:MAX_RIGHE]) + extra)
    return avvisi


def controlla_marca(marca, stato, taglie_default=()):
    if marca.get("tipo") == "asos":
        return controlla_asos(marca, stato, taglie_default)
    if marca.get("tipo") == "zara":
        return controlla_zara_cat(marca, stato)
    sito = marca["sito"].rstrip("/")
    nome_marca = marca.get("nome", sito)
    taglie = {t.upper() for t in marca.get("taglie", taglie_default)}
    eme = marca.get("tipo") == "eme"
    prodotti = [] if eme else catalogo(sito)
    mem_tutte = stato.setdefault("marche", {})
    prima_volta = sito not in mem_tutte
    mem = mem_tutte.setdefault(sito, {})
    if eme:  # la vetrina Eme non dà le taglie: "disponibile" = almeno una taglia
        ora = catalogo_eme(sito, marca.get("pagine", []))
    else:
        ora = {p["handle"]: info_prodotto(p, taglie) for p in prodotti if p.get("handle")}
    percorso = "product" if eme else "products"

    import re
    filtro_rientri = marca.get("rientri")  # es. "knit|sweater|cardigan": rientri M/L di questi prodotti
    nuovi, saldi, rientri = [], [], []
    for h, info in ora.items():
        prec = mem.get(h)
        if (filtro_rientri and prec is not None and not prec.get("disp") and info["disp"]
                and re.search(filtro_rientri, f'{info["nome"]} {info.get("tipo", "")}', re.I)):
            rientri.append(f'• <a href="{sito}/{"product" if eme else "products"}/{h}">{esc(info["nome"])}</a> – '
                           f'{euro(info["prezzo"]) if info["prezzo"] else "?"}')
        link = f'<a href="{sito}/{percorso}/{h}">{esc(info["nome"])}</a>'
        p = euro(info["prezzo"]) if info["prezzo"] else "?"
        if prec is None:
            if info["disp"]:
                nuovi.append(f"• {link} – {p}")
        elif not info["disp"]:
            pass  # niente avvisi di saldo su prodotti esauriti nelle tue taglie
        elif info["saldo"] and not prec.get("saldo"):
            saldi.append(f"• {link} – {euro(prec['prezzo']) if prec.get('prezzo') else '?'} → <b>{p}</b>")
        elif info["prezzo"] and prec.get("prezzo") and info["prezzo"] < prec["prezzo"] * 0.9:
            saldi.append(f"• {link} – {euro(prec['prezzo'])} → <b>{p}</b>")

    # i prodotti spariti restano in memoria: se ricompaiono non sono "nuovi"
    for h, info in ora.items():
        mem[h] = info
    quota = stato.setdefault("quota_saldi", {})
    n_saldo_ora = sum(1 for i in ora.values() if i["saldo"])
    n_saldo_prima = quota.get(sito, n_saldo_ora)
    quota[sito] = n_saldo_ora
    if prima_volta:
        return [f"✅ Ora controllo <b>{esc(nome_marca)}</b>: {len(ora)} prodotti in memoria. Da adesso ti avviso delle novità."]

    avvisi = []
    if ora and n_saldo_ora / len(ora) >= 0.3 and n_saldo_prima / max(len(ora), 1) < 0.3:
        avvisi.append(f"🚨 <b>SALDI INIZIATI su {esc(nome_marca)}</b>: {n_saldo_ora} prodotti scontati su {len(ora)}.\n{sito}")
        saldi = saldi[:5]  # non intasare la chat: bastano i primi
    if rientri:
        avvisi.append(f"🔥 <b>Tornati disponibili in {'/'.join(t for t in ('XXS', 'XS', 'S', 'M', 'L', 'XL', 'XXL') if t in taglie) or 'taglia'} su {esc(nome_marca)}</b>\n"
                      + "\n".join(rientri[:MAX_RIGHE]))
    if nuovi and marca.get("nuovi_prodotti", True):
        extra = f"\n…e altri {len(nuovi) - MAX_RIGHE}" if len(nuovi) > MAX_RIGHE else ""
        avvisi.append(f"🆕 <b>Nuovi su {esc(nome_marca)}</b>\n" + "\n".join(nuovi[:MAX_RIGHE]) + extra)
    if saldi and marca.get("saldi", True):
        extra = f"\n…e altri {len(saldi) - MAX_RIGHE}" if len(saldi) > MAX_RIGHE else ""
        avvisi.append(f"🏷️ <b>In sconto su {esc(nome_marca)}</b>\n" + "\n".join(saldi[:MAX_RIGHE]) + extra)
    return avvisi


# ---------------------------------------------------------------- main
def main():
    with open(CONFIG, encoding="utf-8") as f:
        config = json.load(f)
    stato = {}
    if os.path.exists(STATE):
        with open(STATE, encoding="utf-8") as f:
            stato = json.load(f)
    errori = stato.setdefault("errori", {})
    avvisi = []
    token = os.environ.get("TELEGRAM_TOKEN")
    if token and not os.environ.get("TELEGRAM_CHAT_ID"):
        CHAT["id"] = stato.get("chat_id") or trova_chat(token)
        if CHAT["id"] and not stato.get("chat_id"):
            avvisi.append("🤖 <b>Drop bot collegato!</b> Da adesso ti scrivo qui quando rientra una taglia, scende un prezzo o esce qualcosa di nuovo.")
        if CHAT["id"]:
            stato["chat_id"] = CHAT["id"]
        else:
            print("Scrivi /start al bot su Telegram, poi rilancia.", file=sys.stderr)

    lavori = [("capo", c) for c in config.get("capi", [])] + [("marca", m) for m in config.get("marche", [])]
    chiusi = stato.setdefault("chiusi", {})  # siti con pagina password (di solito prima di un drop)
    for tipo, voce in lavori:
        chiave = voce.get("url") or voce.get("sito")
        host = base_url(chiave)
        try:
            fn = controlla_capo if tipo == "capo" else controlla_marca
            avvisi += fn(voce, stato, config.get("taglie", []))
            errori.pop(chiave, None)
            if chiusi.pop(host, None):
                avvisi.append(f"🔓 <b>{esc(host.split('//')[-1])} è RIAPERTO!</b> Se aspettavi un drop, è il momento.\n{host}")
        except urllib.error.HTTPError as e:
            if e.code != 401:
                raise_err = e
            else:
                errori.pop(chiave, None)
                if host not in chiusi:
                    chiusi[host] = time.strftime("%Y-%m-%d %H:%M")
                    avvisi.append(f"🔒 {esc(host.split('//')[-1])} è chiuso con password: di solito succede prima di un drop. "
                                  "Ti scrivo appena riapre.")
                continue
            n = errori.get(chiave, 0) + 1
            errori[chiave] = n
            print(f"Errore su {chiave}: {raise_err}", file=sys.stderr)
            if n == 6:
                avvisi.append(f"⚠️ Non riesco a leggere {esc(chiave)} da 6 controlli di fila (HTTP {raise_err.code}). Controlla il link.")
        except Exception as e:
            n = errori.get(chiave, 0) + 1
            errori[chiave] = n
            print(f"Errore su {chiave}: {e}", file=sys.stderr)
            if n == 6:  # avvisa una volta sola dopo ~1 ora di errori di fila
                avvisi.append(f"⚠️ Non riesco a leggere {esc(chiave)} da 6 controlli di fila ({esc(type(e).__name__)}). Controlla il link.")

    for a in avvisi:
        telegram(a)
        time.sleep(0.5)
    stato["ultimo_controllo"] = time.strftime("%Y-%m-%d %H:%M:%S")
    with open(STATE, "w", encoding="utf-8") as f:
        json.dump(stato, f, ensure_ascii=False, indent=1, sort_keys=True)
    print(f"Fatto: {len(avvisi)} avvisi.")


if __name__ == "__main__":
    main()
