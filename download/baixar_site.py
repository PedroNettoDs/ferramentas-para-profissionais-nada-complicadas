#!/usr/bin/env python3
"""Salva o código-fonte de um site: o HTML de cada página e os arquivos que elas usam.

Uso:
    python3 baixar_site.py https://www.exemplo.com/
    python3 baixar_site.py -o pasta_destino https://www.exemplo.com/
    python3 baixar_site.py --profunda -o pasta_do_caso https://t.co/abc123
    python3 baixar_site.py --explorar https://www.exemplo.com/

Antes de baixar, segue os redirecionamentos do endereço, inclusive os que a
própria página faz (meta refresh, location.replace), como os de encurtadores
(t.co, bit.ly): o site baixado é o do fim da cadeia. Depois soma as páginas do
sitemap.xml e segue os links internos (mesmo domínio) até não achar página
nova ou chegar ao --limite. O robots.txt só vale com --respeitar-robots.
Certificado inválido não para o download: o aviso sai na tela e o pedido segue
sem verificar. Host que barra o pedido comum (403, 406, 429, 503: muitos barram
quem diz ser navegador mas não tem a impressão digital TLS de um) passa a ser
pedido como um Chrome de verdade, pelo curl_cffi, o motor de download do
Scrapling; ele é instalado num ambiente temporário só quando precisa. Com
--navegador (ou quando o host barra até o curl_cffi, como no desafio do
Cloudflare), cada página abre num Chromium de verdade pelo Scrapling: roda o
JavaScript, salva o HTML montado e resolve o Cloudflare. O Chromium (uns 700 MB)
fica em ~/.cache/ms-playwright depois da primeira vez. Com --tor, todo pedido ao site (e a resolução do nome dele) passa
pela rede Tor (rede/tor.py) e a rota de cada circuito aparece na tela: o site vê o IP de saída
do Tor, não o seu; na busca profunda, as consultas (RDAP, WHOIS, ip-api, DNS) também. Muitos sites
bloqueiam ou pedem captcha a quem vem do Tor.

Só pede endereço público: o que uma página (ou um redirecionamento) manda para localhost, para um IP local ou de
rede interna, ou para um nome que resolve para um deles, é recusado e anotado (recusado: ...). A exceção é o
endereço que você digitou, se ele já é local (cópia de um site desta máquina): esse host com essa porta, com aviso.

Na pasta de destino (padrão: ./<domínio>/) ficam:
    paginas/     o HTML de cada página, byte a byte como o servidor mandou
    arquivos/    CSS, JavaScript, imagens e ícones citados nas páginas, por domínio
    indice.tsv   qual arquivo veio de qual endereço

--profunda também investiga o endereço: DNS, dono do domínio, hospedagem,
certificado, todo o tráfego do download e o conteúdo das páginas. Cada coleta
vira um relatório numa pasta só do link (<destino>/<link>/) e, no fim, uma LLM
local (Ollama, --llm) analisa tudo. Ver busca_profunda.py.

--explorar liga o Chromium sozinho (como o --navegador) e, em cada página, rola
até parar de trazer conteúdo e clica em "próxima" e "carregar mais". Só clica em
controle sem endereço próprio, visível, fora de formulário e sem palavra proibida
(sair, excluir, comprar...). Tetos por página: 300 rolagens, 200 cliques e 15
minutos. Na dúvida das regras, pergunta à IA local (só o Ollama desta máquina,
modelo do --llm, nunca pelo Tor); sem Ollama, avisa e segue só com as regras.
Ver explorar.py.

O HTML salvo é o que o servidor entrega, antes de o JavaScript rodar (com
--navegador ou --explorar, o já montado): sem ele, conteúdo que o site só monta
no navegador não aparece. Rodar de novo baixa tudo outra vez e sobrescreve.
Ctrl+C (ou Cancelar na janela) durante o download para de baixar e segue com o
que já veio.

Só biblioteca padrão, mais o curl_cffi quando um site barra e o Scrapling com
--navegador ou --explorar (os dois num ambiente temporário).
"""
import argparse
import atexit
import codecs
import hashlib
import html
import http.client
import http.cookiejar
import importlib
import io
import ipaddress
import logging
import re
import select
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
import urllib.response
import urllib.robotparser
import venv
import zlib
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import quote, unquote, urljoin, urlsplit

import busca_profunda
import explorar

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "rede"))
from tor import rede_tor, via_tor  # noqa: E402  (o Tor comum das ferramentas: rede/tor.py)

# sem isso alguns servidores recusam o pedido
AGENTE = "Mozilla/5.0 (X11; Linux x86_64; rv:140.0) Gecko/20100101 Firefox/140.0"
CABECALHOS = {"User-Agent": AGENTE,
              "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
              "Accept-Language": "pt-BR,pt;q=0.9,en;q=0.8",
              "Accept-Encoding": "gzip, deflate",
              "Referer": "",
              "Origin": ""}
ERROS = (OSError, http.client.HTTPException)  # rede fora, 404, resposta cortada
SEGURO = ":/?#[]@!$&'()*+,;=%~"  # o que quote() deixa como está num endereço
# tag → atributos que apontam para um arquivo usado pela página
ARQUIVOS = {"script": ("src",), "img": ("src", "data-src"), "source": ("src",),
            "video": ("src", "poster"), "audio": ("src",), "use": ("href", "xlink:href")}
# Redirecionamento feito pela página: <meta http-equiv="refresh" content="0;URL=...">
# e location.replace("...") / location.href = "...".
REFRESH = re.compile(r"""<meta[^>]+http-equiv\s*=\s*["']?refresh[^>]+content\s*=\s*["']?"""
                     r"""\s*\d*\s*[;,]\s*url\s*=\s*["']?([^"'>]+)""", re.I)
LOCATION_JS = re.compile(r"""location\.(?:replace|assign)\(\s*["']([^"']+)["']"""
                         r"""|location(?:\.href)?\s*=\s*["']([^"']+)["']""")

TRAFEGO = []       # um registro por pedido, na ordem: a busca profunda analisa
CERTIFICADOS = {}  # host → certificado (DER) que o servidor apresentou
INVALIDOS = {}     # host → por que o certificado não passou; esses seguem sem verificar
COOKIES = http.cookiejar.CookieJar()  # alguns sites só redirecionam certo com os cookies de volta
TOR = None         # (host, porta) do SOCKS do Tor com --tor: todo pedido ao site passa por ele
BLOQUEIO = (403, 406, 429, 503)  # respostas de quem barra robô
# fim de endereço que é arquivo, não página: nunca abre no Chromium
NAO_PAGINA = (".xml", ".gz", ".json", ".txt", ".csv", ".pdf", ".zip", ".rar", ".7z", ".tar", ".exe", ".apk",
              ".dmg", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".jpg", ".jpeg", ".png", ".gif",
              ".webp", ".svg", ".ico", ".mp3", ".mp4", ".webm", ".mov", ".js", ".css", ".woff", ".woff2")
LIBERADO = None    # (host, porta) que a pessoa digitou e já é local: o único endereço local aceito (executar())
RESOLVIDOS = {}    # nome → IPs que o sistema devolveu (sem --tor; cada nome é resolvido uma vez por execução)
BARRADOS = set()   # hosts que barraram o pedido comum: seguem pedidos como navegador
NAVEGADOR = None   # curl_cffi.requests, carregado na primeira vez que um host barra
RECUSAM = set()    # hosts que barram até o modo navegador: as páginas deles abrem no Chromium
SEMPRE_CHROMIUM = False  # --navegador: toda página abre no Chromium
CHROMIUM = None    # sessão do Scrapling (Chromium aberto), criada na primeira página que precisa
AMBIENTE = None    # python do ambiente temporário onde curl_cffi e Scrapling são instalados


class Falha(OSError):
    """Resposta 4xx/5xx ou redirecionamento sem fim."""


class Recusado(Falha):
    """Endereço que a ferramenta não pede: não é http(s), é malformado, é local ou é de rede interna."""


class Local(Recusado):
    """Recusado por ser local ou de rede interna: a única recusa que o endereço digitado pode dispensar."""


class Coletor(HTMLParser):
    """Separa os endereços de uma página em páginas (<a>) e arquivos (CSS, JS, imagens)."""

    def __init__(self):
        super().__init__()
        self.paginas, self.arquivos = [], []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "a":
            achados, lista = [a.get("href")], self.paginas
        elif tag == "link" and {"stylesheet", "icon"} & set((a.get("rel") or "").lower().split()):
            achados, lista = [a.get("href")], self.arquivos
        else:
            achados, lista = [a.get(k) for k in ARQUIVOS.get(tag, ())], self.arquivos
        lista += [x for x in achados if x]


def absolutas(base, links):
    """Endereços http(s) completos e sem #fragmento; mailto:, tel: e afins ficam de fora."""
    for link in links:
        try:
            u = urlsplit(urljoin(base, link.strip()))
        except ValueError:  # endereço malformado no HTML
            continue
        if u.scheme in ("http", "https"):
            yield u._replace(path=u.path or "/", fragment="").geturl()


def dominio(url):
    return urlsplit(url).netloc.lower().removeprefix("www.")


PORTA_PADRAO = {"http": 80, "https": 443}
NOMES_INTERNOS = ("localhost", "local", "localdomain", "internal", "lan", "intranet", "corp", "home")
IPV6_COM_IPV4 = (ipaddress.ip_network("::/96"), ipaddress.ip_network("64:ff9b::/96"))  # o IPv4 vem nos 32 bits finais


def ip_escrito(host):
    """O IP que o host escreve, em qualquer forma que o navegador entende (127.1, 0x7f.0.0.1, 2130706433, 0177.0.0.1,
    ::1, ::ffff:127.0.0.1), ou None se é um nome. ValueError: termina em número mas não fecha um IP."""
    try:
        return ipaddress.ip_address(host)
    except ValueError:
        pass
    partes = host.rstrip(".").split(".")
    if not re.fullmatch(r"\d+|0[xX][0-9a-fA-F]*", partes[-1]):
        return None
    numeros = [int(p, 16 if p[:2] in ("0x", "0X") else 8 if p[:1] == "0" and len(p) > 1 else 10) for p in partes]
    if len(numeros) > 4 or any(n > 255 for n in numeros[:-1]) or numeros[-1] >= 256 ** (5 - len(numeros)):
        raise ValueError(host)
    return ipaddress.IPv4Address(numeros[-1] + sum(n << 8 * (3 - i) for i, n in enumerate(numeros[:-1])))


def ip_publico(ip):
    """Só IP de fora: loopback, rede privada, 169.254/16, 0.0.0.0, CGNAT e multicast não. O IPv4 escondido num
    IPv6 (::ffff:127.0.0.1, 6to4, NAT64) vale pelo IPv4."""
    if ip.version == 6:
        embutido = ip.ipv4_mapped or ip.sixtofour
        if embutido is None and any(ip in rede for rede in IPV6_COM_IPV4):
            embutido = ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
        if embutido is not None:
            return ip_publico(embutido)
    return ip.is_global and not ip.is_multicast


def nome_interno(host):
    host = host.lower().rstrip(".")
    return "." not in host or host.rsplit(".", 1)[1] in NOMES_INTERNOS or host.endswith(".home.arpa")


def resolver_nome(host):
    """Todos os IPs que o sistema devolve para o nome (só sem --tor: com ele o nome não é resolvido aqui)."""
    if host not in RESOLVIDOS:
        RESOLVIDOS[host] = sorted({a[4][0] for a in socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)})
    return RESOLVIDOS[host]


def checar_endereco(url, resolve=resolver_nome):
    """Levanta Recusado se o endereço não é público: só http e https; IP escrito que não é de fora; localhost e
    nome de rede interna. Sem --tor, o nome é resolvido por `resolve` e todo IP devolvido precisa ser público.
    Com --tor o nome não é resolvido aqui (o Tor o resolve na saída): só o IP escrito é conferido. A exceção é
    o (host, porta) que a pessoa digitou, quando ele já é local (LIBERADO)."""
    if re.search(r"[\\\s\x00-\x1f\x7f]", url):  # o navegador lê "\" como "/": o host dele não seria o do Python
        raise Recusado("endereço com barra invertida, espaço ou caractere de controle")
    try:
        u = urlsplit(url)
    except ValueError:  # colchete sem par (http://[)
        raise Recusado("endereço malformado") from None
    if u.scheme not in PORTA_PADRAO:
        raise Recusado(f"{u.scheme or 'sem esquema'}: só http e https")
    try:
        host, porta = u.hostname, u.port or PORTA_PADRAO[u.scheme]
    except ValueError:
        raise Recusado("porta inválida") from None
    if not host:
        raise Recusado("sem host")
    if "%" in host:  # o curl e o Chromium decodificam o %XX do host (127.0.0.%31 vira 127.0.0.1); o Python, não
        raise Recusado(f"{host}: host com %")
    try:
        host.encode("idna")  # o que o sistema e o Tor fazem com o nome antes de resolver
    except UnicodeError:  # a..b, rótulo de mais de 63 letras: o erro deles não é OSError e derrubava o download
        raise Recusado(f"{host[:80]}: nome de host malformado") from None
    if (host, porta) == LIBERADO:
        return
    try:
        ip = ip_escrito(host)
    except ValueError:
        raise Recusado(f"{host} termina em número, mas não é um IP") from None
    if ip is not None:
        if not ip_publico(ip):
            raise Local(f"{host} é um IP local ou de rede interna" + (f" ({ip})" if str(ip) != host else ""))
        return
    if nome_interno(host):
        raise Local(f"{host} é um nome local ou de rede interna")
    if not TOR:
        for achado in resolve(host):
            if not ip_publico(ipaddress.ip_address(achado)):
                raise Local(f"{host} resolve para {achado}, que é local ou de rede interna")


def conectar_em(ips, porta):
    """Conexão TCP no primeiro IP que atende. Os IPs são os que a conferência viu: o nome não é resolvido de novo
    (um nome que muda de IP entre a conferência e a conexão, DNS rebinding, não chega a outro destino)."""
    erro = OSError("sem endereço")
    for ip in ips:
        try:
            return socket.create_connection((ip, porta), 30)
        except OSError as e:
            erro = e
    raise erro


def conferir(url, pagina=None):
    """checar_endereco() que anota a recusa: na tela e no TRAFEGO (`pagina`: a página do Chromium que pediu)."""
    try:
        checar_endereco(url)
    except Recusado as e:
        TRAFEGO.append({"hora": time.strftime("%H:%M:%S"), "url": url, "erro": f"recusado: {e}", "recusado": True,
                        **({"chromium": True, "pagina": pagina} if pagina else {})})
        print(f"  recusado: {url} ({e})", file=sys.stderr, flush=True)
        raise


def conectar(u, req, verificar):
    """Abre a conexão e manda o GET. Devolve (conexão, resposta, IP e TLS do outro lado)."""
    alvo = u.netloc.rpartition("@")[2]  # host:porta, sem usuário:senha
    ctx = None
    if u.scheme == "https":
        ctx = ssl.create_default_context()
        if not verificar:
            ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE
        conexao = http.client.HTTPSConnection(alvo, timeout=30, context=ctx)
    else:
        conexao = http.client.HTTPConnection(alvo, timeout=30)
    porta = u.port or (443 if ctx else 80)
    s = None
    if TOR:  # com a conexão já aberta pelo Tor, o http.client não abre uma direta
        s = via_tor(TOR, u.hostname, porta)
    elif u.hostname in RESOLVIDOS:  # nome conferido: conecta no IP que a conferência aprovou
        s = conectar_em(RESOLVIDOS[u.hostname], porta)
    if s:
        try:
            conexao.sock = ctx.wrap_socket(s, server_hostname=u.hostname) if ctx else s
        except BaseException:
            s.close()
            raise
    conexao.request("GET", (u.path or "/") + (f"?{u.query}" if u.query else ""),
                    headers=dict(req.header_items()))
    s = conexao.sock  # lido antes da resposta: depois dela a conexão pode já ter fechado
    rede = {"tor": True} if TOR else {"ip": s.getpeername()[0]}  # pelo Tor, o IP do site não chega aqui
    if u.scheme == "https":
        rede.update(tls=s.version(), cifra=s.cipher()[0])
        CERTIFICADOS[u.hostname] = s.getpeercert(binary_form=True)
    return conexao, conexao.getresponse(), rede


def instalar(pacote):
    """Instala o pacote num ambiente temporário (criado na primeira vez, apagado no fim) e o deixa importável."""
    global AMBIENTE
    try:
        if AMBIENTE is None:
            pasta = tempfile.mkdtemp(prefix="baixar_site_env_")
            atexit.register(shutil.rmtree, pasta, True)
            venv.create(pasta, with_pip=True)
            AMBIENTE = str(Path(pasta) / "bin" / "python")
            sys.path.insert(0, subprocess.check_output(
                [AMBIENTE, "-c", "import sysconfig; print(sysconfig.get_paths()['purelib'])"], text=True).strip())
        subprocess.run([AMBIENTE, "-m", "pip", "install", "-q", "--disable-pip-version-check", pacote], check=True)
    except (OSError, subprocess.CalledProcessError) as e:
        raise OSError(f"não deu para instalar {pacote} ({e}); falta o python3-venv?") from e
    importlib.invalidate_caches()  # o import precisa ver a pasta que acabou de ganhar o pacote


def navegador():
    """curl_cffi, o motor de download do Scrapling: pede com a impressão digital TLS e os cabeçalhos
    de um Chrome de verdade. Na primeira vez, instala num ambiente temporário que some no fim."""
    global NAVEGADOR
    if NAVEGADOR:
        return NAVEGADOR
    try:
        from curl_cffi import requests as cr
    except ImportError:
        print("  preparando o modo navegador (curl_cffi, só nesta execução)…", file=sys.stderr, flush=True)
        instalar("curl_cffi")
        from curl_cffi import requests as cr
    NAVEGADOR = cr
    return cr


PAGINA_NO_CHROMIUM = None  # a página que o Chromium está abrindo: entra no registro das recusas do guarda_do_chromium


def ligar(a, b, um_pedido=False):
    """Copia os bytes nos dois sentidos até um lado fechar (ou 5 minutos sem movimento). `um_pedido`: depois que
    b começou a responder, qualquer byte novo de a encerra. Um pedido seguinte numa conexão reaproveitada iria ao
    destino do primeiro, sem conferência; o Chromium o repete numa conexão nova."""
    pares, respondeu = {a: b, b: a}, False
    while True:
        prontos = select.select(list(pares), [], [], 300)[0]
        if not prontos:
            return
        for origem in prontos:
            dados = origem.recv(65536)
            if not dados or (um_pedido and respondeu and origem is a):
                return
            respondeu = respondeu or origem is b
            pares[origem].sendall(dados)


def atender_chromium(cliente):
    """Um pedido do Chromium ao guarda: confere o destino (conferir) e só então conecta, no IP que o nome tinha na
    conferência. CONNECT (https, ws) vira um túnel; GET http:// é repassado com a conexão fechada ao fim."""
    destino = None
    try:
        cliente.settimeout(60)
        cabeca = b""
        while b"\r\n\r\n" not in cabeca and len(cabeca) < 1 << 20:
            bloco = cliente.recv(65536)
            if not bloco:
                return
            cabeca += bloco
        cabeca, _, resto = cabeca.partition(b"\r\n\r\n")
        linhas = cabeca.decode("latin-1").split("\r\n")
        metodo, alvo, versao = linhas[0].split(" ", 2)
        if metodo == "CONNECT":
            host, _, porta = alvo.rpartition(":")
            url = f"https://{host}:{porta}/"
        else:
            u = urlsplit(alvo)
            url, host, porta = alvo, u.hostname, u.port or PORTA_PADRAO.get(u.scheme, 80)
            linhas = [f"{metodo} {u.path or '/'}{'?' + u.query if u.query else ''} {versao}"] + [
                l for l in linhas[1:] if not l.lower().startswith(("proxy-", "connection:"))] + ["Connection: close"]
        try:
            conferir(url, PAGINA_NO_CHROMIUM)
            ip = ip_escrito(host.strip("[]"))
            ips = [str(ip)] if ip is not None else resolver_nome(host)
        except (Recusado, OSError):
            cliente.sendall(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
            return
        try:
            destino = conectar_em(ips, int(porta))
        except OSError:
            cliente.sendall(b"HTTP/1.1 502 Bad Gateway\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
            return
        if metodo == "CONNECT":
            cliente.sendall(b"HTTP/1.1 200 Connection Established\r\n\r\n")
        else:
            destino.sendall("\r\n".join(linhas).encode("latin-1") + b"\r\n\r\n" + resto)
        ligar(cliente, destino, um_pedido=metodo != "CONNECT")
    except (OSError, ValueError):
        pass
    finally:
        cliente.close()
        if destino:
            destino.close()


def guarda_do_chromium():
    """Sem --tor, o Chromium pede tudo por este proxy local (porta que o sistema escolher): todo pedido dele,
    inclusive redirecionamento, iframe, WebSocket e preconnect, passa por conferir() antes de abrir a conexão. A
    rota do Playwright (abrir_no_chromium) só vê o primeiro endereço de cada pedido. Devolve o endereço do proxy."""
    servidor = socket.create_server(("127.0.0.1", 0))

    def aceitar():
        while True:
            cliente = servidor.accept()[0]
            threading.Thread(target=atender_chromium, args=(cliente,), daemon=True).start()

    threading.Thread(target=aceitar, daemon=True).start()
    return f"http://127.0.0.1:{servidor.getsockname()[1]}"


def chromium():
    """Sessão do Scrapling com um Chromium de verdade, aberta na primeira página que precisa e fechada
    no fim. O Scrapling vai para o ambiente temporário; o Chromium (uns 700 MB) fica em
    ~/.cache/ms-playwright, baixado só na primeira vez."""
    global CHROMIUM
    if CHROMIUM:
        return CHROMIUM
    try:
        from scrapling.fetchers import StealthySession
    except ImportError:
        print("  preparando o navegador de verdade (Scrapling, só nesta execução)…", file=sys.stderr, flush=True)
        instalar("scrapling[fetchers]")
        from scrapling.fetchers import StealthySession
    logging.getLogger("scrapling").setLevel(logging.WARNING)  # sem as duas linhas por página; falhas ainda aparecem
    try:  # já baixado, não faz nada
        subprocess.run([AMBIENTE or sys.executable, "-m", "patchright", "install", "chromium"], check=True)
    except (OSError, subprocess.CalledProcessError) as e:
        raise OSError(f"não deu para baixar o Chromium ({e})") from e
    CHROMIUM = StealthySession(
        headless=True, network_idle=True, solve_cloudflare=True,
        google_search=False,  # sem fingir que veio do Google: o site vê o pedido como ele é
        block_webrtc=True,    # o WebRTC não vaza o seu IP por fora do Tor
        additional_args={"ignore_https_errors": True},  # certificado inválido: anotado pelo pedido comum
        proxy=f"socks5://{TOR[0]}:{TOR[1]}" if TOR else guarda_do_chromium(),  # socks5: o Tor resolve o nome
        # loopback também vai ao proxy (o Tor o recusa; o guarda só o aceita se foi digitado). O Playwright já põe
        # esta opção; aqui ela não depende dele. A trava de DNS (só com --tor): nenhum nome é resolvido aqui, nem
        # pelo pré-carregamento. O Playwright põe a mesma regra entre aspas e o Chromium não a aplica (medido: os
        # nomes seguiam intactos no registro de rede); esta, sem aspas, vale
        extra_flags=["--proxy-bypass-list=<-loopback>"]
        + ([f"--host-resolver-rules=MAP * ~NOTFOUND , EXCLUDE {TOR[0]}"] if TOR else []))
    CHROMIUM.start()
    atexit.register(CHROMIUM.close)  # roda antes de apagar o ambiente (atexit é do último para o primeiro)
    return CHROMIUM


IA = None  # explorar.IA do --explorar: o Ollama local na dúvida das regras; o main() descarrega o modelo no fim


def abrir_no_chromium(url, estados=None):
    """A página aberta no Chromium: roda o JavaScript, segue os redirecionamentos dele e resolve o
    desafio do Cloudflare. Devolve o HTML já montado. Cada resposta que a página recebe (scripts,
    rastreadores, APIs) vai para o TRAFEGO. Com `estados` (um explorar.Estados), a página é explorada
    (explorar.py) e ele recebe os estados em que um clique trocou o conteúdo e, se um clique navegou, o
    endereço novo; nesse caso o HTML e o endereço devolvidos são os da página antes do clique."""
    global PAGINA_NO_CHROMIUM
    conferir(url)
    sessao = chromium()
    PAGINA_NO_CHROMIUM = url
    abertas, recusas = [], []

    def anotar(r):
        tipo = r.request.resource_type
        try:
            if tipo == "document" and r.request.frame.parent_frame:
                tipo = "iframe"
        except Exception:  # pedido de service worker não tem frame
            pass
        TRAFEGO.append({"hora": time.strftime("%H:%M:%S"), "url": r.url, "metodo": r.request.method,
                        "status": r.status, "motivo": r.status_text,
                        "cabecalhos": list(r.headers.items()), "tipo": tipo,
                        "chromium": True, "pagina": url, **({"tor": True} if TOR else {})})

    def guarda(rota):
        """Todo pedido da página (arquivo, fetch, redirecionamento) passa pela conferência; o local é abortado."""
        pedido = rota.request
        if pedido.url.startswith(("data:", "blob:", "about:")):
            return rota.fallback()
        try:
            conferir(pedido.url, url)
        except Recusado as e:
            if pedido.is_navigation_request() and not pedido.frame.parent_frame:
                recusas.append(e)  # o documento da própria aba: a página não abre
            return rota.abort("blockedbyclient")
        except OSError:  # o nome não resolve: o Chromium falha sozinho
            pass
        rota.fallback()

    def preparar(pagina):
        abertas.append(pagina)
        pagina.on("response", anotar)
        pagina.route("**/*", guarda)

    try:
        extra = {}
        if estados is not None:
            def explorar_pagina(pagina):
                explorar.explorar(pagina, estados, ia=IA)  # o Scrapling lê o HTML depois daqui: é o estado final
            extra["page_action"] = explorar_pagina
        p = sessao.fetch(url, page_setup=preparar, **extra)
    except Exception as e:  # erros do Playwright não são OSError
        TRAFEGO.append({"hora": time.strftime("%H:%M:%S"), "url": url, "erro": str(e).splitlines()[0],
                        "tipo": "document", "chromium": True})
        if recusas:
            raise recusas[0] from e
        raise OSError(f"Chromium: {str(e).splitlines()[0]}") from e
    finally:
        for pagina in abertas:  # a sessão reaproveita a aba: sem isso, a próxima página anota em dobro
            pagina.remove_listener("response", anotar)
            try:
                pagina.unroute("**/*", guarda)
            except Exception:  # a aba já fechou (página que falhou): não esconde o erro de verdade
                pass
    cabecalhos = http.client.HTTPMessage()
    if estados is not None and estados.html is not None:  # a aba foi para outra página: vale a de antes do clique.
        # O status e os cabeçalhos de `p` já são os do destino: um 404 lá não perde a página explorada
        cabecalhos["Content-Type"] = "text/html; charset=utf-8"
        return estados.html.encode("utf-8"), estados.url, cabecalhos
    if p.status >= 400:
        raise Falha(f"HTTP {p.status} (Chromium)")
    for k, v in p.headers.items():
        cabecalhos[k] = v
    if "html" in cabecalhos.get_content_type():  # o corpo agora é o HTML montado, nessa codificação
        cabecalhos.replace_header("Content-Type", f"text/html; charset={p.encoding or 'utf-8'}")
    return p.body, p.url, cabecalhos


def prender_nome(u):
    """Opções do curl. Sem --tor, RESOLVE: o nome conferido só conecta nos IPs que a conferência aprovou. Com
    --tor, NOPROXY vazio: o curl obedece o `no_proxy` do ambiente mesmo com o proxy posto aqui, e o host listado
    ali sairia direto, por fora do Tor."""
    from curl_cffi import CurlOpt
    if TOR:
        return {CurlOpt.NOPROXY: ""}
    if u.hostname not in RESOLVIDOS:
        return None
    porta = u.port or PORTA_PADRAO[u.scheme]
    ips = ",".join(f"[{i}]" if ":" in i else i for i in RESOLVIDOS[u.hostname])
    return {CurlOpt.RESOLVE: [f"{u.hostname}:{porta}:{ips}"]}


def pedir_como_navegador(url):
    """O GET de pedir(), com a cara de um Chrome (curl_cffi), para o host que barrou o pedido comum."""
    conferir(url)  # antes de carregar o curl_cffi: nenhum caminho de pedido pula a conferência
    u = urlsplit(url)
    cr = navegador()
    req = urllib.request.Request(url)
    COOKIES.add_cookie_header(req)
    cookie = req.get_header("Cookie")
    registro = {"hora": time.strftime("%H:%M:%S"), "url": url, "navegador": True}
    TRAFEGO.append(registro)
    inicio = time.monotonic()
    try:
        r = cr.get(url, impersonate="chrome", allow_redirects=False, timeout=60,
                   headers={"Cookie": cookie} if cookie else None,
                   proxy=f"socks5h://{TOR[0]}:{TOR[1]}" if TOR else None,  # socks5h: o Tor resolve o nome
                   curl_options=prender_nome(u),
                   verify=u.hostname not in INVALIDOS)
    except OSError as e:  # os erros do curl_cffi são OSError
        registro["erro"] = str(e) or type(e).__name__
        raise
    cabecalhos = http.client.HTTPMessage()
    for k, v in r.headers.multi_items():
        cabecalhos[k] = v  # acrescenta: os vários Set-Cookie ficam
    COOKIES.extract_cookies(urllib.response.addinfourl(io.BytesIO(), cabecalhos, url), req)
    registro.update({"tor": True} if TOR else {"ip": r.primary_ip}, status=r.status_code, motivo=r.reason,
                    cabecalhos=r.headers.multi_items(), bytes=len(r.content),
                    ms=round((time.monotonic() - inicio) * 1000))
    return r.status_code, cabecalhos, r.content  # o curl_cffi já descomprime


def pedir(url):
    """Um GET sem seguir redirecionamento; anota no TRAFEGO. Devolve (status, cabeçalhos, corpo).
    O host que barra o pedido comum (BLOQUEIO) passa a ser pedido como navegador. Endereço que não é público
    (checar_endereco) é recusado antes de qualquer conexão, sem segunda tentativa por outro caminho."""
    conferir(url)
    u = urlsplit(url)
    if u.hostname in BARRADOS:
        return pedir_como_navegador(url)
    u = urlsplit(url)
    d = dominio(url)
    CABECALHOS["Referer"] = d
    CABECALHOS["Origin"] = d
    req = urllib.request.Request(url, headers=CABECALHOS)
    COOKIES.add_cookie_header(req)
    registro = {"hora": time.strftime("%H:%M:%S"), "url": url}
    TRAFEGO.append(registro)
    inicio = time.monotonic()
    try:
        try:
            conexao, resposta, rede = conectar(u, req, u.hostname not in INVALIDOS)
        except ssl.SSLCertVerificationError as e:
            INVALIDOS[u.hostname] = e.verify_message
            print(f"  certificado inválido em {u.hostname} ({e.verify_message}): seguindo sem verificar",
                  file=sys.stderr)
            conexao, resposta, rede = conectar(u, req, False)
        corpo = resposta.read()
        conexao.close()
    except ERROS as e:
        registro["erro"] = str(e) or type(e).__name__
        raise
    COOKIES.extract_cookies(resposta, req)
    if (resposta.getheader("Content-Encoding") or "").lower() in ("gzip", "x-gzip", "deflate"):
        try:
            corpo = zlib.decompress(corpo, 47)  # 47: aceita gzip e zlib
        except zlib.error:
            pass  # fica como veio
    registro.update(rede, status=resposta.status, motivo=resposta.reason,
                    cabecalhos=resposta.getheaders(), bytes=len(corpo),
                    ms=round((time.monotonic() - inicio) * 1000))
    if u.hostname in INVALIDOS:
        registro["certificado_invalido"] = INVALIDOS[u.hostname]
    if resposta.status in BLOQUEIO:
        BARRADOS.add(u.hostname)
        print(f"  {u.hostname} barrou o pedido comum (HTTP {resposta.status}): repetindo como navegador",
              file=sys.stderr, flush=True)
        return pedir_como_navegador(url)
    return resposta.status, resposta.msg, corpo


def baixar(url, pagina=False, estados=None):
    """Devolve (corpo em bytes, endereço final depois dos redirecionamentos, cabeçalhos).
    Página (pagina=True) abre no Chromium com --navegador, ou quando o host barra até o modo navegador.
    `estados` (um explorar.Estados) pede a exploração da página, só quando ela abre no Chromium."""
    url = quote(url, safe=SEGURO)  # espaço e acento não passam crus
    u = urlsplit(url)
    if pagina and u.path.lower().endswith(NAO_PAGINA):
        pagina = False  # link para arquivo: o Chromium não ajuda e leva segundos por arquivo
    if pagina and (SEMPRE_CHROMIUM or u.hostname in RECUSAM):
        return abrir_no_chromium(url, estados)
    for _ in range(20):
        status, cabecalhos, corpo = pedir(url)
        if status in (301, 302, 303, 307, 308) and cabecalhos.get("Location"):
            try:
                url = quote(urljoin(url, cabecalhos["Location"].strip()), safe=SEGURO)
            except ValueError:  # Location: http://[
                raise Falha("redirecionamento para endereço malformado") from None
            continue
        host = urlsplit(url).hostname
        if pagina and status in BLOQUEIO and host in BARRADOS:  # barrado de novo, já como navegador
            RECUSAM.add(host)
            print(f"  {host} barra até o modo navegador (HTTP {status}): abrindo no Chromium",
                  file=sys.stderr, flush=True)
            return abrir_no_chromium(url, estados)
        if status >= 400:
            raise Falha(f"HTTP {status}")
        return corpo, url, cabecalhos
    raise Falha("redirecionamentos demais")


def codificacao(cabecalhos):
    """A codificação que a resposta declara; sem ela, ou com uma que o Python não conhece (utf8mb4), UTF-8."""
    nome = cabecalhos.get_content_charset() or "utf-8"
    try:
        codecs.lookup(nome)
    except LookupError:
        return "utf-8"
    return nome


def resolver(url):
    """Endereço final, seguindo também o redirecionamento feito pela página, que encurtadores
    como o t.co mandam a navegadores. Só página pequena conta: numa página de verdade, um
    location= no meio do JavaScript não é redirecionamento."""
    for _ in range(5):
        corpo, final, cabecalhos = baixar(url, pagina=True)
        if cabecalhos.get_content_type() != "text/html" or len(corpo) > 20_000:
            return final
        texto = corpo.decode(codificacao(cabecalhos), "replace")
        achado = REFRESH.search(texto) or LOCATION_JS.search(texto)
        if not achado:
            return final
        alvo = html.unescape(next(g for g in achado.groups() if g)).replace("\\/", "/")
        proximo = next(absolutas(final, [alvo]), None)
        if not proximo or proximo == final:
            return final
        url = proximo
    return final


def caminho_local(url, com_dominio):
    """Caminho do endereço como nome de arquivo: sem caractere estranho e sem '..'."""
    u = urlsplit(url)
    bruto = (u.netloc if com_dominio else "") + unquote(u.path) + ("?" + u.query if u.query else "")
    partes = []
    for p in bruto.split("/"):
        p = re.sub(r"[^\w.\- ]", "_", p)
        if len(p) > 200:  # nome de arquivo tem limite de 255 bytes
            p = p[:200] + "_" + hashlib.md5(p.encode()).hexdigest()[:8]
        if p not in ("", ".", ".."):
            partes.append(p)
    return "/".join(partes) or "index"


def nome_do_link(url):
    """Nome de pasta para o endereço: https://t.co/abc123 → t.co_abc123."""
    u = urlsplit(url)
    nome = re.sub(r"[^\w.-]+", "_", u.netloc + u.path + ("?" + u.query if u.query else ""))
    return nome.strip("_.")[:120] or "link"


def main():
    p = argparse.ArgumentParser(description="Salvar o código-fonte de um site")
    p.add_argument("url", help="endereço do site")
    p.add_argument("-o", "--output", help="pasta de destino (padrão: ./<domínio>)")
    p.add_argument("--limite", type=int, help="no máximo tantas páginas (padrão: sem limite)")
    p.add_argument("--respeitar-robots", action="store_true", help="não baixa o que o robots.txt proíbe")
    p.add_argument("--profunda", action="store_true",
                   help="investiga o endereço e escreve relatórios em <destino>/<link>/")
    p.add_argument("--llm", default="gemma4:12b",
                   help="modelo do Ollama (local): decide, com --explorar, qual controle clicar quando as regras "
                        "ficam em dúvida, e escreve o relatório final da busca profunda")
    p.add_argument("--tor", action="store_true", help="os pedidos ao site passam pela rede Tor (o site não vê seu IP)")
    p.add_argument("--explorar", action="store_true",
                   help="em cada página, rola até parar de trazer conteúdo e clica em \"próxima\" e \"carregar mais\" "
                        "sem endereço próprio (liga o Chromium, como o --navegador)")
    p.add_argument("--navegador", action="store_true",
                   help="abre cada página num Chromium de verdade (Scrapling): roda o JavaScript e passa pelo "
                        "Cloudflare; o Chromium baixa uns 700 MB na primeira vez")
    args = p.parse_args()
    global SEMPRE_CHROMIUM, TOR, IA
    SEMPRE_CHROMIUM = args.navegador or args.explorar
    if args.explorar:
        IA = explorar.IA(args.llm)  # o Ollama local; a chamada vai direto, nunca pelo Tor (exceção do CLAUDE.md)
    try:
        if not args.tor:
            return executar(args)
        try:
            with rede_tor() as proxy:  # "socks5://127.0.0.1:PORTA"; mostra a rota de cada circuito
                TOR = ("127.0.0.1", int(proxy.rsplit(":", 1)[1]))
                executar(args)
        except RuntimeError as e:  # o tor não subiu
            sys.exit(f"Tor: {e}")
    finally:
        if IA:  # fim normal, erro ou Ctrl+C: o modelo sai da memória da GPU (se não estava lá antes)
            IA.descarregar()


def liberar_digitado(inicio):
    """Endereço digitado que já é local (cópia de um site que roda nesta máquina): esse host e essa porta são
    aceitos, com aviso. Qualquer outro endereço local, de página ou de redirecionamento, segue recusado."""
    global LIBERADO
    try:
        checar_endereco(quote(inicio, safe=SEGURO))  # como o baixar() o pede
    except Local as e:
        u = urlsplit(inicio)
        LIBERADO = (u.hostname, u.port or PORTA_PADRAO[u.scheme])
        print(f"Aviso: {LIBERADO[0]}:{LIBERADO[1]} é um endereço local ({e}). Só ele é aceito como local; "
              f"pedidos a outro endereço local (de páginas ou de redirecionamentos) são recusados."
              + (" Com --tor, o Tor não alcança endereço local: os pedidos falham." if TOR else ""),
              file=sys.stderr, flush=True)
    except OSError:  # outra recusa, ou o nome não resolve: o pedido de verdade mostra o erro
        pass


def executar(args):
    inicio = next(absolutas(args.url if "://" in args.url else f"https://{args.url}", [""]), None)
    if not inicio:
        sys.exit(f"Endereço inválido: {args.url}")
    liberar_digitado(inicio)

    try:
        final = resolver(inicio)
        if final != inicio:
            print(f"{inicio} leva a {final}", file=sys.stderr)
    except ERROS as e:
        final = None
        print(f"Não abriu {inicio}: {e}", file=sys.stderr)
        if not args.profunda:
            sys.exit(1)
    cadeia = list(TRAFEGO)  # do endereço digitado até a página final

    robots = urllib.robotparser.RobotFileParser()
    robots_txt = ""
    if final:
        try:
            robots_txt = baixar(urljoin(final, "/robots.txt"))[0].decode("utf-8", "replace")
        except ERROS:
            pass  # sem robots.txt, nada é proibido
    robots.parse(robots_txt.splitlines())

    busca = None
    if args.profunda:
        pasta_link = Path(args.output or ".") / nome_do_link(inicio)
        busca = busca_profunda.Busca(pasta_link, inicio, TRAFEGO, CERTIFICADOS, INVALIDOS, TOR)
        # o que só depende do endereço. Vem depois do robots.txt: com --navegador, o pedido comum
        # dele é o que traz o certificado do site
        busca.antes(cadeia)
        pasta = pasta_link / "site"
        if not final:
            busca.depois({"pasta": pasta, "erro": f"{inicio} não abriu"}, args.llm)
            return
    else:
        pasta = Path(args.output or urlsplit(final).netloc)
    site = dominio(final)

    indice, falhas = [], 0

    def pegar(url, pagina=False, estados=None):
        """Baixa o endereço; devolve None se o robots.txt proíbe ou se o pedido falha."""
        nonlocal falhas
        if args.respeitar_robots and dominio(url) == site and not robots.can_fetch("*", url):
            print(f"  pulado (robots.txt): {url}", file=sys.stderr)
            return None
        try:
            return baixar(url, pagina, estados)
        except Recusado:  # conferir() já anotou na tela e no tráfego
            falhas += 1
            return None
        except ERROS as e:
            falhas += 1
            print(f"  falhou: {url} ({e})", file=sys.stderr)
            return None
        except Exception as e:  # erro que ninguém previu: perde este endereço, não o download inteiro
            falhas += 1
            print(f"  falhou: {url} ({type(e).__name__}: {e})", file=sys.stderr)
            return None

    def guardar(caminho, url, corpo):
        nonlocal falhas
        try:
            destino = pasta / caminho
            destino.parent.mkdir(parents=True, exist_ok=True)
            destino.write_bytes(corpo)
        except OSError as e:
            falhas += 1
            print(f"  não gravou: {caminho} ({e})", file=sys.stderr)
            return
        indice.append(f"{caminho}\t{url}")
        print(f"  {caminho}", file=sys.stderr)

    paginas, mapas = [final], {}
    fila = list(robots.site_maps() or [urljoin(final, "/sitemap.xml")])
    for mapa in fila:  # a fila cresce: um índice de sitemaps aponta para outros sitemaps
        if args.limite and len(paginas) > args.limite:
            break  # já tem página de sobra para o limite
        try:
            xml = baixar(mapa)[0].decode("utf-8", "replace")
        except ERROS:
            continue  # site sem sitemap: ficam só os links
        achadas = list(absolutas(mapa, map(html.unescape, re.findall(r"<loc>\s*([^<\s]+)", xml))))
        mapas[mapa] = len(achadas)
        if "<sitemapindex" in xml:
            fila += [a for a in achadas if a not in fila]
            print(f"  sitemap {mapa}: índice com {len(achadas)} sitemaps", file=sys.stderr, flush=True)
        else:
            paginas += achadas
            print(f"  sitemap {mapa}: {len(achadas)} páginas", file=sys.stderr, flush=True)
    na_fila = len({p for p in paginas if dominio(p) == site})
    print(f"{na_fila} páginas na fila, mais as que os links trouxerem"
          + (f"; baixa {args.limite}" if args.limite else "; sem limite, vai até o fim")
          + ("; no Chromium leva uns segundos por página" if SEMPRE_CHROMIUM else ""), file=sys.stderr, flush=True)

    vistos, arquivos, interrompido = set(), [], False
    try:
        for url in paginas:  # a lista cresce enquanto é percorrida
            if url in vistos or dominio(url) != site:
                continue
            if args.limite and len(vistos) >= args.limite:
                print(f"  limite de {args.limite} páginas", file=sys.stderr)
                break
            vistos.add(url)
            estados = explorar.Estados() if args.explorar else None
            if estados is not None:
                print(f"explorando {url}", file=sys.stderr, flush=True)
            r = pegar(url, pagina=True, estados=estados)
            if not r:
                continue
            corpo, final_url, cabecalhos = r
            if cabecalhos.get_content_type() not in ("text/html", "application/xhtml+xml"):
                guardar(f"arquivos/{caminho_local(url, True)}", url, corpo)  # link para PDF, imagem etc.
                continue
            nome = caminho_local(url, False)
            if not nome.endswith((".html", ".htm")):
                nome += ".html"
            guardar(f"paginas/{nome}", url, corpo)
            charset = codificacao(cabecalhos)
            textos = [corpo.decode(charset, "replace")]
            # um clique trocou o conteúdo: cada estado vira um arquivo
            for n, estado in enumerate(estados.partes if estados else [], 1):
                guardar(f"paginas/{nome.removesuffix('.html').removesuffix('.htm')}__parte-{n}.html", url,
                        estado.encode(charset, "replace"))
                textos.append(estado)
            for texto in textos:
                coletor = Coletor()
                coletor.feed(texto)
                paginas += absolutas(final_url, coletor.paginas)
                arquivos += absolutas(final_url, coletor.arquivos)
            if estados:  # para onde um clique navegou e o que a página mostrou e depois tirou: entram na fila
                paginas += absolutas(final_url, estados.enderecos + estados.links)
                arquivos += absolutas(final_url, estados.imagens)

        for url in arquivos:
            if url in vistos:
                continue
            vistos.add(url)
            r = pegar(url)
            if r:
                guardar(f"arquivos/{caminho_local(url, True)}", url, r[0])
    except KeyboardInterrupt:
        interrompido = True
        print("\nInterrompido: segue com o que já foi baixado.", file=sys.stderr)

    if indice:
        (pasta / "indice.tsv").write_text("\n".join(indice) + "\n", encoding="utf-8")
        n_paginas = sum(1 for linha in indice if linha.startswith("paginas/"))
        print(f"{n_paginas} páginas e {len(indice) - n_paginas} arquivos salvos em {pasta}/ ({falhas} falhas).",
              file=sys.stderr)
    if busca:
        busca.depois({"pasta": pasta, "indice": indice, "falhas": falhas, "robots": robots_txt,
                      "sitemaps": mapas, "limite": args.limite, "interrompido": interrompido,
                      "respeitou_robots": args.respeitar_robots}, args.llm)
    elif not indice:
        sys.exit(f"Nada foi salvo de {final}.")


if __name__ == "__main__":
    main()
