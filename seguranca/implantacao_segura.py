#!/usr/bin/env python3
"""Pesquisa como implantar um produto sem falha de segurança e escreve o relatório com a LLM local.

Uso:
    python3 implantacao_segura.py cloudflared
    python3 implantacao_segura.py -o ~/Estudos --protecao "Check Point CloudGuard" nginx
    python3 implantacao_segura.py --tor cloudflared

Na pasta <destino>/<produto>/ (padrão do destino: ./implantacao-segura) ficam:
    01_vulnerabilidades.md  CVEs das bases oficiais: NVD (pelo CPE do produto e pelo texto), CISA KEV
                            (exploradas de verdade), EPSS (chance de exploração em 30 dias) e OSV.dev
                            (pacote e versão corrigida, inclusive os avisos do GitHub, GHSA)
    02_busca.md             o que o SearXNG local achou, em quatro grupos: vulnerabilidade, ameaça
                            (ataques e abusos do produto), implantação (guias e hardening) e proteção
                            (o que o --protecao diz do produto)
    03_notas.md             os fatos que a LLM pequena (--notas) tirou de cada página lida
    RELATORIO.md            o relatório em pontos, escrito pela LLM (--llm), com a fonte [n] em cada ponto
    dados/                  o bruto: respostas das bases, resultados da busca, texto das páginas, notas
                            (notas.jsonl) e o texto mandado à LLM

Rodar de novo com o mesmo produto e destino reaproveita as páginas já anotadas (dados/notas.jsonl): só as
novas passam pela LLM. Ctrl+C (ou Cancelar na janela) para tudo; o que já foi anotado fica para a próxima.

Para fora da máquina vai só o nome do produto (e o do produto de proteção): às bases NVD, CISA, FIRST
(EPSS) e OSV.dev, e aos buscadores por meio do SearXNG. As páginas achadas são baixadas direto, do seu IP;
a que barra o pedido comum (403, 406, 429, 503) é pedida de novo como um Chrome de verdade (curl_cffi).
Com --tor, as páginas e as bases passam pela rede Tor (o Tor do sistema na 9050 ou um próprio, que fecha
no fim) e a rota de cada circuito aparece na tela: elas veem o IP de saída do Tor, e nem o DNS desses
pedidos sai da máquina. A busca do SearXNG e a instalação do curl_cffi (PyPI) continuam saindo do seu IP.
Precisa do SearXNG (o do Alfred: localhost:8889, ou a variável SEARXNG_URL) e do Ollama com os dois
modelos. Só biblioteca padrão, mais o curl_cffi quando um site barra: instalado num ambiente temporário
que some no fim.
"""
import argparse
import atexit
import contextlib
import importlib
import ipaddress
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import venv
from collections import Counter
from datetime import date
from email.message import Message
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlencode, urljoin, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "rede"))
from tor import abridor, rede_tor  # noqa: E402  (o Tor comum das ferramentas: rede/tor.py)

SEARXNG = os.environ.get("SEARXNG_URL", "http://localhost:8889")
OLLAMA = "http://localhost:11434"
NVD = "https://services.nvd.nist.gov/rest/json"
KEV = "https://www.cisa.gov/sites/default/files/feeds/known_exploited_vulnerabilities.json"
EPSS = "https://api.first.org/data/v1/epss"
OSV = "https://api.osv.dev/v1/vulns/"
AGENTE = "Mozilla/5.0 (X11; Linux x86_64; rv:140.0) Gecko/20100101 Firefox/140.0"
BLOQUEIO = (403, 406, 429, 503)  # respostas de quem barra robô: a página é pedida de novo como Chrome
CHROME = None  # curl_cffi.requests, instalado na primeira página barrada (ou o erro, se não deu)
TOR = None  # (host, porta) do SOCKS do Tor com --tor: as páginas e as bases passam por ele
ABRIR_TOR = None  # o abridor do rede/tor.py com --tor

# (grupo, categoria do SearXNG, consulta): {p} = produto, {q} = produto de proteção
CONSULTAS = [
    ("vulnerabilidade", "general", "{p} vulnerability CVE"),
    ("vulnerabilidade", "general", "{p} security advisory"),
    ("vulnerabilidade", "news", "{p} vulnerability"),
    ("ameaça", "news", "{p} attack malware abuse"),
    ("ameaça", "general", "{p} abused by attackers"),
    ("implantação", "general", "{p} hardening guide"),
    ("implantação", "general", "{p} security best practices configuration"),
    ("implantação", "general", "{p} secure deployment production"),
    ("implantação", "general", "{p} segurança configuração"),
    ("proteção", "general", "{q} {p}"),
    ("proteção", "general", "{q} {p} protection"),
]
GRUPOS = ["vulnerabilidade", "ameaça", "implantação", "proteção"]
# sites que não se leem sem JavaScript ou sem conta
PULAR = ("youtube.com", "youtu.be", "x.com", "twitter.com", "facebook.com", "instagram.com", "tiktok.com",
         "linkedin.com", "reddit.com", "medium.com")

NOTAS_ESQUEMA = {"type": "object", "required": ["relevante", "fatos"], "properties": {
    "relevante": {"type": "boolean"},
    "fatos": {"type": "array", "maxItems": 8, "items": {"type": "object", "required": ["tipo", "fato"],
              "properties": {"tipo": {"type": "string", "enum": GRUPOS}, "fato": {"type": "string"}}}}}}

PROMPT_NOTAS = """Hoje é {hoje}. Você ajuda a montar um estudo: COMO IMPLANTAR {p} SEM FALHA DE SEGURANÇA.
Leia a página abaixo e tire até 8 fatos úteis para esse estudo, em português do Brasil. Cada fato é uma frase
curta que se entende sozinha: diga o produto, a versão, o CVE, o comando ou a configuração exata quando a
página disser. Tipos:
- vulnerabilidade: falha, CVE, versão afetada ou corrigida
- ameaça: ataque, campanha, abuso do {p} por criminosos, má configuração explorada
- implantação: configuração segura, hardening, permissão, rede, autenticação, atualização, monitoração
- proteção: o que o {q} faz que ajuda a proteger, controlar ou monitorar o {p} ou o uso dele (só se a
  página falar do {q})
Use só o que a página diz. Página sem nada disso: relevante=false e fatos vazio.

Página: {titulo}
Endereço: {url}

{texto}"""

PROMPT_RELATORIO = """Hoje é {hoje}. Escreva, em português do Brasil, um relatório de estudo:
COMO IMPLANTAR {p} SEM FALHA DE SEGURANÇA.

Regras:
- Use só os fatos abaixo. O que não estiver neles fica de fora: não invente CVE, versão, comando,
  configuração nem recurso de produto.
- Cada ponto termina com a fonte entre colchetes, ex.: [3] ou [2, 5]. CVE só os da fonte [1].
- Pontos curtos, em Markdown, sem introdução nem conclusão.

Formato:
## Resumo
3 a 5 pontos: os maiores riscos e o que fazer primeiro.
## Vulnerabilidades conhecidas
As exploradas (KEV) e as mais graves primeiro: CVE, o que permite, versão corrigida. Feche com a versão
mínima recomendada: a maior versão corrigida entre a fonte [1] e as páginas, citando de onde veio.
## Ameaças e abusos conhecidos
## Como implantar sem falha de segurança
Checklist na ordem da implantação (antes, durante, depois). Cada item começa com um verbo e traz a
configuração exata quando os fatos disserem. Passos de instalar ou configurar o {q} não entram aqui.
## O que o {q} cobre
Só o que os fatos do tipo proteção dizem, inclusive os passos de instalar ou configurar o {q} com o {p}. Sem esses fatos, escreva só: "Não achei fonte sobre o {q} para o {p}."
## Lacunas
O que os fatos não cobrem e vale conferir na documentação oficial.

FONTE [1] — bases oficiais (NVD, CISA KEV, EPSS, OSV):
{bases}

FATOS DAS PÁGINAS:
{fatos}"""


def abrir(req, timeout):
    """urlopen; com --tor, o que não é local (SearXNG e Ollama ficam diretos) sai pela rede Tor."""
    if TOR and not req.full_url.startswith((SEARXNG, OLLAMA)):
        return ABRIR_TOR(req, timeout=timeout)
    return urllib.request.urlopen(req, timeout=timeout)


def pedir(url, dados=None, timeout=30):
    """Corpo da resposta; POST em JSON se houver dados. Um erro de rede tenta de novo uma vez."""
    corpo = json.dumps(dados).encode() if dados is not None else None
    req = urllib.request.Request(url, data=corpo, headers={"User-Agent": AGENTE, "Content-Type": "application/json"})
    for tentativa in (1, 2):
        try:
            with abrir(req, timeout) as r:
                return r.read()
        except urllib.error.HTTPError:
            raise
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            if tentativa == 2:
                raise
            time.sleep(3)


def json_de(url, dados=None, timeout=30):
    return json.loads(pedir(url, dados, timeout))


def cortar(texto, limite):
    texto = " ".join(str(texto).split())
    return texto if len(texto) <= limite else texto[:limite - 1] + "…"


def termos(nome):
    """Palavras que precisam aparecer num resultado para ele ser sobre o nome."""
    palavras = [w for w in re.findall(r"[\w.-]+", nome.lower()) if len(w) >= 3]
    return palavras or [nome.lower()]


# ---------- bases oficiais ----------

class Nvd:
    """API 2.0 do NVD; sem chave, aceita 5 pedidos a cada 30 s."""
    ultimo = 0.0

    def get(self, caminho, **params):
        espera = 6.5 - (time.monotonic() - self.ultimo)
        if espera > 0:
            time.sleep(espera)
        self.ultimo = time.monotonic()
        return json_de(f"{NVD}/{caminho}?{urlencode(params)}", timeout=90)

    def produtos(self, produto):
        """Pares fornecedor:produto do CPE: o nome exato e, se não houver, os mais citados na busca por texto."""
        nome = re.sub(r"\W+", "_", produto.lower()).strip("_")
        achados = self.get("cpes/2.0", cpeMatchString=f"cpe:2.3:*:*:{nome}", resultsPerPage=10000)["products"]
        if not achados:
            achados = self.get("cpes/2.0", keywordSearch=produto, resultsPerPage=10000)["products"]
        contagem = Counter(":".join(p["cpe"]["cpeName"].split(":")[3:5]) for p in achados)
        return [par for par, n in contagem.most_common(3) if n >= max(contagem.values(), default=0) / 10]

    def cves(self, **filtro):
        """Até 2000 CVEs; com mais que isso, as 2000 mais novas (o NVD lista da mais antiga para a mais nova)."""
        r = self.get("cves/2.0", resultsPerPage=2000, **filtro)
        if r["totalResults"] > 2000:
            r = self.get("cves/2.0", resultsPerPage=2000, startIndex=r["totalResults"] - 2000, **filtro)
        return [v["cve"] for v in r["vulnerabilities"]]


def nota_cvss(cve):
    for chave in ("cvssMetricV40", "cvssMetricV31", "cvssMetricV30", "cvssMetricV2"):
        for m in cve.get("metrics", {}).get(chave, []):
            d = m["cvssData"]
            return d["baseScore"], d.get("baseSeverity") or m.get("baseSeverity", "")
    return None, ""


def versoes(cve, pares):
    """Faixas afetadas e versões corrigidas dos CPEs do produto ('cloudflare:cloudflared': ['< 2023.3.1'])."""
    afetadas, corrigidas = [], []
    for config in cve.get("configurations", []):
        for no in config["nodes"]:
            for m in no["cpeMatch"]:
                partes = m["criteria"].split(":")
                if not m.get("vulnerable") or ":".join(partes[3:5]) not in pares:
                    continue
                ini = m.get("versionStartIncluding") or m.get("versionStartExcluding")
                if m.get("versionEndExcluding"):
                    afetadas.append(f"{ini + ' a ' if ini else ''}< {m['versionEndExcluding']}")
                    corrigidas.append((":".join(partes[3:5]), m["versionEndExcluding"]))
                elif m.get("versionEndIncluding"):
                    afetadas.append(f"{ini + ' a ' if ini else ''}≤ {m['versionEndIncluding']}")
                elif partes[5] not in ("*", "-"):
                    afetadas.append(partes[5])
    return list(dict.fromkeys(afetadas)), corrigidas


def chave_versao(v):
    return tuple(int(n) for n in re.findall(r"\d+", v))


def bases(produto, dados):
    """CVEs do produto com nota, KEV, EPSS e pacotes corrigidos; devolve (linhas, texto do relatório 01, resumo)."""
    nvd = Nvd()
    pares = nvd.produtos(produto)
    print(f"  CPE no NVD: {', '.join(pares) or 'nenhum'}", flush=True)
    cves = {}
    for par in pares:
        for c in nvd.cves(virtualMatchString=f"cpe:2.3:*:{par}"):
            cves[c["id"]] = c
    pelo_cpe = set(cves)
    # pelo texto entra só a que o NVD ainda não analisou (sem CPE): já analisada e fora dos CPEs
    # do produto é de outro produto que só cita este na descrição
    for c in nvd.cves(keywordSearch=produto):
        if c["id"] not in cves and not (pares and c.get("configurations")):
            cves[c["id"]] = c
    print(f"  NVD: {len(cves)} CVE ({len(pelo_cpe)} pelo CPE, {len(cves) - len(pelo_cpe)} pelo texto, "
          "ainda sem análise do NVD)", flush=True)
    (dados / "nvd.json").write_text(json.dumps(list(cves.values()), ensure_ascii=False), encoding="utf-8")

    kev = json_de(KEV, timeout=90)["vulnerabilities"]
    alvo = termos(produto)
    kev_produto = {k["cveID"]: k for k in kev
                   if k["cveID"] in cves or all(t in f"{k['vendorProject']} {k['product']}".lower() for t in alvo)}
    (dados / "kev.json").write_text(json.dumps(list(kev_produto.values()), ensure_ascii=False), encoding="utf-8")
    print(f"  CISA KEV: {len(kev_produto)} explorada(s) de verdade", flush=True)

    linhas = {}
    for id_, c in cves.items():
        nota, sev = nota_cvss(c)
        afetadas, corrigidas = versoes(c, pares)
        desc = next((d["value"] for d in c["descriptions"] if d["lang"] == "en"), "")
        linhas[id_] = {"cve": id_, "nota": nota, "severidade": sev, "publicada": c["published"][:10],
                       "status": c.get("vulnStatus", ""), "afetadas": afetadas, "corrigidas": corrigidas,
                       "descricao": desc, "kev": None, "epss": None, "pacotes": [], "avisos": [],
                       "cpe": id_ in pelo_cpe}
    for id_, k in kev_produto.items():
        linha = linhas.setdefault(id_, {"cve": id_, "nota": None, "severidade": "", "publicada": k["dateAdded"],
                                        "status": "só no KEV", "afetadas": [], "corrigidas": [], "cpe": False,
                                        "descricao": k["shortDescription"], "epss": None, "pacotes": [],
                                        "avisos": []})
        linha["kev"] = {"desde": k["dateAdded"], "ransomware": k["knownRansomwareCampaignUse"],
                        "acao": k["requiredAction"]}

    ids = list(linhas)
    for i in range(0, len(ids), 50):
        for e in json_de(f"{EPSS}?cve={','.join(ids[i:i + 50])}")["data"]:
            linhas[e["cve"]]["epss"] = float(e["epss"])

    # exploradas (KEV) primeiro, depois as confirmadas pelo CPE, depois as só citadas no texto
    # (podem ser de outro produto); em cada grupo, a nota mais alta; no empate, a mais nova
    ordem = sorted(linhas.values(), key=lambda l: l["publicada"], reverse=True)
    ordem.sort(key=lambda l: (l["kev"] is None, not l["cpe"], -(l["nota"] or 0)))
    # OSV: avisos do GitHub (GHSA) e do Go/PyPI/npm etc. com o pacote e a versão corrigida
    for l in ordem[:30]:
        try:
            registro = json_de(OSV + l["cve"], timeout=20)
        except urllib.error.HTTPError:
            continue
        for alias in registro.get("aliases", [])[:3]:
            try:
                aviso = json_de(OSV + alias, timeout=20)
            except urllib.error.HTTPError:
                continue
            l["avisos"].append(alias)
            for a in aviso.get("affected", []):
                pacote = a.get("package", {})
                fixos = [e["fixed"] for r in a.get("ranges", []) for e in r["events"] if "fixed" in e]
                if pacote and fixos and any(t in pacote["name"].lower() for t in alvo):
                    l["pacotes"].append(f"{pacote['ecosystem']} {pacote['name']}: corrigido em {fixos[-1]}")
        l["pacotes"] = list(dict.fromkeys(l["pacotes"]))
    (dados / "cves.json").write_text(json.dumps(ordem, ensure_ascii=False, indent=1), encoding="utf-8")

    minimas = {}
    for l in ordem:
        for par, v in l["corrigidas"]:
            if par not in minimas or chave_versao(v) > chave_versao(minimas[par]):
                minimas[par] = v
    texto = [f"# Vulnerabilidades conhecidas: {produto}\n",
             f"CPE usados no NVD: {', '.join(f'`{p}`' for p in pares) or 'nenhum (só a busca por texto)'}  ",
             f"CVEs: {len(ordem)}; exploradas de verdade (CISA KEV): {len(kev_produto)}  ",
             "EPSS: chance de a falha ser explorada nos próximos 30 dias (FIRST).\n"]
    for par, v in minimas.items():
        texto.append(f"- **{par}**: a maior versão corrigida entre as CVEs é **{v}**; use essa ou mais nova.")
    texto += ["", "| CVE | CVSS | Publicada | Explorada (KEV) | EPSS | Afetadas | Pacote corrigido | Resumo |",
              "|---|---|---|---|---|---|---|---|"]
    for l in ordem:
        kev_txt = (f"sim, desde {l['kev']['desde']}" + (" (ransomware)" if l["kev"]["ransomware"] == "Known" else "")
                   if l["kev"] else "")
        texto.append("| " + " | ".join([
            f"[{l['cve']}](https://nvd.nist.gov/vuln/detail/{l['cve']})",
            f"{l['nota']} {l['severidade']}" if l["nota"] is not None else "sem nota",
            l["publicada"], kev_txt, f"{l['epss']:.1%}" if l["epss"] is not None else "",
            "; ".join(l["afetadas"]) or ("" if l["cpe"] or l["kev"] else
                                         "só citada no texto; o NVD ainda não analisou"),
            "; ".join(l["pacotes"][:2]),
            cortar(l["descricao"], 240).replace("|", "/")]) + " |")
    resumo = f"{len(ordem)} CVE, {len(kev_produto)} no KEV"
    return ordem, minimas, "\n".join(texto) + "\n", resumo


def bases_para_llm(ordem, minimas, limite=25):
    linhas = [f"Versão mínima ({par}): {v}" for par, v in minimas.items()]
    for l in ordem[:limite]:
        extra = [] if l["cpe"] or l["kev"] else ["só citada no texto: pode ser de outro produto"]
        if l["kev"]:
            extra.append(f"EXPLORADA (CISA KEV desde {l['kev']['desde']}; ação: {cortar(l['kev']['acao'], 120)})")
        if l["epss"] is not None:
            extra.append(f"EPSS {l['epss']:.1%}")
        if l["afetadas"]:
            extra.append("afetadas " + "; ".join(l["afetadas"]))
        if l["pacotes"]:
            extra.append("; ".join(l["pacotes"][:2]))
        linhas.append(f"- {l['cve']} (CVSS {l['nota'] or '?'} {l['severidade']}, {l['publicada']}): "
                      f"{cortar(l['descricao'], 300)} [{' · '.join(extra)}]")
    if len(ordem) > limite:
        linhas.append(f"(mais {len(ordem) - limite} CVE menos graves em 01_vulnerabilidades.md)")
    return "\n".join(linhas) or "Nenhuma CVE encontrada nas bases."


# ---------- busca no SearXNG ----------

def buscar(produto, protecao, dados):
    alvo, alvo_q = termos(produto), termos(protecao)
    vistos = {}
    for grupo, categoria, modelo in CONSULTAS:
        consulta = modelo.format(p=produto, q=protecao)
        try:
            r = json_de(f"{SEARXNG}/search?{urlencode({'q': consulta, 'format': 'json', 'categories': categoria})}",
                        timeout=40)
        except (urllib.error.URLError, TimeoutError) as e:
            print(f"  [{grupo}] {consulta}: falhou ({e})", flush=True)
            continue
        novos = 0
        for res in r.get("results", []):
            url = res.get("url", "").split("#")[0]
            host = urlsplit(url).hostname
            if not host or url in vistos:
                continue
            onde = f"{res.get('title', '')} {res.get('content', '')} {url}".lower()
            # página do produto de proteção raramente cita o produto: nela basta citar a proteção,
            # e a LLM das notas diz se serve
            if not all(t in onde for t in (alvo_q if grupo == "proteção" else alvo)):
                continue
            vistos[url] = {"url": url, "host": host.removeprefix("www."), "titulo": cortar(res.get("title", ""), 160),
                           "trecho": cortar(res.get("content", ""), 300), "data": (res.get("publishedDate") or "")[:10],
                           "motores": res.get("engines", []), "score": res.get("score", 0), "grupo": grupo,
                           "consulta": consulta}
            novos += 1
        print(f"  [{grupo}] {consulta}: {novos} novo(s)", flush=True)
    resultados = list(vistos.values())
    with open(dados / "busca.jsonl", "w", encoding="utf-8") as f:
        for r in resultados:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    texto = [f"# Busca no SearXNG: {produto}\n", f"{len(resultados)} resultado(s) sobre o produto.\n"]
    for grupo in GRUPOS:
        do_grupo = sorted((r for r in resultados if r["grupo"] == grupo), key=lambda r: -r["score"])
        texto.append(f"\n## {grupo.capitalize()} ({len(do_grupo)})\n")
        texto += [f"- [{r['titulo'] or r['url']}]({r['url']}) {r['data']} — {r['trecho']}" for r in do_grupo]
    return resultados, "\n".join(texto) + "\n"


def escolher(resultados):
    """Ordem de leitura: revezando os grupos, as de maior nota primeiro, no máximo 2 por site."""
    filas = {g: sorted((r for r in resultados if r["grupo"] == g and not r["url"].lower().endswith(".pdf")
                        and not any(r["host"] == s or r["host"].endswith("." + s) for s in PULAR)),
                       key=lambda r: -r["score"]) for g in GRUPOS}
    por_site, escolhidos = Counter(), []
    while any(filas.values()):
        for g in GRUPOS:
            while filas[g]:
                r = filas[g].pop(0)
                if por_site[r["host"]] < 2:
                    por_site[r["host"]] += 1
                    escolhidos.append(r)
                    break
    return escolhidos


# ---------- leitura das páginas ----------

class Texto(HTMLParser):
    """Texto visível de uma página, sem scripts, estilos, menus e rodapés."""
    PULAR = {"script", "style", "noscript", "svg", "nav", "footer", "header", "form", "aside", "iframe"}
    BLOCO = {"p", "div", "li", "br", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "pre", "section", "article", "td"}

    def __init__(self):
        super().__init__()
        self.partes, self.fundo, self.titulo, self.no_titulo = [], 0, "", False

    def handle_starttag(self, tag, attrs):
        if tag in self.PULAR:
            self.fundo += 1
        elif tag == "title":
            self.no_titulo = True
        elif tag in self.BLOCO:
            self.partes.append("\n")

    def handle_endtag(self, tag):
        if tag in self.PULAR and self.fundo:
            self.fundo -= 1
        elif tag == "title":
            self.no_titulo = False

    def handle_data(self, data):
        if self.no_titulo:
            self.titulo += data
        elif not self.fundo:
            self.partes.append(data)

    def texto(self):
        linhas = (" ".join(l.split()) for l in "".join(self.partes).splitlines())
        return "\n".join(l for l in linhas if len(l) > 2)


def publico(url):
    """Recusa o endereço que aponta para a rede interna. Pelo Tor não confere: resolver o nome aqui vazaria o
    DNS, e a conexão nasce na saída do Tor, longe da sua rede."""
    if TOR:
        return
    for info in socket.getaddrinfo(urlsplit(url).hostname, None):
        if not ipaddress.ip_address(info[4][0].split("%")[0]).is_global:
            raise ValueError("aponta para endereço interno")


def tipo_da_pagina(cabecalho):
    """(tipo, charset) do Content-Type; recusa o que não for HTML ou texto."""
    m = Message()
    m["Content-Type"] = cabecalho or ""  # sem cabeçalho: text/plain, como o urllib
    tipo = m.get_content_type()
    if tipo not in ("text/html", "application/xhtml+xml", "text/plain"):
        raise ValueError(f"não é página ({tipo})")
    return tipo, m.get_content_charset()


def chrome():
    """curl_cffi: pede com a impressão digital TLS e os cabeçalhos de um Chrome de verdade, o que passa por
    muito site que barra robô. Na primeira vez, instala num ambiente temporário que some no fim."""
    global CHROME
    if isinstance(CHROME, Exception):
        raise CHROME
    if CHROME is None:
        try:
            from curl_cffi import requests as cr
        except ImportError:
            print("    preparando o modo Chrome (curl_cffi, só nesta execução)…", flush=True)
            try:
                pasta = tempfile.mkdtemp(prefix="implantacao_segura_env_")
                atexit.register(shutil.rmtree, pasta, True)
                venv.create(pasta, with_pip=True)
                python = str(Path(pasta) / "bin" / "python")
                subprocess.run([python, "-m", "pip", "install", "-q", "--disable-pip-version-check", "curl_cffi"],
                               check=True)
                sys.path.insert(0, subprocess.check_output(
                    [python, "-c", "import sysconfig; print(sysconfig.get_paths()['purelib'])"], text=True).strip())
                importlib.invalidate_caches()  # o import precisa ver a pasta que acabou de ganhar o pacote
                from curl_cffi import requests as cr
            except (OSError, ImportError, subprocess.CalledProcessError) as e:
                CHROME = OSError(f"sem o modo Chrome: não deu para instalar o curl_cffi ({e}); falta o python3-venv?")
                raise CHROME from e
        CHROME = cr
    return CHROME


def ler_como_chrome(url):
    """(tipo, charset, bytes) da página pedida como Chrome; confere o endereço a cada redirecionamento."""
    cr = chrome()
    for _ in range(6):
        publico(url)
        r = cr.get(url, impersonate="chrome", allow_redirects=False, timeout=60 if TOR else 20, stream=True,
                   proxy=f"socks5h://{TOR[0]}:{TOR[1]}" if TOR else None)  # socks5h: o Tor resolve o nome
        try:
            if r.status_code in (301, 302, 303, 307, 308) and r.headers.get("location"):
                url = urljoin(url, r.headers["location"])
                continue
            if r.status_code >= 400:
                raise OSError(f"HTTP {r.status_code} também como Chrome")
            tipo, charset = tipo_da_pagina(r.headers.get("content-type"))
            bruto = bytearray()
            for pedaco in r.iter_content():
                bruto += pedaco
                if len(bruto) >= 2_000_000:
                    break
            return tipo, charset, bytes(bruto[:2_000_000])
        finally:
            r.close()
    raise OSError("redirecionamento sem fim")


def ler(url):
    """(título, texto) da página; recusa endereço interno e o que não for HTML ou texto. O site que barra
    robô (BLOQUEIO) é pedido de novo como Chrome."""
    publico(url)
    req = urllib.request.Request(url, headers={"User-Agent": AGENTE, "Accept": "text/html,text/plain;q=0.9",
                                               "Accept-Language": "en,pt-BR;q=0.8"})
    try:
        with abrir(req, 60 if TOR else 20) as r:
            tipo, charset = tipo_da_pagina(r.headers.get("Content-Type"))
            bruto = r.read(2_000_000)
    except urllib.error.HTTPError as e:
        if e.code not in BLOQUEIO:
            raise
        print(f"    {urlsplit(url).hostname} barrou o pedido comum (HTTP {e.code}): pedindo como Chrome", flush=True)
        tipo, charset, bruto = ler_como_chrome(url)
    bruto = bruto.decode(charset or "utf-8", "replace")
    if tipo == "text/plain":
        return "", bruto
    p = Texto()
    p.feed(bruto)
    return " ".join(p.titulo.split()), p.texto()


# ---------- LLM local ----------

def ollama(modelo, prompt, esquema=None, ctx=8192, mostrar=False):
    corpo = {"model": modelo, "messages": [{"role": "user", "content": prompt}], "stream": mostrar,
             "think": False, "options": {"temperature": 0.1 if esquema else 0.2, "num_ctx": ctx}}
    if esquema:
        corpo["format"] = esquema
    req = urllib.request.Request(f"{OLLAMA}/api/chat", data=json.dumps(corpo).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=900) as r:
        if not mostrar:
            return json.loads(r.read())["message"]["content"]
        partes = []
        for linha in r:
            pedaco = json.loads(linha)
            if pedaco.get("error"):
                raise RuntimeError(pedaco["error"])
            partes.append(pedaco.get("message", {}).get("content", ""))
            print(partes[-1], end="", flush=True)
        print(flush=True)
        return "".join(partes)


def descarregar(modelo):
    """Tira o modelo da GPU (um trabalho pesado por vez)."""
    try:
        pedir(f"{OLLAMA}/api/generate", {"model": modelo, "keep_alive": 0}, timeout=30)
    except (urllib.error.URLError, TimeoutError, ConnectionError):
        pass


def conferir_servicos(modelos):
    try:
        json_de(f"{SEARXNG}/search?{urlencode({'q': 'teste', 'format': 'json'})}", timeout=20)
    except (urllib.error.URLError, TimeoutError, ConnectionError, ValueError) as e:
        sys.exit(f"O SearXNG não respondeu em {SEARXNG} ({e}).\n"
                 "Suba o do Alfred (docker start alfred-searxng) ou aponte outro com SEARXNG_URL. "
                 "O formato JSON precisa estar ligado no settings.yml dele (search.formats: [html, json]).")
    try:
        instalados = {m["name"] for m in json_de(f"{OLLAMA}/api/tags", timeout=10)["models"]}
    except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
        sys.exit(f"O Ollama não respondeu em {OLLAMA} ({e}). Ele está rodando? (ollama serve)")
    faltam = [m for m in modelos if m not in instalados and f"{m}:latest" not in instalados]
    if faltam:
        sys.exit("Falta(m) o(s) modelo(s): " + ", ".join(faltam) + ". Instale com: "
                 + " && ".join(f"ollama pull {m}" for m in faltam))
    carregados = [m["name"] for m in json_de(f"{OLLAMA}/api/ps", timeout=10)["models"]]
    if carregados:
        print(f"Aviso: o Ollama já tem {', '.join(carregados)} na memória (outro programa usando a GPU?); "
              "as notas podem ficar mais lentas.\n", flush=True)


def limpar_citacoes(texto, total):
    """Tira número de fonte que não existe ([9] com só 7 fontes)."""
    def trocar(m):
        validos = [n for n in re.findall(r"\d+", m[1]) if 1 <= int(n) <= total]
        return f"[{', '.join(validos)}]" if validos else ""
    return re.sub(r"\[(\d+(?:\s*,\s*\d+)*)\]", trocar, texto)


# ---------- o fluxo ----------

def main():
    p = argparse.ArgumentParser(description="Como implantar um produto sem falha de segurança: CVEs, notícias "
                                            "e guias achados pelo SearXNG local, relatório pela LLM local")
    p.add_argument("produto", nargs="?", help="ex.: cloudflared, nginx, Kubernetes")
    p.add_argument("-o", "--output", default="implantacao-segura",
                   help="pasta de destino; o relatório fica em <destino>/<produto>/ (padrão: ./implantacao-segura)")
    p.add_argument("--protecao", default="Check Point CloudGuard",
                   help="produto de proteção da seção 'o que ele cobre' (padrão: Check Point CloudGuard)")
    p.add_argument("--paginas", type=int, default=24, help="quantas páginas ler e anotar (padrão: 24)")
    p.add_argument("--notas", default="gemma4:e4b", help="modelo do Ollama que anota cada página (padrão: gemma4:e4b)")
    p.add_argument("--llm", default="gemma4:12b", help="modelo do Ollama que escreve o relatório (padrão: gemma4:12b)")
    p.add_argument("--tor", action="store_true",
                   help="as páginas e as bases (NVD, CISA, FIRST, OSV) passam pela rede Tor: não veem seu IP")
    a = p.parse_args()
    produto = (a.produto or input("Qual produto? (ex.: cloudflared) ")).strip()
    protecao = a.protecao.strip() or "Check Point CloudGuard"
    if not produto:
        sys.exit("Nenhum produto informado.")

    pasta = Path(a.output).expanduser().resolve() / re.sub(r"[^\w.-]+", "-", produto.lower()).strip("-")
    dados = pasta / "dados"
    (dados / "paginas").mkdir(parents=True, exist_ok=True)
    hoje = date.today().isoformat()
    print(f"Produto: {produto}  ·  proteção: {protecao}  ·  pasta: {pasta}", flush=True)
    print(f"Vai ler até {a.paginas} páginas: uns {1 + a.paginas // 8} a {3 + a.paginas // 4} min "
          f"(cada página nova no {a.notas}, mais o relatório no {a.llm}).\n", flush=True)
    conferir_servicos([a.notas, a.llm])

    if a.tor:
        global TOR, ABRIR_TOR
        pilha = contextlib.ExitStack()
        atexit.register(pilha.close)  # encerra o Tor no fim, no erro e no cancelamento
        try:
            TOR = ("127.0.0.1", int(pilha.enter_context(rede_tor()).rsplit(":", 1)[1]))  # "socks5h://127.0.0.1:PORTA"
        except FileNotFoundError:
            sys.exit("Tor: falta o programa tor (Linux: sudo apt install tor; macOS: brew install tor).")
        except RuntimeError as e:  # o tor não subiu
            sys.exit(f"Tor: {e}")
        except KeyboardInterrupt:
            sys.exit("\nCancelado.")
        ABRIR_TOR = abridor(TOR).open
        print(flush=True)

    try:
        print("[1/4] Bases oficiais de vulnerabilidade (NVD, CISA KEV, EPSS, OSV)…", flush=True)
        try:
            ordem, minimas, texto, resumo = bases(produto, dados)
        except (urllib.error.URLError, TimeoutError, ConnectionError, KeyError) as e:
            print(f"  As bases falharam ({e}); o relatório segue só com a busca.", flush=True)
            ordem, minimas, texto, resumo = [], {}, f"# Vulnerabilidades conhecidas: {produto}\n\nAs bases falharam: {e}\n", "falhou"
        (pasta / "01_vulnerabilidades.md").write_text(texto, encoding="utf-8")
        print(f"  → 01_vulnerabilidades.md ({resumo})\n", flush=True)

        print("[2/4] Busca no SearXNG…", flush=True)
        resultados, texto = buscar(produto, protecao, dados)
        (pasta / "02_busca.md").write_text(texto, encoding="utf-8")
        print(f"  → 02_busca.md ({len(resultados)} resultados)\n", flush=True)

        arquivo_notas = dados / "notas.jsonl"
        notas = {}
        if arquivo_notas.exists():
            for linha in arquivo_notas.read_text(encoding="utf-8").splitlines():
                n = json.loads(linha)
                notas[n["url"]] = n
        escolhidos = escolher(resultados)
        print(f"[3/4] Lendo e anotando até {a.paginas} página(s) com o {a.notas} "
              f"({len(escolhidos)} candidatas; a que não abre passa a vez à próxima)…", flush=True)
        usados = []
        for r in escolhidos:
            if len(usados) >= a.paginas:
                break
            rotulo = f"  ({len(usados) + 1}/{a.paginas}) [{r['grupo']}] {r['host']}"
            if r["url"] in notas:
                print(f"{rotulo}: já anotada", flush=True)
                usados.append(notas[r["url"]])
                continue
            try:
                titulo, conteudo = ler(r["url"])
            except (urllib.error.URLError, TimeoutError, ConnectionError, ValueError, OSError) as e:
                print(f"{rotulo}: não abriu ({cortar(e, 80)})", flush=True)
                continue
            if len(conteudo) < 200:
                print(f"{rotulo}: página quase vazia (deve precisar de JavaScript)", flush=True)
                continue
            (dados / "paginas" / f"{len(list((dados / 'paginas').iterdir())) + 1:03d}_{r['host']}.txt").write_text(
                f"{r['url']}\n{titulo}\n\n{conteudo}", encoding="utf-8")
            inicio = time.monotonic()
            try:
                resposta = json.loads(ollama(a.notas, PROMPT_NOTAS.format(
                    hoje=hoje, p=produto, q=protecao, titulo=titulo or r["titulo"], url=r["url"],
                    texto=cortar(conteudo, 12000)), esquema=NOTAS_ESQUEMA))
            except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, KeyError) as e:
                print(f"{rotulo}: a LLM falhou ({cortar(e, 80)})", flush=True)
                continue
            nota = {"url": r["url"], "titulo": titulo or r["titulo"], "grupo": r["grupo"],
                    "relevante": bool(resposta.get("relevante")), "fatos": resposta.get("fatos", [])[:8]}
            notas[r["url"]] = nota
            usados.append(nota)
            with open(arquivo_notas, "a", encoding="utf-8") as f:
                f.write(json.dumps(nota, ensure_ascii=False) + "\n")
            print(f"{rotulo}: {len(nota['fatos'])} fato(s) em {time.monotonic() - inicio:.0f} s", flush=True)
        descarregar(a.notas)

        fontes = [n for n in usados if n["relevante"] and n["fatos"]]
        texto = [f"# Notas por página: {produto}\n", f"{len(fontes)} de {len(usados)} página(s) lidas trouxeram fatos.\n"]
        blocos = []
        for num, n in enumerate(fontes, 2):
            texto.append(f"\n## [{num}] [{n['titulo'] or n['url']}]({n['url']})\n")
            texto += [f"- ({f['tipo']}) {f['fato']}" for f in n["fatos"]]
            blocos.append(f"[{num}] {n['titulo']} — {n['url']}\n"
                          + "\n".join(f"- ({f['tipo']}) {f['fato']}" for f in n["fatos"]))
        (pasta / "03_notas.md").write_text("\n".join(texto) + "\n", encoding="utf-8")
        print(f"  → 03_notas.md ({len(fontes)} fonte(s) com fatos)\n", flush=True)

        print(f"[4/4] Escrevendo o relatório com o {a.llm} (a resposta aparece aos poucos)…\n", flush=True)
        # ~40 mil caracteres de fatos cabem no num_ctx de 16384 junto com as bases e a resposta
        prompt = PROMPT_RELATORIO.format(hoje=hoje, p=produto, q=protecao, bases=bases_para_llm(ordem, minimas),
                                         fatos="\n\n".join(blocos)[:40000] or "Nenhuma página trouxe fatos.")
        (dados / "prompt_relatorio.txt").write_text(prompt, encoding="utf-8")
        try:
            analise = ollama(a.llm, prompt, ctx=16384, mostrar=True).strip()
        finally:
            descarregar(a.llm)
        analise = limpar_citacoes(analise, len(fontes) + 1)
        lista = [f"1. Bases oficiais (NVD, CISA KEV, EPSS, OSV): [01_vulnerabilidades.md](01_vulnerabilidades.md)"]
        lista += [f"{num}. [{n['titulo'] or n['url']}]({n['url']})" for num, n in enumerate(fontes, 2)]
        (pasta / "RELATORIO.md").write_text(
            f"# Como implantar {produto} sem falha de segurança\n\n"
            f"Data: {hoje}  \nProduto de proteção: {protecao}  \nModelos: {a.notas} (notas), {a.llm} (relatório)  \n"
            f"Coletas: [vulnerabilidades](01_vulnerabilidades.md) · [busca](02_busca.md) · [notas](03_notas.md)\n\n"
            f"> Escrito por uma LLM local a partir das fontes do fim. Confira cada ponto na fonte antes de usar.\n\n"
            f"{analise}\n\n## Fontes\n\n" + "\n".join(lista) + "\n", encoding="utf-8")
        print(f"\nRelatório: {pasta / 'RELATORIO.md'}", flush=True)
    except KeyboardInterrupt:
        descarregar(a.notas)
        descarregar(a.llm)
        sys.exit(f"\nCancelado. O que já foi anotado fica em {dados / 'notas.jsonl'} para a próxima vez.")


if __name__ == "__main__":
    main()
