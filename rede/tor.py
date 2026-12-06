"""Tor das ferramentas: sobe (ou reaproveita) o Tor, mostra a rota de cada circuito e abre por ele as
conexões, os pedidos HTTP e as consultas DNS.

Toda ferramenta com opção de Tor usa este arquivo e garante (regra do CLAUDE.md do projeto):
1. Tudo o que ela pede para fora (sites, bases, APIs, WHOIS, DNS) sai pelo Tor: quem recebe vê o IP de saída.
2. O nome é resolvido na saída do Tor (SOCKS5 com o nome, socks5h://, DNS sobre HTTPS pelo Tor): nem a
   consulta DNS sai desta máquina.
3. Usa o Tor do sistema na 9050 (com a porta de controle 9051) ou sobe um próprio, que fecha no fim e no
   cancelamento; a rota de cada circuito aparece na tela.
4. Nada sai por fora do Tor: o abridor só fala HTTP e HTTPS (um redirecionamento para ftp:// não sai
   direto) e programa que não usa o SOCKS (ffmpeg, rtmpdump) fica proibido.

Uso:
    with rede_tor() as proxy:                         # "socks5h://127.0.0.1:PORTA"
        tor = ("127.0.0.1", int(proxy.rsplit(":", 1)[1]))
        abrir = abridor(tor).open                     # como urllib.request.urlopen
        s = via_tor(tor, "whois.iana.org", 43)        # socket TCP
        print(dns(abrir, "example.com", "A"))         # como o dig +noall +answer

Só biblioteca padrão.
"""
import contextlib
import http.client
import json
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import urllib.request
from pathlib import Path
from urllib.parse import urlencode

TOR_SOCKS_PORT = 9050
TOR_CONTROL_PORT = 9051
ERROS_SOCKS = {1: "falha geral", 2: "proibido pela saída", 3: "rede inalcançável",
               4: "host inalcançável (o nome resolve?)", 5: "conexão recusada", 6: "tempo esgotado"}
# DNS sobre HTTPS: a consulta vai cifrada, pelo Tor, e a Cloudflare vê só a saída do Tor
DOH = "https://cloudflare-dns.com/dns-query"
TIPOS_DNS = {1: "A", 2: "NS", 5: "CNAME", 6: "SOA", 12: "PTR", 15: "MX", 16: "TXT", 28: "AAAA", 257: "CAA"}


def _porta_em_uso(porta):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", porta)) == 0


def _portas_livres(n):
    """n portas locais livres e diferentes (abertas juntas para o sistema não repetir)."""
    abertos = [socket.socket(socket.AF_INET, socket.SOCK_STREAM) for _ in range(n)]
    for s in abertos:
        s.bind(("127.0.0.1", 0))
    portas = [s.getsockname()[1] for s in abertos]
    for s in abertos:
        s.close()
    return portas


@contextlib.contextmanager
def rede_tor():
    """Usa um Tor já ativo na porta 9050 (ex.: serviço do sistema) ou sobe um processo
    próprio, espera o bootstrap e encerra ao sair. Entrega "socks5h://127.0.0.1:PORTA":
    o h faz o Tor resolver o nome na saída (com socks5://, o yt-dlp e o curl resolvem aqui)."""
    socks, controle = TOR_SOCKS_PORT, TOR_CONTROL_PORT
    if _porta_em_uso(TOR_SOCKS_PORT):
        if _porta_em_uso(TOR_CONTROL_PORT):
            print(f"Tor já ativo na porta {TOR_SOCKS_PORT}, reaproveitando.", file=sys.stderr)
            with mostrar_rotas(Path("/run/tor/control.authcookie"), TOR_CONTROL_PORT):
                yield f"socks5h://127.0.0.1:{TOR_SOCKS_PORT}"
            print("Conexão Tor (do sistema) mantida como estava.", file=sys.stderr)
            return
        # o Tor do sistema não abre a porta de controle: sem ela não dá para ver a rota.
        # Portas livres quaisquer: uma fixa (ex.: 9150) pode já estar com outro programa.
        socks, controle = _portas_livres(2)

    data_dir = tempfile.mkdtemp(prefix="tor_data_")
    proc = subprocess.Popen(
        ["tor", "--SocksPort", str(socks), "--DataDirectory", data_dir,
         "--ControlPort", str(controle), "--CookieAuthentication", "1",
         "--Log", "notice stdout"],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
    )
    try:
        print("Iniciando rede Tor...", file=sys.stderr)
        for linha in proc.stdout:
            if "Bootstrapped 100%" in linha:
                print("Tor conectado.", file=sys.stderr)
                break
            if proc.poll() is not None:
                raise RuntimeError("tor encerrou antes de conectar")
        else:
            raise RuntimeError("tor encerrou antes de conectar")
        with mostrar_rotas(Path(data_dir) / "control_auth_cookie", controle):
            yield f"socks5h://127.0.0.1:{socks}"
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
        shutil.rmtree(data_dir, ignore_errors=True)
        print("Conexão Tor encerrada.", file=sys.stderr)


class Controle:
    """Conversa mínima com a porta de controle do Tor (texto, linha a linha)."""

    def __init__(self, cookie, porta):
        self.s = socket.create_connection(("127.0.0.1", porta), timeout=5)
        self.f = self.s.makefile("r", encoding="utf-8", newline="\r\n")
        if not self.pedir(f"AUTHENTICATE {cookie.read_bytes().hex()}")[0].startswith("250"):
            raise OSError("autenticação recusada")

    def pedir(self, comando):
        self.s.sendall((comando + "\r\n").encode())
        linhas = []
        while True:
            linha = self.f.readline().rstrip("\r\n")
            if not linha:
                raise OSError("porta de controle fechou")
            linhas.append(linha)
            if linha[3:4] == " ":
                return linhas

    def info(self, chave):
        """GETINFO: devolve as linhas do valor, sem o cabeçalho do protocolo."""
        linhas = self.pedir(f"GETINFO {chave}")
        if not linhas[-1].startswith("250"):
            return []
        valor = [l for l in linhas[:-1] if not l.startswith("250")]
        primeira = linhas[0][4:].split("=", 1)[1] if "=" in linhas[0] else ""
        return ([primeira] if primeira else []) + [l for l in valor if l != "."]

    def ponto(self, fp):
        """Apelido, IP e país de um relay pelo fingerprint."""
        apelido, ip = fp[:8], "?"
        for l in self.info(f"ns/id/{fp}"):
            if l.startswith("r "):
                partes = l.split()
                apelido, ip = partes[1], partes[6]
        pais = (self.info(f"ip-to-country/{ip}") or ["??"])[0].upper() if ip != "?" else "??"
        return apelido, ip, pais


@contextlib.contextmanager
def mostrar_rotas(cookie, porta):
    """Enquanto o trabalho roda, imprime cada circuito Tor usado, salto a salto."""
    try:
        ctl = Controle(cookie, porta)
    except OSError as e:
        print(f"Rota do Tor indisponível (porta de controle {porta}: {e}).", file=sys.stderr)
        yield
        return
    parar, vistos = threading.Event(), set()
    papeis = ["entrada", "meio", "saída"]

    def vigiar():
        while not parar.is_set():
            try:
                circuitos = {l.split()[0]: l.split()[2] for l in ctl.info("circuit-status")
                             if len(l.split()) > 2 and l.split()[1] == "BUILT"}
                for l in ctl.info("stream-status"):
                    partes = l.split()
                    if len(partes) < 4 or partes[2] in vistos or partes[2] not in circuitos:
                        continue
                    vistos.add(partes[2])
                    saltos = [s.split("~")[0].lstrip("$") for s in circuitos[partes[2]].split(",")]
                    rota = [f"Rota Tor (circuito {partes[2]}, destino {partes[3]}):",
                            "  1  você (127.0.0.1)"]
                    for i, fp in enumerate(saltos, 2):
                        apelido, ip, pais = ctl.ponto(fp)
                        papel = "saída" if i - 1 == len(saltos) else papeis[min(i - 2, 1)]
                        rota.append(f"  {i}  {apelido:<20} {ip:<16} {pais}  ({papel})")
                    rota.append(f"  {len(saltos) + 2}  {partes[3].rsplit(':', 1)[0]}")
                    print("\n".join(rota), file=sys.stderr, flush=True)
            except OSError:
                return
            parar.wait(1)

    t = threading.Thread(target=vigiar, daemon=True)
    t.start()
    try:
        yield
    finally:
        parar.set()
        t.join(timeout=15)  # deixa terminar de imprimir uma rota pela metade
        ctl.s.close()


def receber(s, n):
    dados = b""
    while len(dados) < n:
        bloco = s.recv(n - len(dados))
        if not bloco:
            raise OSError("o Tor fechou a conexão")
        dados += bloco
    return dados


def via_tor(tor, host, porta, timeout=60):
    """Socket ligado a host:porta pelo SOCKS5 do Tor (tor = (host, porta) do SOCKS). O nome vai para o
    Tor resolver na saída: nem o DNS desse pedido sai desta máquina."""
    s = socket.create_connection(tor, timeout=timeout)
    try:
        s.sendall(b"\x05\x01\x00")  # SOCKS5, sem autenticação
        if receber(s, 2) != b"\x05\x00":
            raise OSError("o Tor recusou o SOCKS")
        nome = host.encode("idna")
        s.sendall(b"\x05\x01\x00\x03" + bytes([len(nome)]) + nome + porta.to_bytes(2, "big"))
        resposta = receber(s, 4)
        if resposta[1]:
            raise OSError(f"pelo Tor, {host}:{porta}: {ERROS_SOCKS.get(resposta[1], resposta[1])}")
        receber(s, ({1: 4, 4: 16}.get(resposta[3]) or receber(s, 1)[0]) + 2)  # endereço e porta: o Tor manda zeros
        return s
    except BaseException:
        s.close()
        raise


def abridor(tor):
    """Um urllib (redirecionamentos, erros HTTP, SSLKEYLOGFILE) com cada conexão aberta pelo Tor. Só HTTP e
    HTTPS, e sem o proxy do ambiente: um redirecionamento para ftp:// sairia direto, sem o Tor."""

    class Conexao(http.client.HTTPConnection):
        def connect(self):
            self.sock = via_tor(tor, self.host, self.port, self.timeout)

    class ConexaoTLS(http.client.HTTPSConnection):
        def connect(self):
            self.sock = self._context.wrap_socket(via_tor(tor, self.host, self.port, self.timeout),
                                                  server_hostname=self.host)

    class PeloTor(urllib.request.HTTPHandler, urllib.request.HTTPSHandler):
        def http_open(self, req):
            return self.do_open(Conexao, req)

        def https_open(self, req):
            return self.do_open(ConexaoTLS, req, context=self._context)

    abridor = urllib.request.OpenerDirector()
    for manipulador in (PeloTor(), urllib.request.UnknownHandler(), urllib.request.HTTPDefaultErrorHandler(),
                        urllib.request.HTTPRedirectHandler(), urllib.request.HTTPErrorProcessor()):
        abridor.add_handler(manipulador)
    return abridor


def dns(abrir, nome, tipo):
    """Registros DNS de nome, no formato do `dig +noall +answer` (nome, TTL, IN, tipo, dado), por DNS sobre
    HTTPS. Com abrir = abridor(tor).open, a consulta vai pelo Tor: o seu resolvedor não fica sabendo."""
    req = urllib.request.Request(f"{DOH}?{urlencode({'name': nome, 'type': tipo})}",
                                 headers={"Accept": "application/dns-json"})
    with abrir(req, timeout=60) as r:
        resposta = json.loads(r.read())
    return "\n".join(f"{a['name']}\t{a['TTL']}\tIN\t{TIPOS_DNS.get(a['type'], a['type'])}\t{a['data']}"
                     for a in resposta.get("Answer", []))
