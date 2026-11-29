#!/usr/bin/env python3
"""Baixa para o servidor os gabaritos em PDF da GIV (pedido do Dom em 29/11).

Lê o catálogo completo guardado no estado (giv-var-*.json), junta os links de PDF de todas as variações
e baixa cada arquivo uma vez para /var/cache/genio/giv-gabaritos/<id>-<nome>.pdf.
Fica fora de /var/lib/genio de propósito: o backup diário não carrega 1,6 GB de arquivos que dá para baixar de novo.
O que já foi baixado não baixa outra vez. Para se o disco ficar com menos de 5 GB livres.
Andamento em /var/lib/genio/giv-gabaritos.json (o admin lê em /api/admin/giv-gabaritos).
"""
import glob, json, os, re, shutil, sys, time
from urllib import request

RAIZ_DADOS = os.environ.get("GENIO_DADOS", "/var/lib/genio/dados")
DESTINO = os.environ.get("GIV_GABARITOS", "/var/cache/genio/giv-gabaritos")
STATUS = "/var/lib/genio/giv-gabaritos.json"
BASE = "https://www.givonline.com.br"
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36"}
LIVRE_MIN = 5 * 1024 ** 3
PAUSA = 1.0   # a GIV responde 429 se for mais rápido


def gravar_status(st):
    tmp = STATUS + ".tmp"
    with open(tmp, "w") as f:
        json.dump(st, f, ensure_ascii=False)
    os.replace(tmp, STATUS)


def nome_local(caminho):
    m = re.match(r"^/gabarito/(\d+)/([^/?#]+\.pdf)$", caminho, re.I)
    if not m:
        return None
    nome = re.sub(r"[^A-Za-z0-9._-]", "_", m.group(2))[:150]
    return f"{m.group(1)}-{nome}"


def main():
    links = set()
    for arq in sorted(glob.glob(os.path.join(RAIZ_DADOS, "estado", "giv-var-[0-9]*.json"))):
        with open(arq) as f:
            valor = (json.load(f) or {}).get("valor") or {}
        for prod in valor.values():
            for v in (prod.get("skus") or {}).values():
                for g in v.get("g") or []:
                    if g.lower().endswith(".pdf"):
                        links.add(g)
    os.makedirs(DESTINO, exist_ok=True)
    st = {"inicio": time.strftime("%Y-%m-%dT%H:%M:%S"), "total": len(links), "baixados": 0, "ja_tinha": 0,
          "falhas": [], "mb": 0.0, "fim": None, "parou": None, "pasta": DESTINO}
    gravar_status(st)
    total_bytes = 0
    pendentes = []
    for g in sorted(links):
        nome = nome_local(g)
        if not nome:
            st["falhas"].append([g, "link fora do padrão"])
            continue
        alvo = os.path.join(DESTINO, nome)
        if os.path.exists(alvo) and os.path.getsize(alvo) > 0:
            st["ja_tinha"] += 1
            total_bytes += os.path.getsize(alvo)
        else:
            pendentes.append((g, alvo))
    gravar_status(st)
    # até 3 passadas: o que falhou (429, queda) volta para o fim da fila com pausa maior
    for passada in range(3):
        falhou = []
        for i, (g, alvo) in enumerate(pendentes):
            if shutil.disk_usage(DESTINO).free < LIVRE_MIN:
                st["parou"] = "disco com menos de 5 GB livres"
                break
            erro = ""
            for tent in range(4):
                try:
                    corpo = request.urlopen(request.Request(BASE + g, headers=UA), timeout=60).read()
                    if not corpo.startswith(b"%PDF"):
                        raise ValueError("não é PDF")
                    with open(alvo + ".tmp", "wb") as f:
                        f.write(corpo)
                    os.replace(alvo + ".tmp", alvo)
                    total_bytes += len(corpo)
                    st["baixados"] += 1
                    erro = ""
                    break
                except Exception as e:
                    erro = str(e)[:120]
                    time.sleep((30 if "429" in erro else 4) * (tent + 1))
            if erro:
                falhou.append((g, alvo, erro))
            time.sleep(PAUSA * (passada + 1))
            if i % 25 == 0:
                st["mb"] = round(total_bytes / 1048576, 1)
                st["falhas"] = [[x[0], x[2]] for x in falhou]
                st["passada"] = passada + 1
                gravar_status(st)
        st["falhas"] = [[x[0], x[2]] for x in falhou]
        if st["parou"] or not falhou:
            break
        pendentes = [(x[0], x[1]) for x in falhou]
        time.sleep(300)
    st["mb"] = round(total_bytes / 1048576, 1)
    st["fim"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    gravar_status(st)


if __name__ == "__main__":
    sys.exit(main())
