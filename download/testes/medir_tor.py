"""Mede, no registro de rede do Chromium (--log-net-log), com --tor: para onde vão as conexões e se algum nome é
resolvido nesta máquina. Usa a rede Tor de verdade (rede_tor(): o Tor do sistema na 9050 ou um próprio, que fecha
no fim) e nenhum site real. Com proxy, o Chromium do Scrapling manda até o loopback para o proxy
(`--proxy-bypass-list=<-loopback>` vem do Playwright), e o Tor não alcança 127.0.0.1: a página não pode vir do site
de prova. Ela é entregue pelo próprio Chromium (`route.fulfill`, sem rede) em `http://medicao.invalid/externos`
e cita nomes `.invalid`, que não existem (imagem, dns-prefetch, preconnect, fetch), e um pedido de loopback para um
`Contador` em 127.0.0.2. O que se mede é se o Chromium tenta resolver esses nomes aqui ou os entrega ao SOCKS.

    python3 download/testes/medir_tor.py [--script CAMINHO/baixar_site.py] [--python PYTHON_COM_SCRAPLING]

`--script` troca o baixar_site.py medido (para medir a versão de antes da trava). Imprime os números; o teste
`test_privacidade.TorDeVerdade` usa `medir()`.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import site_prova

DOWNLOAD = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(DOWNLOAD.parent / "rede"))
from tor import rede_tor  # noqa: E402

ENDERECO = "http://medicao.invalid/externos"

# roda num processo à parte (o python que tem o Scrapling): abre a página como o baixar_site.py faz e deixa o
# Chromium gravar o registro de rede; fechar a sessão no fim é o que termina o arquivo
FILHO = r"""
import sys
sys.path.insert(0, sys.argv[1])
sys.path.insert(0, sys.argv[5])
import baixar_site as b
import scrapling.fetchers as f
import site_prova
original = f.StealthySession
class Sessao(original):
    def __init__(self, **kw):
        kw["extra_flags"] = list(kw.get("extra_flags") or []) + ["--log-net-log=" + sys.argv[3], "--net-log-capture-mode=Everything"]
        if sys.argv[7] == "sem-regra":  # controle: apaga toda regra de resolução (a última opção vence; a do Playwright vem antes)
            kw["extra_flags"] = [x for x in kw["extra_flags"] if not x.startswith("--host-resolver-rules")] + ["--host-resolver-rules="]
        super().__init__(**kw)
    def fetch(self, url, **kw):
        preparar = kw.pop("page_setup")
        def com_a_pagina(pagina):
            preparar(pagina)  # o que o baixar_site.py instala (a guarda, se houver) vem antes: esta rota roda primeiro
            pagina.route("http://medicao.invalid/**", lambda r: r.fulfill(
                body=site_prova.externos(sys.argv[6] or None), content_type="text/html; charset=utf-8"))
        return super().fetch(url, page_setup=com_a_pagina, **kw)
f.StealthySession = Sessao
b.TOR = ("127.0.0.1", int(sys.argv[2]))
b.SEMPRE_CHROMIUM = True
try:
    b.baixar(sys.argv[4], pagina=True, estados=b.explorar.Estados())  # rola e clica, como o --explorar
except OSError as e:
    print("falhou:", e, file=sys.stderr)
finally:
    if b.CHROMIUM:
        b.CHROMIUM.close()
"""


def ler_registro(caminho):
    """O JSON do net-log; se o Chromium morreu antes de fechá-lo, fecha o que faltou."""
    texto = Path(caminho).read_text(encoding="utf-8").rstrip()
    try:
        return json.loads(texto)
    except json.JSONDecodeError:
        return json.loads(texto.rstrip(",") + "]}")


def analisar(registro):
    """(conexões TCP, resoluções de nome, endereços pedidos) do registro de rede."""
    tipos = {v: k for k, v in registro["constants"]["logEventTypes"].items()}
    conexoes, resolucoes, urls = [], [], []
    for e in registro["events"]:
        nome, params = tipos.get(e["type"], "?"), e.get("params") or {}
        if nome == "TCP_CONNECT_ATTEMPT" and e["phase"] == 1:  # 1 = começo do evento
            conexoes.append(params.get("address"))
        elif nome == "URL_REQUEST_START_JOB" and e["phase"] == 1:
            urls.append(params.get("url"))
        elif nome in ("HOST_RESOLVER_MANAGER_JOB", "HOST_RESOLVER_DNS_TASK", "HOST_RESOLVER_MANAGER_REQUEST") \
                and e["phase"] == 1 and params.get("host"):
            resolucoes.append(params["host"])
    return conexoes, sorted(set(resolucoes)), urls


ENDERECO_STRACE = re.compile(r'sa_family=AF_INET6?, sin6?_port=htons\((\d+)\), (?:sin_addr=inet_addr\("([^"]+)"\)|'
                             r'sin6_flowinfo=[^,]+, inet_pton\(AF_INET6, "([^"]+)"|[^)]*\))')
UNIX_STRACE = re.compile(r'sa_family=AF_UNIX, sun_path=@?"([^"]*)"')


def analisar_strace(caminho):
    """(destinos IP:porta, caminhos unix) dos connect/sendto/sendmsg/sendmmsg de todos os processos (strace -f). Consulta DNS
    desta máquina = porta 53, ou o socket do systemd-resolved/nscd."""
    ips, unix = set(), set()
    for linha in Path(caminho).read_text(encoding="utf-8", errors="replace").splitlines():
        if m := ENDERECO_STRACE.search(linha):
            ips.add(f"{m.group(2) or m.group(3)}:{m.group(1)}")
        elif m := UNIX_STRACE.search(linha):
            unix.add(m.group(1))
    return sorted(ips), sorted(unix)


def medir(script=DOWNLOAD / "baixar_site.py", python=sys.executable, env=None, guardar=None, strace=False, sem_regra=False):
    """Abre `ENDERECO` no Chromium, pelo Tor, e devolve os números do registro de rede:
    {"socks": "127.0.0.1:PORTA", "conexoes": [...], "resolucoes": [...], "urls": [...], "pedidos_alvo": [...], ...}."""
    with site_prova.Contador() as alvo, rede_tor() as proxy, \
            tempfile.TemporaryDirectory(prefix="medir_tor_") as pasta:
        porta = proxy.rsplit(":", 1)[1]
        registro = Path(pasta) / "net.json"
        comando = ["strace", "-f", "-qq", "-e", "trace=connect,sendto,sendmsg,sendmmsg", "-o", str(Path(pasta) / "strace.txt")] \
            if strace else []
        r = subprocess.run([*comando, python, "-c", FILHO, str(Path(script).parent), porta, str(registro), ENDERECO,
                            str(Path(__file__).parent), alvo.url, "sem-regra" if sem_regra else ""], env=env or os.environ, capture_output=True,
                           text=True, timeout=600)
        if not registro.exists():
            raise RuntimeError(f"o Chromium não gravou o registro de rede\n{r.stderr[-2000:]}")
        if guardar:
            Path(guardar).write_bytes(registro.read_bytes())
        conexoes, resolucoes, urls = analisar(ler_registro(registro))
        so = analisar_strace(Path(pasta) / "strace.txt") if strace and (Path(pasta) / "strace.txt").exists() else None
        return {"strace_ips": so and so[0], "strace_unix": so and so[1], **{"socks": f"127.0.0.1:{porta}", "alvo": alvo.url.removeprefix("http://"), "conexoes": conexoes,
                "resolucoes": resolucoes, "urls": urls, "pedidos_alvo": list(alvo.pedidos),
                "conexoes_alvo": alvo.conexoes, "stderr": r.stderr}}


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--script", default=str(DOWNLOAD / "baixar_site.py"))
    p.add_argument("--python", default=sys.executable)
    p.add_argument("--strace", action="store_true", help="também olha os connect/sendto de todos os processos")
    p.add_argument("--sem-regra", action="store_true", help="controle: o Chromium sobe sem nenhuma regra de resolução")
    p.add_argument("--guardar", help="copia o registro de rede bruto para este arquivo")
    a = p.parse_args()
    m = medir(a.script, a.python, guardar=a.guardar, strace=a.strace, sem_regra=a.sem_regra)
    print(json.dumps(m, indent=1, ensure_ascii=False))
