"""Testes da F3 (privacidade) do baixar_site.py: o que a ferramenta recusa e a trava de DNS do Chromium com --tor.

    python3 -m unittest discover -s download/testes
    python3 -m unittest discover -s download/testes -k Privacidade   # só esta parte

Prova de que o teste enxerga: "alvo proibido" é um segundo servidor local (`site_prova.Contador`) que conta os
pedidos e as conexões que recebe. O endereço digitado é 127.0.0.1:PORTA (o site de prova); o alvo é outro host
local, 127.0.0.2:OUTRA_PORTA, ou 127.0.0.1:OUTRA_PORTA escrito de formas tortas. Tudo é local, e para a ferramenta o
alvo está na mesma situação de um serviço da rede interna citado por uma página pública: é um endereço local que não
é o digitado. Cada recusa vem junto de um controle: o baixar_site.py de antes da F3 (`download/.trabalho/antes-F3/`)
no mesmo cenário faz o alvo receber pedidos, e o endereço digitado como local continua baixando.

O teste `TorDeVerdade` usa a rede Tor de verdade (rede_tor(): o Tor do sistema ou um próprio) e é pulado, com a
mensagem do erro, se o Tor não subir. Nenhum site real é contatado: a página é entregue pelo próprio Chromium e os
nomes de fora são `.invalid`. O próprio Chromium faz, ao subir, quatro pedidos ao Google (hora, contas, atualização
de componentes e pesquisa) que vão pelo Tor: ver a seção 5.3 do PLANO.md.
"""
import contextlib
import io
import json
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import medir_tor
import site_prova
import test_explorar as te

DOWNLOAD = Path(__file__).resolve().parent.parent
ANTES = DOWNLOAD / ".trabalho" / "antes-F3"  # o baixar_site.py de antes da F3 (com os módulos ao lado)
sys.path.insert(0, str(DOWNLOAD))
import baixar_site as bs  # noqa: E402


def setUpModule():
    te.setUpModule()  # Ollama falso e Scrapling para os processos filhos


class Estado(unittest.TestCase):
    """As variáveis globais do baixar_site (usado dentro deste processo) voltam a ser o que eram."""

    def setUp(self):
        guardado = (bs.TOR, bs.LIBERADO, list(bs.TRAFEGO), set(bs.BARRADOS), dict(bs.RESOLVIDOS))
        bs.TOR = bs.LIBERADO = None
        bs.TRAFEGO.clear()
        bs.BARRADOS.clear()
        bs.RESOLVIDOS.clear()
        self.addCleanup(self.restaurar, guardado)

    @staticmethod
    def restaurar(guardado):
        bs.TOR, bs.LIBERADO = guardado[:2]
        bs.TRAFEGO[:] = guardado[2]
        bs.BARRADOS.clear(), bs.BARRADOS.update(guardado[3])
        bs.RESOLVIDOS.clear(), bs.RESOLVIDOS.update(guardado[4])


def sem_dns(host):
    raise AssertionError(f"o nome {host} foi resolvido aqui")


class EnderecoPublico(Estado):
    """checar_endereco(): a função que decide, com a resolução de nome trocável por uma falsa."""

    def recusa(self, url, resolve=sem_dns):
        try:
            bs.checar_endereco(url, resolve)
        except bs.Recusado as e:
            return str(e)

    def test_formas_tortas_de_escrever_ip_local_ou_interno_sao_recusadas(self):
        for url in ("http://127.0.0.1/", "http://127.1/", "http://127.0.1/", "http://0x7f.0.0.1/", "http://0x7f000001/",
                    "http://0177.0.0.1/", "http://2130706433/", "http://[::1]/", "http://[::ffff:127.0.0.1]/",
                    "http://[::ffff:7f00:1]/", "http://[::7f00:1]/", "http://[64:ff9b::7f00:1]/",
                    "http://[2002:7f00:1::]/", "http://127.0.0.1./", "http://127.255.255.254/", "http://0.0.0.0/",
                    "http://0/", "http://169.254.169.254/", "http://[fe80::1]/", "http://10.0.0.1/",
                    "http://172.16.5.5/", "http://172.31.255.255/", "http://192.168.1.1/", "http://100.64.0.1/",
                    "http://224.0.0.1/", "http://[fc00::1]/", "http://127.0.0.1:8080/", "https://[::1]:8443/x",
                    "http://usuario:senha@127.0.0.1/"):
            with self.subTest(url=url):
                self.assertIsNotNone(self.recusa(url), f"{url} passou")

    def test_nome_local_ou_de_rede_interna_e_recusado_sem_perguntar_ao_dns(self):
        for url in ("http://localhost/", "http://localhost:8000/", "http://localhost./", "http://LOCALHOST/",
                    "http://app.localhost/", "http://intranet/", "http://roteador/", "http://impressora.lan/",
                    "http://nas.local/", "http://x.internal/", "http://x.home.arpa/", "http://x.corp/"):
            with self.subTest(url=url):
                self.assertIsNotNone(self.recusa(url), f"{url} passou")

    def test_numero_que_nao_fecha_um_ip_e_recusado(self):
        for url in ("http://1.2.3.4.5/", "http://256.1.1.1/", "http://08.0.0.1/", "http://0x/", "http://4294967296/"):
            with self.subTest(url=url):
                self.assertIn("não é um IP", self.recusa(url) or "passou")

    def test_so_http_e_https(self):
        for url in ("ftp://example.com/", "file:///etc/passwd", "gopher://example.com/", "javascript:alert(1)",
                    "//example.com/", "example.com", "ws://example.com/"):
            with self.subTest(url=url):
                self.assertIn("só http e https", self.recusa(url) or "passou")

    def test_barra_invertida_espaco_e_controle_sao_recusados(self):
        for url in ("http://127.0.0.1\\@exemplo.com/", "http://exemplo.com\\@127.0.0.1/", "http://exemplo.com/a b",
                    "http://exemplo.com/\n", "http://exemplo.com/\t", "http://exemplo.com/\x00", "http://exemplo.com/\x7f",
                    "http://exemplo.com/\u00a0", "http://exemplo.com/\u3000"):
            with self.subTest(url=url):
                self.assertIn("barra invertida", self.recusa(url, resolve=lambda host: ["93.184.216.34"]) or "passou")
        self.assertIsNone(self.recusa("http://exemplo.com/a%20b%5C?x=%0A", resolve=lambda host: ["93.184.216.34"]))

    def test_host_com_porcentagem_e_recusado(self):
        """O curl e o Chromium decodificam o %XX do host (127.0.0.%31 vira 127.0.0.1); o Python, não."""
        for url in ("http://127.0.0.%31/", "http://%31%32%37.0.0.1/", "http://%6c%6f%63%61%6c%68%6f%73%74/",
                    "http://exemplo%2ecom/", "http://[fe80::1%25eth0]/"):
            for tor in (None, ("127.0.0.1", 9050)):
                with self.subTest(url=url, tor=tor):
                    bs.TOR = tor
                    self.assertIsNotNone(self.recusa(url, resolve=lambda host: ["93.184.216.34"]), f"{url} passou")
        bs.TOR = None
        self.assertIsNone(self.recusa("http://exemplo.com/a%2eb?c=%31", resolve=lambda host: ["93.184.216.34"]))

    def test_host_ou_endereco_malformado_e_recusado(self):
        """O que o sistema e o Tor nem tentam resolver, com um erro que não é OSError (o download inteiro caía)."""
        for url in ("http://a..b/x.png", "http://.exemplo.com/", f"http://{'x' * 64}.com/", "http://[", "http://[::1/"):
            for tor in (None, ("127.0.0.1", 9050)):
                with self.subTest(url=url, tor=tor):
                    bs.TOR = tor
                    self.assertIn("malformado", self.recusa(url, resolve=lambda host: ["93.184.216.34"]) or "passou")
        bs.TOR = None

    def test_ip_publico_passa(self):
        for url in ("http://93.184.216.34/", "https://8.8.8.8:8443/x", "http://[2606:4700:4700::1111]/",
                    "http://[::ffff:8.8.8.8]/", "http://example.com/", "http://sub.exemplo.com.br/a?b=1"):
            with self.subTest(url=url):
                self.assertIsNone(self.recusa(url, resolve=lambda host: ["93.184.216.34"]), url)

    def test_nome_de_fora_que_resolve_para_ip_local_e_recusado(self):
        respostas = {"vilao.exemplo": ["127.0.0.1"], "vilao6.exemplo": ["::1"], "misto.exemplo": ["93.184.216.34", "10.0.0.5"],
                     "mapeado.exemplo": ["::ffff:127.0.0.1"], "metadados.exemplo": ["169.254.169.254"],
                     "bom.exemplo": ["93.184.216.34", "2606:2800:220:1:248:1893:25c8:1946"]}
        pedidos = []

        def resolve(host):
            pedidos.append(host)
            return respostas[host]

        for host in respostas:
            with self.subTest(host=host):
                motivo = self.recusa(f"http://{host}/", resolve)
                self.assertEqual(motivo is None, host == "bom.exemplo", motivo)
                if motivo:
                    self.assertIn("resolve para", motivo)
        self.assertEqual(pedidos, list(respostas))

    def test_com_tor_o_nome_nao_e_resolvido_aqui(self):
        bs.TOR = ("127.0.0.1", 9050)
        self.assertIsNone(self.recusa("http://vilao.exemplo/"))  # o Tor resolve na saída (e recusa o que for privado)
        for url in ("http://127.1/", "http://[::1]/", "http://localhost/", "http://10.0.0.1/", "ftp://example.com/"):
            with self.subTest(url=url):
                self.assertIsNotNone(self.recusa(url), f"{url} passou")

    def test_so_o_host_e_a_porta_digitados_sao_aceitos_como_locais(self):
        bs.LIBERADO = ("127.0.0.1", 8000)
        self.assertIsNone(self.recusa("http://127.0.0.1:8000/x?y=1"))
        self.assertIsNone(self.recusa("https://127.0.0.1:8000/"))  # o esquema não conta: é o mesmo serviço
        for url in ("http://127.0.0.1:8001/", "http://127.0.0.1/", "http://127.0.0.2:8000/",
                    "http://localhost:8000/", "http://127.1:8000/", "http://[::1]:8000/"):
            with self.subTest(url=url):
                self.assertIsNotNone(self.recusa(url), f"{url} passou")
        bs.LIBERADO = ("127.0.0.1", 80)  # a porta padrão vale quando o endereço não a escreve
        self.assertIsNone(self.recusa("http://127.0.0.1/"))
        self.assertIsNone(self.recusa("http://127.0.0.1:80/"))

    def test_liberar_digitado_so_vale_para_endereco_local(self):
        for digitado, liberado in (("http://127.0.0.1:9000/", ("127.0.0.1", 9000)), ("http://localhost/", ("localhost", 80)),
                                   ("https://192.168.0.5/", ("192.168.0.5", 443)), ("http://93.184.216.34/", None),
                                   # endereço local com espaço: vale como o baixar() o pede (%20)
                                   ("http://127.0.0.1:9000/minha pagina", ("127.0.0.1", 9000)),
                                   # recusa que não é por ser local não dá a exceção (nem erro de porta)
                                   ("http://93.184.216.34/minha pagina", None), ("http://93.184.216.34:99999/", None),
                                   ("http://127.0.0.%31:8000/", None), ("ftp://127.0.0.1/", None)):
            with self.subTest(digitado=digitado), contextlib.redirect_stderr(io.StringIO()) as tela:
                bs.LIBERADO = None
                bs.liberar_digitado(digitado)
                self.assertEqual(bs.LIBERADO, liberado)
                self.assertEqual("Aviso" in tela.getvalue(), liberado is not None, tela.getvalue())

    def test_recusa_aparece_na_tela_e_no_registro_de_trafego(self):
        with contextlib.redirect_stderr(io.StringIO()) as tela:
            with self.assertRaises(bs.Recusado):
                bs.conferir("http://127.0.0.2:9/x")
            with self.assertRaises(bs.Recusado):
                bs.conferir("http://127.0.0.2:9/y", "http://pagina.exemplo/")
        self.assertEqual(tela.getvalue().count("recusado: http://127.0.0.2:9/"), 2)
        sem_pagina, do_chromium = bs.TRAFEGO
        self.assertTrue(sem_pagina["recusado"] and sem_pagina["erro"].startswith("recusado:"), sem_pagina)
        self.assertNotIn("chromium", sem_pagina)
        self.assertEqual((do_chromium["chromium"], do_chromium["pagina"]), (True, "http://pagina.exemplo/"))


class RecusaNoPedidoComum(Estado):
    """pedir() e baixar() dentro deste processo, contra o site de prova (digitado) e o alvo proibido."""

    def test_pagina_do_site_digitado_nao_alcanca_outro_servidor_local(self):
        with site_prova.SiteProva() as site, site_prova.Contador(host="127.0.0.1") as alvo, \
                contextlib.redirect_stderr(io.StringIO()) as tela:
            bs.LIBERADO = (site.host, site.server_address[1])
            porta = alvo.server_address[1]
            for url in (f"http://127.0.0.1:{porta}/", f"http://127.1:{porta}/", f"http://0x7f.0.0.1:{porta}/",
                        f"http://2130706433:{porta}/", f"http://[::ffff:127.0.0.1]:{porta}/",
                        f"http://localhost:{porta}/", f"http://localhost.:{porta}/"):
                with self.subTest(url=url), self.assertRaises(bs.Recusado):
                    bs.pedir(url)
            self.assertEqual((alvo.pedidos, alvo.conexoes), ([], 0))
            self.assertIn("recusado: http://127.1:", tela.getvalue())
            # controle: o mesmo alvo, agora digitado, é baixado (o contador enxerga o pedido)
            bs.LIBERADO = ("127.0.0.1", porta)
            self.assertEqual(bs.pedir(f"http://127.0.0.1:{porta}/x")[0], 200)
            self.assertEqual(alvo.pedidos, ["/x"])

    def test_redirecionamento_para_outro_servidor_local_e_recusado(self):
        with site_prova.SiteProva() as site, site_prova.Contador() as alvo, contextlib.redirect_stderr(io.StringIO()):
            site.alvo = alvo.url
            bs.LIBERADO = (site.host, site.server_address[1])
            with self.assertRaises(bs.Recusado):
                bs.baixar(site.url + "/redir-proibido")
            self.assertEqual((alvo.pedidos, alvo.conexoes), ([], 0))
            primeiro, recusa = bs.TRAFEGO  # o 302 do site digitado e a recusa do endereço para onde ele mandava
            self.assertEqual(primeiro["status"], 302)
            self.assertTrue(recusa["recusado"] and recusa["url"] == alvo.url + "/redirecionado", recusa)

    def test_nome_que_resolve_para_ip_local_e_recusado_sem_conexao(self):
        with site_prova.Contador() as alvo, contextlib.redirect_stderr(io.StringIO()):
            bs.RESOLVIDOS["vilao.exemplo"] = [alvo.host]  # o que o DNS devolveria; o cache evita perguntar de verdade
            with self.assertRaises(bs.Recusado):
                bs.pedir(f"http://vilao.exemplo:{alvo.server_address[1]}/")
            self.assertEqual((alvo.pedidos, alvo.conexoes), ([], 0))

    def test_nome_que_muda_de_ip_depois_da_conferencia_conecta_no_ip_conferido(self):
        """DNS rebinding: a 1ª resposta é pública, a 2ª seria 127.0.0.1. A conexão usa a 1ª e o nome não é pedido de novo."""
        respostas, conexoes = [], []

        def getaddrinfo(host, porta, *a, **k):
            respostas.append(host)
            ip = "93.184.216.34" if len(respostas) == 1 else "127.0.0.1"
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, porta or 0))]

        def create_connection(endereco, *a, **k):
            conexoes.append(endereco)  # nada sai desta máquina: a conexão "falha" aqui
            raise OSError("sem rede no teste")

        with site_prova.Contador(host="127.0.0.1") as alvo, mock.patch.object(socket, "getaddrinfo", getaddrinfo), \
                mock.patch.object(socket, "create_connection", create_connection), contextlib.redirect_stderr(io.StringIO()):
            porta = alvo.server_address[1]
            with self.assertRaises(OSError) as e:
                bs.pedir(f"http://muda.exemplo.com:{porta}/rebind")
            self.assertNotIsInstance(e.exception, bs.Recusado)
            self.assertEqual(conexoes, [("93.184.216.34", porta)])
            self.assertEqual(respostas, ["muda.exemplo.com"])  # resolvido uma vez
            self.assertEqual((alvo.pedidos, alvo.conexoes), ([], 0))

    def test_modo_navegador_do_curl_cffi_recusa_antes_de_pedir(self):
        with site_prova.Contador() as alvo, contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(bs.Recusado):
                bs.pedir_como_navegador(alvo.url + "/x")  # sem carregar o curl_cffi: a conferência vem antes
            self.assertEqual((alvo.pedidos, alvo.conexoes), ([], 0))
            self.assertIsNone(bs.NAVEGADOR)


class Cenario(unittest.TestCase):
    """Uma execução do baixar_site.py contra o site de prova (digitado) com o alvo proibido ao lado."""

    script = DOWNLOAD / "baixar_site.py"
    barra_firefox = False
    opcoes = ()
    caminho = "/proibidos"

    @classmethod
    def setUpClass(cls):
        with site_prova.SiteProva() as site, site_prova.Contador() as alvo:
            site.alvo, site.barra_firefox = alvo.url, cls.barra_firefox
            cls.alvo_url = alvo.url
            cls.pasta = Path(tempfile.mkdtemp(prefix="teste_privacidade_"))
            cls.addClassCleanup(shutil.rmtree, cls.pasta, True)
            cls.processo = te.baixar_site(cls.script, *cls.opcoes, "-o", str(cls.pasta / "saida"), site.url + cls.caminho)
            cls.pedidos, cls.conexoes = list(alvo.pedidos), alvo.conexoes
        cls.saida = cls.pasta / "saida"

    def tela(self):
        return self.processo.stderr[-4000:]


class PedidoComum(Cenario):
    def test_o_alvo_nao_recebe_nada_e_a_tela_mostra_cada_recusa(self):
        self.assertEqual((self.pedidos, self.conexoes), ([], 0), self.tela())
        for recusado in ("/x.css", "/img.png", "/x.js", "/redirecionado"):
            self.assertIn(f"recusado: {self.alvo_url}{recusado}", self.processo.stderr)
        self.assertEqual(self.processo.returncode, 0, self.tela())
        self.assertIn("4 falhas", self.processo.stderr)

    def test_o_site_digitado_como_local_continua_baixando_com_aviso(self):
        self.assertIn("Aviso: 127.0.0.1:", self.processo.stderr)
        texto = (self.saida / "paginas" / "proibidos.html").read_text(encoding="utf-8")
        self.assertTrue(all(i in texto for i in site_prova.itens("ok", 3)))
        indice = (self.saida / "indice.tsv").read_text(encoding="utf-8")
        self.assertIn("estilo.css", indice)
        self.assertNotIn("127.0.0.2", indice)


@unittest.skipUnless((ANTES / "baixar_site.py").exists(), "falta download/.trabalho/antes-F3/")
class PedidoComumControle(Cenario):
    """O baixar_site.py de antes da F3 no mesmo cenário: o alvo recebe pedidos (o teste acima enxerga a diferença)."""
    script = ANTES / "baixar_site.py"

    def test_sem_a_conferencia_o_alvo_recebe_pedidos(self):
        self.assertTrue({"/x.css", "/img.png", "/x.js", "/redirecionado"} <= set(self.pedidos), self.pedidos)


class ModoNavegador(Cenario):
    """O host barra quem se diz Firefox (403): os pedidos passam ao curl_cffi, e a conferência continua valendo."""
    barra_firefox = True

    def test_o_curl_cffi_foi_usado_e_o_alvo_nao_recebe_nada(self):
        self.assertIn("barrou o pedido comum (HTTP 403): repetindo como navegador", self.processo.stderr, self.tela())
        self.assertEqual((self.pedidos, self.conexoes), ([], 0), self.tela())
        for recusado in ("/x.css", "/img.png", "/x.js", "/redirecionado"):  # o último: 302 depois do curl_cffi
            self.assertIn(f"recusado: {self.alvo_url}{recusado}", self.processo.stderr)

    def test_o_site_digitado_continua_baixando(self):
        texto = (self.saida / "paginas" / "proibidos.html").read_text(encoding="utf-8")
        self.assertTrue(all(i in texto for i in site_prova.itens("ok", 3)), self.tela())


TRAFEGO_DO_CHROMIUM = r"""
import json, sys
sys.path.insert(0, sys.argv[1])
import baixar_site as b
b.SEMPRE_CHROMIUM = True
u = b.urlsplit(sys.argv[2])
b.LIBERADO = (u.hostname, u.port)  # o endereço digitado, local
try:
    corpo = b.baixar(sys.argv[2], pagina=True)[0]
    print("HTML", "ok-003" in corpo.decode("utf-8", "replace"))
except OSError as e:
    print("ERRO", type(e).__name__, e)
if b.CHROMIUM:
    b.CHROMIUM.close()
print(json.dumps([t for t in b.TRAFEGO if t.get("recusado")]))
"""


class NoChromium(Cenario):
    """--navegador: toda página abre no Chromium. Pedido da página para outro endereço local é abortado."""
    opcoes = ("--navegador",)

    def test_o_alvo_nao_recebe_nada(self):  # imagem, CSS, script, fetch e o 302 da imagem
        self.assertEqual((self.pedidos, self.conexoes), ([], 0), self.tela())
        for recusado in ("/img.png", "/x.css", "/x.js", "/api", "/redirecionado"):
            self.assertIn(f"recusado: {self.alvo_url}{recusado}", self.processo.stderr)
        self.assertEqual(self.processo.returncode, 0, self.tela())

    def test_o_site_digitado_continua_baixando(self):
        texto = (self.saida / "paginas" / "proibidos.html").read_text(encoding="utf-8")
        self.assertTrue(all(i in texto for i in site_prova.itens("ok", 3)), self.tela())

    def test_pedidos_do_chromium_recusados_vao_para_o_registro_de_trafego(self):
        with site_prova.SiteProva() as site, site_prova.Contador() as alvo:
            site.alvo = alvo.url
            p = subprocess.run([sys.executable, "-c", TRAFEGO_DO_CHROMIUM, str(DOWNLOAD), site.url + "/proibidos"],
                               env=te.ENV, capture_output=True, text=True, timeout=300)
            self.assertEqual((alvo.pedidos, alvo.conexoes), ([], 0), p.stderr[-2000:])
        saida = p.stdout.splitlines()
        self.assertEqual(saida[0], "HTML True", p.stdout + p.stderr[-2000:])
        recusados = json.loads(saida[-1])
        urls = {t["url"] for t in recusados}
        for esperado in ("/img.png", "/x.css", "/x.js", "/redirecionado"):
            self.assertIn(alvo.url + esperado, urls)
        self.assertTrue(all(t["chromium"] and t["pagina"].endswith("/proibidos") and t["erro"].startswith("recusado:")
                            for t in recusados), recusados)
        self.assertIn("recusado: " + alvo.url + "/img.png", p.stderr)


class NoChromiumRedirecionamento(unittest.TestCase):
    def test_a_propria_pagina_que_redireciona_para_endereco_local_nao_abre(self):
        with site_prova.SiteProva() as site, site_prova.Contador() as alvo:
            site.alvo = alvo.url
            pasta = Path(tempfile.mkdtemp(prefix="teste_privacidade_"))
            self.addCleanup(shutil.rmtree, pasta, True)
            p = te.baixar_site(DOWNLOAD / "baixar_site.py", "--navegador", "-o", str(pasta / "saida"),
                               site.url + "/redir-proibido")
            self.assertEqual((alvo.pedidos, alvo.conexoes), ([], 0), p.stderr[-2000:])
        self.assertEqual(p.returncode, 1, p.stderr[-2000:])
        self.assertIn("recusado: " + alvo.url + "/redirecionado", p.stderr)
        self.assertIn("Não abriu", p.stderr)


@unittest.skipUnless((ANTES / "baixar_site.py").exists(), "falta download/.trabalho/antes-F3/")
class NoChromiumControle(Cenario):
    """O baixar_site.py de antes da F3, no Chromium, sem Tor: o alvo recebe pedidos (o teste acima enxerga)."""
    script = ANTES / "baixar_site.py"
    opcoes = ("--navegador",)

    def test_sem_a_guarda_o_alvo_recebe_pedidos_do_chromium(self):
        self.assertIn("/img.png", self.pedidos)


FLAGS = r"""
import json, sys
sys.path.insert(0, sys.argv[1])
import baixar_site as b
import scrapling.fetchers as f
capturado = {}
class Falsa:
    def __init__(self, **kw): capturado.update(kw)
    def start(self): pass
    def close(self): pass
f.StealthySession = Falsa
b.subprocess.run = lambda *a, **k: None  # o Chromium já está baixado; aqui só interessa como a sessão é criada
b.TOR = ("127.0.0.1", 9050) if sys.argv[2] == "tor" else None
b.chromium()
print(json.dumps(capturado))
"""


class TravaDeDns(unittest.TestCase):
    def sessao(self, modo):
        p = subprocess.run([sys.executable, "-c", FLAGS, str(DOWNLOAD), modo], env=te.ENV, capture_output=True,
                           text=True, timeout=120)
        self.assertEqual(p.returncode, 0, p.stderr[-2000:])
        return json.loads(p.stdout.splitlines()[-1])

    def test_com_tor_o_chromium_recebe_a_trava_e_o_proxy_do_tor(self):
        s = self.sessao("tor")
        self.assertEqual(s["extra_flags"], ["--proxy-bypass-list=<-loopback>",
                                            "--host-resolver-rules=MAP * ~NOTFOUND , EXCLUDE 127.0.0.1"])
        self.assertEqual(s["proxy"], "socks5://127.0.0.1:9050")
        self.assertTrue(s["block_webrtc"])

    def test_sem_tor_o_chromium_nao_recebe_a_trava_e_usa_o_guarda(self):
        s = self.sessao("direto")
        self.assertEqual(s["extra_flags"], ["--proxy-bypass-list=<-loopback>"])
        self.assertRegex(s["proxy"], r"^http://127\.0\.0\.1:\d+$")  # o guarda_do_chromium(), porta do sistema


def pedir_ao_guarda(proxy, requisicao):
    """Fala com o guarda como o Chromium falaria: devolve a primeira linha da resposta e o resto até fechar."""
    host, porta = proxy.removeprefix("http://").split(":")
    with socket.create_connection((host, int(porta)), timeout=10) as s:
        s.sendall(requisicao.encode())
        dados = b""
        while b"\r\n\r\n" not in dados or not dados.endswith(b"ok"):
            bloco = s.recv(4096)
            if not bloco:
                break
            dados += bloco
    return dados.decode("latin-1")


class GuardaDoChromium(Estado):
    """O proxy local por onde o Chromium pede tudo sem --tor: todo destino passa por conferir(), redirecionamento
    e preconnect incluídos (a rota do Playwright só vê o primeiro endereço)."""

    def test_destino_local_que_nao_foi_digitado_recebe_403_e_nada_conecta(self):
        proxy = bs.guarda_do_chromium()
        with site_prova.Contador() as alvo, contextlib.redirect_stderr(io.StringIO()) as tela:
            porta = alvo.server_address[1]
            bs.RESOLVIDOS["vilao.exemplo"] = [alvo.host]
            for requisicao in (f"CONNECT 127.0.0.2:{porta} HTTP/1.1\r\nHost: 127.0.0.2:{porta}\r\n\r\n",
                               f"CONNECT localhost:{porta} HTTP/1.1\r\n\r\n",
                               f"CONNECT [::1]:{porta} HTTP/1.1\r\n\r\n",
                               f"CONNECT vilao.exemplo:{porta} HTTP/1.1\r\n\r\n",
                               f"GET http://127.0.0.2:{porta}/x HTTP/1.1\r\nHost: 127.0.0.2:{porta}\r\n\r\n",
                               f"GET http://0x7f.0.0.2:{porta}/x HTTP/1.1\r\n\r\n",
                               f"GET http://vilao.exemplo:{porta}/x HTTP/1.1\r\n\r\n"):
                with self.subTest(requisicao=requisicao.split("\r\n")[0]):
                    self.assertTrue(pedir_ao_guarda(proxy, requisicao).startswith("HTTP/1.1 403"))
            self.assertEqual((alvo.pedidos, alvo.conexoes), ([], 0))
            self.assertEqual(tela.getvalue().count("recusado:"), 7)
            self.assertEqual(sum(1 for t in bs.TRAFEGO if t.get("recusado")), 7)

    def test_o_endereco_digitado_passa_pelo_guarda(self):
        proxy = bs.guarda_do_chromium()
        with site_prova.Contador(host="127.0.0.1") as alvo:
            porta = alvo.server_address[1]
            bs.LIBERADO = ("127.0.0.1", porta)
            resposta = pedir_ao_guarda(proxy, f"GET http://127.0.0.1:{porta}/x HTTP/1.1\r\nHost: 127.0.0.1:{porta}\r\n"
                                              "Proxy-Connection: keep-alive\r\n\r\n")
            self.assertTrue(resposta.startswith("HTTP/1.0 200") or resposta.startswith("HTTP/1.1 200"), resposta)
            self.assertTrue(resposta.endswith("ok"))
            self.assertEqual(alvo.pedidos, ["/x"])
            host, porta_guarda = proxy.removeprefix("http://").split(":")
            with socket.create_connection((host, int(porta_guarda)), timeout=10) as s:
                s.sendall(f"CONNECT 127.0.0.1:{porta} HTTP/1.1\r\n\r\n".encode())
                self.assertTrue(s.recv(100).startswith(b"HTTP/1.1 200"))  # o túnel (https, ws) abre
                s.sendall(b"GET /t HTTP/1.1\r\nHost: x\r\n\r\n")  # e leva bytes até o servidor
                resposta = b""
                while not resposta.endswith(b"ok"):
                    resposta += s.recv(4096)
            self.assertEqual(alvo.pedidos, ["/x", "/t"])


class ServidorCru:
    """Servidor que IGNORA o `Connection: close`: responde e deixa a conexão aberta, lendo o pedido seguinte."""

    def __init__(self):
        self.vistos = []
        self.s = socket.create_server(("127.0.0.1", 0))
        self.porta = self.s.getsockname()[1]
        threading.Thread(target=self.aceitar, daemon=True).start()

    def aceitar(self):
        while True:
            try:
                c = self.s.accept()[0]
            except OSError:
                return
            threading.Thread(target=self.atender, args=(c,), daemon=True).start()

    def atender(self, c):
        dados = b""
        try:
            while True:
                while b"\r\n\r\n" not in dados:
                    bloco = c.recv(65536)
                    if not bloco:
                        return
                    dados += bloco
                cabeca, _, dados = dados.partition(b"\r\n\r\n")
                self.vistos.append(cabeca.decode("latin-1"))
                corpo = f"viu {cabeca.decode('latin-1').splitlines()[0]}".encode()
                c.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n" % len(corpo) + corpo)
        except OSError:
            pass

    def fechar(self):
        self.s.close()


class GuardaConexaoReaproveitada(Estado):
    """Uma conexão com o guarda atende um pedido http só: o pedido seguinte, que pode ser de outro site, não vai ao
    destino do primeiro sem conferência (o Chromium o repete numa conexão nova)."""

    def test_o_segundo_pedido_da_conexao_nao_chega_ao_servidor_do_primeiro(self):
        a, b = ServidorCru(), ServidorCru()
        self.addCleanup(a.fechar), self.addCleanup(b.fechar)
        with mock.patch.object(bs, "checar_endereco", lambda url, resolve=None: None):  # o que se mede é o repasse
            host, porta = bs.guarda_do_chromium().removeprefix("http://").split(":")
            with socket.create_connection((host, int(porta)), 5) as c:
                c.settimeout(5)
                c.sendall(f"GET http://127.0.0.1:{a.porta}/um HTTP/1.1\r\nHost: 127.0.0.1:{a.porta}\r\n\r\n".encode())
                resposta = b""
                while not resposta.endswith(b"/um HTTP/1.1"):
                    resposta += c.recv(4096)
                with contextlib.suppress(OSError):  # o guarda pode já ter fechado
                    c.sendall(f"GET http://127.0.0.1:{b.porta}/segredo HTTP/1.1\r\nCookie: sessao=do-site-B\r\n\r\n".encode())
                try:
                    resto = c.recv(4096)
                except OSError:  # reset: também é a conexão fechada
                    resto = b""
                self.assertEqual(resto, b"")  # fechada, sem resposta do servidor A
            self.assertEqual([v.splitlines()[0] for v in a.vistos], [f"GET /um HTTP/1.1"])
            self.assertEqual(b.vistos, [])
            # o Chromium repete o pedido numa conexão nova, agora para o destino certo
            with socket.create_connection((host, int(porta)), 5) as c:
                c.sendall(f"GET http://127.0.0.1:{b.porta}/segredo HTTP/1.1\r\nCookie: sessao=do-site-B\r\n\r\n".encode())
                c.settimeout(5)
                self.assertIn(b"/segredo", c.recv(4096))
            self.assertEqual(len(b.vistos), 1)
            self.assertEqual(len(a.vistos), 1)


class ChromiumComConexaoAberta(unittest.TestCase):
    """O site digitado fala HTTP/1.1 e mantém a conexão aberta: os 12 arquivos da página chegam certos pelo guarda."""

    def test_todos_os_arquivos_da_pagina_chegam_certos(self):
        with site_prova.SiteProva(ignora_close=True) as site:
            pasta = Path(tempfile.mkdtemp(prefix="teste_privacidade_"))
            self.addCleanup(shutil.rmtree, pasta, True)
            p = te.baixar_site(DOWNLOAD / "baixar_site.py", "--navegador", "-o", str(pasta / "saida"), site.url + "/arquivos")
        texto = (pasta / "saida" / "paginas" / "arquivos.html").read_text(encoding="utf-8")
        self.assertEqual([f"conteudo-{n:02d}" for n in range(1, 13) if f"conteudo-{n:02d}" not in texto], [], p.stderr[-2000:])
        self.assertEqual(p.returncode, 0, p.stderr[-2000:])


PRENDER = r"""
import sys
sys.path.insert(0, sys.argv[1])
import baixar_site as b
b.checar_endereco = lambda url, resolve=None: None  # o que se mede é a conexão, não a conferência
b.RESOLVIDOS["pin.exemplo"] = ["127.0.0.1"]  # o IP que a conferência teria aprovado; o nome não existe no DNS
print(b.pedir_como_navegador(f"http://pin.exemplo:{sys.argv[2]}/x")[0])
"""


class CurlPrendeOIp(unittest.TestCase):
    def test_o_curl_cffi_conecta_no_ip_conferido_e_nao_resolve_o_nome(self):
        with site_prova.Contador(host="127.0.0.1") as alvo:
            p = subprocess.run([sys.executable, "-c", PRENDER, str(DOWNLOAD), str(alvo.server_address[1])],
                               env=te.ENV, capture_output=True, text=True, timeout=120)
            self.assertEqual(p.stdout.split()[-1:], ["200"], p.stderr[-2000:])
            self.assertEqual(alvo.pedidos, ["/x"])


SEM_NO_PROXY = r"""
import sys
sys.path.insert(0, sys.argv[1])
import baixar_site as b
b.TOR = ("127.0.0.1", int(sys.argv[2]))  # um "Tor" que só conta as conexões que recebe
b.LIBERADO = ("127.0.0.1", int(sys.argv[3]))  # o alvo é local: nada sai desta máquina
try:
    b.pedir_como_navegador(f"http://127.0.0.1:{sys.argv[3]}/x")
except OSError as e:
    print("falhou:", type(e).__name__)
"""


class CurlIgnoraNoProxy(unittest.TestCase):
    """(F5) O libcurl obedece o `no_proxy` do ambiente mesmo com o proxy posto pelo programa: com --tor, o host
    listado ali sairia direto. O pedido tem que ir ao proxy do Tor."""

    def test_com_tor_o_no_proxy_do_ambiente_nao_tira_o_host_do_tor(self):
        with site_prova.Contador(host="127.0.0.1") as tor, site_prova.Contador(host="127.0.0.1") as alvo:
            p = subprocess.run([sys.executable, "-c", SEM_NO_PROXY, str(DOWNLOAD), str(tor.server_address[1]),
                                str(alvo.server_address[1])], env={**te.ENV, "no_proxy": "127.0.0.1", "NO_PROXY": "127.0.0.1"},
                               capture_output=True, text=True, timeout=120)
            self.assertNotIn("Traceback", p.stderr, p.stderr[-2000:])
            self.assertEqual((alvo.pedidos, alvo.conexoes), ([], 0), p.stdout + p.stderr[-2000:])
            self.assertGreaterEqual(tor.conexoes, 1)


class CaminhoNovo(unittest.TestCase):
    """D2c: a rolagem e os cliques do --explorar acontecem na página do Chromium que já usa o proxy do Tor."""

    def test_explorar_nao_abre_outra_aba_nem_conexao_propria(self):
        codigo = (DOWNLOAD / "explorar.py").read_text(encoding="utf-8")
        for proibido in ("new_page", "new_context", "goto(", "import socket", "http.client", "requests", "urlopen("):
            self.assertNotIn(proibido, codigo, proibido)
        # a única rede é o Ollama local: um abridor sem proxy, só para localhost (explorar.IA, que a F2 já prova)
        self.assertEqual(codigo.count(".open("), 1)
        self.assertIn("_ABRIDOR.open(", codigo)

    def test_o_baixar_site_so_cria_uma_sessao_do_chromium(self):
        codigo = (DOWNLOAD / "baixar_site.py").read_text(encoding="utf-8")
        self.assertEqual(codigo.count("StealthySession("), 1)
        self.assertEqual(len(re.findall(r"\.fetch\(", codigo)), 1)  # abrir_no_chromium(): com ou sem page_action


class TorDeVerdade(unittest.TestCase):
    """Chromium com --tor, no registro de rede (--log-net-log) e no strace: precisa da rede Tor."""

    @classmethod
    def setUpClass(cls):
        try:
            # (F5) com `no_proxy=*` no ambiente: o Chromium não pode obedecê-lo e sair por fora do Tor
            cls.m = medir_tor.medir(python=sys.executable, env={**te.ENV, "no_proxy": "*", "NO_PROXY": "*"},
                                    strace=bool(shutil.which("strace")))
        except (RuntimeError, OSError, subprocess.SubprocessError) as e:
            raise unittest.SkipTest(f"o Tor não subiu ou o Chromium não rodou: {str(e)[-400:]}")

    def test_toda_conexao_vai_para_o_socks_do_tor(self):
        self.assertTrue(self.m["conexoes"], self.m["stderr"][-1500:])
        self.assertEqual(set(self.m["conexoes"]), {self.m["socks"]})

    def test_nenhum_nome_de_fora_e_resolvido_aqui(self):
        # os pedidos de resolução do Chromium são todos para "~notfound": a regra o trocou antes de resolver
        self.assertTrue(set(self.m["resolucoes"]) <= {"http://~notfound", "https://~notfound"}, self.m["resolucoes"])
        if self.m["strace_ips"] is not None:  # a conferência por fora do Chromium: nenhum processo falou com um DNS
            self.assertFalse([x for x in self.m["strace_ips"] if x.endswith(":53")], self.m["strace_ips"])
            self.assertFalse([x for x in self.m["strace_unix"] if "resolve" in x or "nscd" in x], self.m["strace_unix"])
            fora = set(self.m["strace_ips"]) - {self.m["socks"], "2001:4860:4860::8888:443"}  # a sonda UDP de IPv6 não envia nada
            self.assertEqual(fora, set())

    def test_rolagem_e_clique_do_explorar_foram_pelo_mesmo_proxy(self):
        pedidos = " ".join(self.m["urls"])
        self.assertIn("api.fetch-d.invalid", pedidos)  # o fetch da página
        self.assertIn("mais.clique-e.invalid", pedidos)  # o pedido que só o clique em "Carregar mais" dispara
        self.assertEqual(set(self.m["conexoes"]), {self.m["socks"]})

    def test_o_loopback_nao_sai_por_fora_do_tor(self):
        self.assertEqual((self.m["pedidos_alvo"], self.m["conexoes_alvo"]), ([], 0), self.m["stderr"][-1500:])
        self.assertIn(f"recusado: http://{self.m['alvo']}/loopback.png", self.m["stderr"])  # a rota o aborta
        # o que a rota não vê (preconnect, WebSocket) não abre conexão direta: o Playwright manda o loopback ao proxy
        self.assertNotIn(self.m["alvo"], " ".join(self.m["conexoes"]))


if __name__ == "__main__":
    unittest.main()
