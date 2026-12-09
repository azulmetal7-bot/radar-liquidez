#!/usr/bin/env python3
"""Genera radar-datos.json (liquidez de fondo) para 'Noticias que mueven la liquidez y BTC'.

Corre en GitHub Actions, con la clave gratis de FRED en la variable FRED_API_KEY.
Si falta cualquier dato clave NO escribe nada: queda el archivo anterior, sin datos a medias.
"""
import json, os, sys, urllib.parse, urllib.request
from datetime import datetime, timedelta, timezone

KEY = os.environ.get("FRED_API_KEY", "").strip()
FRED = "https://api.stlouisfed.org/fred"
MESES = 120          # historial mensual que usa el radar (10 años)
VIEJO_DIAS = 21      # avisa si el último dato de una serie es más viejo que esto

# campo del radar: (serie FRED, ¿está en plata? -> se pasa a miles de millones de dólares)
CORE = {
    "balance":  ("WALCL", True),         # balance de la Fed
    "tga":      ("WTREGEN", True),       # caja del Tesoro
    "rrp":      ("RRPONTSYD", True),     # repos inversos de la Fed
    "reservas": ("WRESBAL", True),       # reservas de los bancos
    "usd":      ("DTWEXBGS", False),     # dólar amplio
    "real":     ("DFII10", False),       # tasa real a 10 años
    "spread":   ("BAMLH0A0HYM2", False), # spread de bonos basura
    "vix":      ("VIXCLS", False),       # VIX
}


def get_json(url, timeout=30):
    req = urllib.request.Request(url, headers={"User-Agent": "radar-liquidez/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def fred(path, **params):
    params.update(api_key=KEY, file_type="json")
    return get_json(f"{FRED}/{path}?{urllib.parse.urlencode(params)}")


def factor(sid):
    """Lee las unidades que declara FRED y devuelve el factor para llegar a miles de millones."""
    u = fred("series", series_id=sid)["seriess"][0]["units"].lower()
    if "million" in u:
        return 0.001
    if "thousand" in u:
        return 1e-6
    return 1.0


def serie(sid, desde, plata=False):
    k = factor(sid) if plata else 1.0
    out = {}
    for o in fred("series/observations", series_id=sid, observation_start=desde)["observations"]:
        try:
            out[o["date"]] = float(o["value"]) * k
        except ValueError:
            pass  # FRED marca con "." los días sin dato
    if not out:
        raise RuntimeError(f"{sid}: sin datos")
    return out


def fin_de_mes(d):
    m = {}
    for f in sorted(d):
        m[f[:7]] = d[f]  # el último dato de cada mes
    return m


def derivados():
    b = "https://fapi.binance.com/fapi/v1"
    f = get_json(f"{b}/fundingRate?symbol=BTCUSDT&limit=9")
    oi = get_json(f"{b}/openInterest?symbol=BTCUSDT")
    dia = lambda ms: datetime.fromtimestamp(ms / 1000, timezone.utc).strftime("%Y-%m-%d")
    tasas = [float(x["fundingRate"]) for x in f]
    return {
        "funding_pct": round(tasas[-1] * 100, 4),
        "funding_prom_pct": round(sum(tasas) / len(tasas) * 100, 4),
        "funding_fecha": dia(f[-1]["fundingTime"]),
        "oi_btc": round(float(oi["openInterest"])),
        "oi_fecha": dia(oi["time"]),
    }


def main():
    if not KEY:
        sys.exit("Falta la clave FRED_API_KEY (revisa el Secret en GitHub).")
    ahora = datetime.now(timezone.utc)
    desde = (ahora - timedelta(days=MESES * 31 + 60)).strftime("%Y-%m-%d")
    avisos, mens, ultimo = [], {}, {}

    for campo, (sid, plata) in CORE.items():
        d = serie(sid, desde, plata)  # si falla, se corta todo (sin datos a medias)
        mens[campo], ultimo[sid] = fin_de_mes(d), max(d)
    for sid, f in ultimo.items():
        if (ahora - datetime.fromisoformat(f).replace(tzinfo=timezone.utc)).days > VIEJO_DIAS:
            avisos.append(f"{sid} con último dato al {f}")

    meses = sorted(set.intersection(*[set(m) for m in mens.values()]))[-MESES:]
    if len(meses) < 24:
        sys.exit(f"Solo {len(meses)} meses completos; el radar necesita 24.")
    rows = [{"mes": m, **{c: round(mens[c][m], 2) for c in CORE}} for m in meses]

    out = {"meta": {"real": True, "fuente": "FRED", "generated_at": ahora.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "warnings": avisos}, "rows": rows}

    # Opcionales: si fallan, el radar igual sirve y queda un aviso
    try:
        d = serie("CBBTCUSD", (ahora - timedelta(days=400)).strftime("%Y-%m-%d"))
        out["btc_daily"] = [[f, round(v, 2)] for f, v in sorted(d.items())]
    except Exception as e:
        avisos.append(f"sin precio BTC de FRED ({type(e).__name__})")
    try:
        ini = (ahora - timedelta(days=75)).strftime("%Y-%m-%d")
        s, i = serie("SOFR", ini), serie("IORB", ini)
        comunes = sorted(set(s) & set(i))[-45:]
        out["satellite"] = {"sofr_iorb_pb": [[f, round((s[f] - i[f]) * 100, 1)] for f in comunes]}
    except Exception as e:
        avisos.append(f"sin fondeo SOFR-IORB ({type(e).__name__})")
    try:
        out.setdefault("satellite", {})["derivados"] = derivados()
    except Exception as e:
        avisos.append(f"sin derivados de Binance ({type(e).__name__}); a veces bloquea los servidores de GitHub")

    with open("radar-datos.json", "w", encoding="utf-8") as fh:
        json.dump(out, fh, ensure_ascii=False, separators=(",", ":"))
    print(f"OK: {len(rows)} meses, último {rows[-1]['mes']}. Avisos: {avisos or 'ninguno'}")


if __name__ == "__main__":
    main()
