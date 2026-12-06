"""Testes do utilitarios/espaco.py. Rodar: python3 -m unittest discover -s utilitarios/testes

Usam o `tree` de verdade numa pasta temporária. O Ollama é um servidor falso em 127.0.0.1: nenhuma GPU.
"""
import contextlib
import io
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import unittest.mock
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

AQUI = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(os.path.dirname(AQUI), "espaco.py")
sys.path.insert(0, os.path.dirname(AQUI))
import espaco  # noqa: E402

NOME_ESTRANHO = 'com\ttab e "aspas"\ne quebra'
FUTURO = 2_000_000_000


def escrever(caminho, texto):
    os.makedirs(os.path.dirname(caminho), exist_ok=True)
    with open(caminho, "w") as f:
        f.write(texto)


def total_do_tree(pasta):
    saida = subprocess.run(["tree", "--du", "-J", "-a", "--noreport", pasta],
                           capture_output=True, text=True).stdout
    return json.loads(saida)[0]["size"]


def rodar(*args, **kw):
    return subprocess.run([sys.executable, SCRIPT, *args], capture_output=True, text=True, **kw)


class ComPasta(unittest.TestCase):
    """raiz/ com: a.txt (4), arquivo de nome estranho (1), sub/b.bin (8), sub/fundo/c (1), .oculta/h (1),
    uma pasta de nome estranho com d (2), vazia/ e trancada/ (sem permissão)."""

    def setUp(self):
        self.raiz = os.path.join(tempfile.mkdtemp(prefix="espaco_teste_"), "raiz")
        escrever(os.path.join(self.raiz, "a.txt"), "aaaa")
        escrever(os.path.join(self.raiz, NOME_ESTRANHO), "x")
        escrever(os.path.join(self.raiz, "sub", "b.bin"), "bbbbbbbb")
        escrever(os.path.join(self.raiz, "sub", "fundo", "c"), "c")
        escrever(os.path.join(self.raiz, ".oculta", "h"), "h")
        escrever(os.path.join(self.raiz, "pasta " + NOME_ESTRANHO, "d"), "dd")
        os.mkdir(os.path.join(self.raiz, "vazia"))
        escrever(os.path.join(self.raiz, "trancada", "z"), "z")
        os.chmod(os.path.join(self.raiz, "trancada"), 0)

    def tearDown(self):
        os.chmod(os.path.join(self.raiz, "trancada"), 0o700)
        shutil.rmtree(os.path.dirname(self.raiz))

    def arvore(self):
        return espaco.montar(espaco.varrer(self.raiz))

    def filho(self, no, nome):
        return next(f for f in no.filhos if f.nome == nome)


class Eventos(unittest.TestCase):
    LINHAS = [
        '[',
        '    {"type":"directory","name":"/x/raiz","size":524,"time":"170","contents":[',
        '        {"type":"file","name":"a.txt","size":4,"time":"150"},',
        '        {"type":"link","name":"elo","target":"a.txt","size":5,"time":"160"},',
        '        {"type":"directory","name":"trancada","size":60,"time":"140","contents":[{"error": "error opening dir"}    ]},',
        '        {"type":"directory","name":"vazia","size":40,"time":"130"}',
        '    ]}',
        '',
        ']',
    ]

    def test_le_pasta_arquivo_e_fecho(self):
        self.assertEqual(list(espaco.eventos(self.LINHAS)), [
            ("abre", "/x/raiz", 524, 170, False),
            ("arquivo", 4, 150),
            ("arquivo", 5, 160),
            ("abre", "trancada", 60, 140, True),
            ("fecha",),
            ("abre", "vazia", 40, 130, False),
            ("fecha",),
            ("fecha",),
        ])

    def test_erro_na_raiz_fecha_na_linha_seguinte(self):
        linhas = ['[', '    {"type":"directory","name":"/x","size":60,"contents":[{"error": "error opening dir"}',
                  '    ]}', ']']
        self.assertEqual(list(espaco.eventos(linhas)), [("abre", "/x", 60, 0, True), ("fecha",)])

    def test_linha_estranha_da_erro_claro(self):
        with self.assertRaisesRegex(ValueError, "tree"):
            list(espaco.eventos(['[', '    {"type":"directory" lixo']))


class Varredura(ComPasta):
    def test_total_igual_ao_do_tree(self):
        self.assertEqual(self.arvore().tamanho, total_do_tree(self.raiz))

    def test_arquivos_soltos_viram_uma_soma(self):
        raiz = self.arvore()
        self.assertEqual((raiz.arquivos, raiz.bytes_arquivos), (2, 5))
        sub = self.filho(raiz, "sub")
        self.assertEqual((sub.arquivos, sub.bytes_arquivos), (1, 8))
        self.assertEqual([f.nome for f in sub.filhos], ["fundo"])

    def test_pasta_oculta_entra(self):
        self.assertEqual(self.filho(self.arvore(), ".oculta").arquivos, 1)

    def test_pasta_vazia_entra_sem_arquivos(self):
        vazia = self.filho(self.arvore(), "vazia")
        self.assertEqual((vazia.arquivos, vazia.filhos), (0, []))

    @unittest.skipIf(os.geteuid() == 0, "root lê qualquer pasta")
    def test_pasta_sem_permissao_fica_marcada(self):
        raiz = self.arvore()
        self.assertEqual(self.filho(raiz, "trancada").motivo, "sem permissão")
        self.assertEqual(self.filho(raiz, "sub").motivo, "")

    def test_nome_com_tab_e_quebra_volta_inteiro(self):
        self.assertEqual(self.filho(self.arvore(), "pasta " + NOME_ESTRANHO).bytes_arquivos, 2)

    def test_mudanca_mais_recente_sobe_ate_a_raiz(self):
        os.utime(os.path.join(self.raiz, "sub", "fundo", "c"), (FUTURO, FUTURO))
        raiz = self.arvore()
        self.assertEqual(raiz.mtime, FUTURO)
        self.assertEqual(self.filho(raiz, "sub").mtime, FUTURO)
        self.assertLess(self.filho(raiz, ".oculta").mtime, FUTURO)

    def test_raiz_que_nao_e_pasta_sai_com_erro(self):
        r = rodar(os.path.join(self.raiz, "a.txt"))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("não é uma pasta", r.stderr)


class Janela(ComPasta):
    def linhas(self):
        r = rodar("escanear", "--janela", self.raiz)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout.split("\n")[:-1]

    def test_cada_linha_e_um_comando_inteiro(self):
        for linha in self.linhas():
            self.assertRegex(linha, r"^@(abre|fecha|progresso|fim)\t")

    def test_abre_e_fecha_casam_e_a_raiz_vem_com_o_caminho(self):
        linhas = self.linhas()
        abre = [l for l in linhas if l.startswith("@abre\t")]
        fecha = [l for l in linhas if l.startswith("@fecha\t")]
        self.assertEqual(len(abre), len(fecha))
        self.assertEqual(abre[0], "@abre\t\t" + self.raiz)
        self.assertEqual(int(fecha[-1].split("\t")[1]), total_do_tree(self.raiz))

    def test_nome_estranho_vai_escapado(self):
        self.assertIn('@abre\t\tpasta com\\ttab e "aspas"\\ne quebra', self.linhas())

    @unittest.skipIf(os.geteuid() == 0, "root lê qualquer pasta")
    def test_motivo_da_pasta_trancada_vai_no_abre(self):
        self.assertIn("@abre\tsem permissão\ttrancada", self.linhas())

    def test_progresso_conta_as_subpastas_da_raiz(self):
        progresso = [l.split("\t")[1:3] for l in self.linhas() if l.startswith("@progresso\t")]
        self.assertEqual(progresso, [[str(k), "5"] for k in range(1, 6)])

    def test_termina_com_fim(self):
        self.assertRegex(self.linhas()[-1], r"^@fim\t\d")


class Desenho(ComPasta):
    def test_tamanho_formatado(self):
        self.assertEqual(espaco.tamanho(0), "0 B")
        self.assertEqual(espaco.tamanho(1023), "1023 B")
        self.assertEqual(espaco.tamanho(1536), "1,5 KB")
        self.assertEqual(espaco.tamanho(int(96.1 * 2**30)), "96,1 GB")

    def test_raiz_e_100_por_cento_e_os_filhos_vem_do_maior_para_o_menor(self):
        linhas = espaco.desenhar(self.arvore(), nivel=1)
        self.assertIn("100,0 %", linhas[0])
        nomes = [l for l in linhas[1:] if "sub" in l or ".oculta" in l or "vazia" in l]
        self.assertEqual([n.split()[1] for n in nomes], ["sub", ".oculta", "vazia"])

    def test_arquivos_soltos_aparecem_numa_linha_so(self):
        linhas = espaco.desenhar(self.arvore(), nivel=1)
        self.assertEqual(len([l for l in linhas if "[2 arquivos]" in l]), 1)

    def test_nivel_limita_a_profundidade(self):
        self.assertFalse([l for l in espaco.desenhar(self.arvore(), nivel=1) if "fundo" in l])
        self.assertTrue([l for l in espaco.desenhar(self.arvore(), nivel=2) if "fundo" in l])

    def test_cada_linha_tem_barra_e_cabe_numa_linha(self):
        for linha in espaco.desenhar(self.arvore(), nivel=2):
            self.assertNotIn("\n", linha)
            self.assertRegex(linha, r"[█░]{20}\s+\d+,\d %$")

    @unittest.skipIf(os.geteuid() == 0, "root lê qualquer pasta")
    def test_pasta_trancada_mostra_o_motivo(self):
        self.assertTrue([l for l in espaco.desenhar(self.arvore(), nivel=1) if "trancada [sem permissão]" in l])

    def test_terminal_mostra_o_total(self):
        r = rodar(self.raiz)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(espaco.tamanho(total_do_tree(self.raiz)), r.stdout.splitlines()[0])


class OllamaFalso:
    """Fala o /api/generate em 127.0.0.1 e guarda os pedidos. `resposta`: dict (vai como JSON) ou texto."""

    def __init__(self, resposta):
        self.pedidos = []
        falso = self

        class Pedido(BaseHTTPRequestHandler):
            def do_POST(self):
                falso.pedidos.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
                texto = json.dumps(resposta) if isinstance(resposta, dict) else resposta
                dados = json.dumps({"response": texto}).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(dados)))
                self.end_headers()
                self.wfile.write(dados)

            def log_message(self, *_):
                pass

        self.servidor = ThreadingHTTPServer(("127.0.0.1", 0), Pedido)
        self.url = f"http://127.0.0.1:{self.servidor.server_port}/api/generate"
        threading.Thread(target=self.servidor.serve_forever, daemon=True).start()

    def fechar(self):
        self.servidor.shutdown()
        self.servidor.server_close()


class Avaliar(ComPasta):
    RESPOSTA = {"o_que_e": "pasta de teste", "estado": "SEM USO APARENTE", "motivo": "ninguém abriu"}

    def ollama(self, resposta=RESPOSTA):
        falso = OllamaFalso(resposta)
        self.addCleanup(falso.fechar)
        self.addCleanup(setattr, espaco, "OLLAMA", espaco.OLLAMA)
        espaco.OLLAMA = falso.url
        return falso

    def avaliar(self, *args):
        saida = io.StringIO()
        with contextlib.redirect_stdout(saida):
            espaco.main(["avaliar", self.raiz, *args])
        return saida.getvalue()

    def segurar(self, arquivo):
        """Um processo com o arquivo aberto."""
        p = subprocess.Popen([sys.executable, "-c",
                              "import sys, time; f = open(sys.argv[1]); print('ok', flush=True); time.sleep(60)",
                              arquivo], stdout=subprocess.PIPE, text=True)
        self.addCleanup(p.wait)
        self.addCleanup(p.kill)
        self.addCleanup(p.stdout.close)
        p.stdout.readline()
        return p.pid

    def test_sem_modelo_mostra_so_os_fatos(self):
        falso = self.ollama()
        saida = self.avaliar()
        self.assertIn("Processos com arquivo aberto: nenhum visível", saida)
        self.assertIn("Pacote dono:", saida)
        self.assertIn("Última mudança:", saida)
        self.assertNotIn("Veredito", saida)
        self.assertEqual(falso.pedidos, [])

    def test_processo_com_arquivo_aberto_aparece_nos_fatos(self):
        pid = self.segurar(os.path.join(self.raiz, "sub", "b.bin"))
        self.assertIn(f"pid {pid}, 1 arquivo)", self.avaliar())

    def test_veredito_vem_da_ia(self):
        self.ollama()
        self.assertIn("Veredito: pasta de teste — SEM USO APARENTE: ninguém abriu",
                      self.avaliar("--llm", "modelo-de-teste"))

    def test_fato_vence_a_ia(self):
        falso = self.ollama()
        self.segurar(os.path.join(self.raiz, "sub", "b.bin"))
        saida = self.avaliar("--llm", "modelo-de-teste")
        self.assertIn("Veredito: pasta de teste — EM USO: ninguém abriu", saida)
        self.assertEqual(falso.pedidos[0]["format"]["properties"]["estado"]["enum"], ["EM USO"])

    def test_sem_fatos_a_ia_escolhe_entre_sem_uso_e_desconhecido(self):
        falso = self.ollama()
        self.avaliar("--llm", "modelo-de-teste")
        self.assertEqual(falso.pedidos[0]["format"]["properties"]["estado"]["enum"],
                         ["SEM USO APARENTE", "DESCONHECIDO"])

    def test_estado_fora_da_lista_vira_desconhecido(self):
        self.ollama({**self.RESPOSTA, "estado": "PODE APAGAR"})
        self.assertIn("— DESCONHECIDO: ninguém abriu", self.avaliar("--llm", "modelo-de-teste"))

    def test_resposta_fora_do_formato_nao_vira_veredito_inventado(self):
        self.ollama("blá blá")
        self.assertIn("Veredito: DESCONHECIDO: a IA não respondeu no formato pedido.",
                      self.avaliar("--llm", "modelo-de-teste"))

    def test_pedido_leva_fatos_e_arvore_sem_pensar(self):
        falso = self.ollama()
        self.avaliar("--llm", "modelo-de-teste")
        pedido = falso.pedidos[0]
        self.assertEqual((pedido["model"], pedido["stream"], pedido["think"]), ("modelo-de-teste", False, False))
        self.assertIn("Processos com arquivo aberto:", pedido["prompt"])
        self.assertIn("├─ sub", pedido["prompt"])

    def test_no_terminal_o_modelo_e_descarregado_no_fim(self):
        falso = self.ollama()
        self.avaliar("--llm", "modelo-de-teste")
        self.assertEqual(falso.pedidos[0]["keep_alive"], 0)

    def test_na_janela_o_modelo_fica_carregado(self):
        falso = self.ollama()
        self.avaliar("--llm", "modelo-de-teste", "--janela")
        self.assertNotIn("keep_alive", falso.pedidos[0])

    def test_descarregar_tira_o_modelo_da_memoria(self):
        falso = self.ollama()
        espaco.main(["descarregar", "--llm", "modelo-de-teste"])
        self.assertEqual(falso.pedidos, [{"model": "modelo-de-teste", "keep_alive": 0}])

    def test_modelo_de_nuvem_e_recusado_antes_de_qualquer_pedido(self):
        falso = self.ollama()
        with self.assertRaisesRegex(SystemExit, "nuvem"):
            self.avaliar("--llm", "gpt-oss:120b-cloud")
        self.assertEqual(falso.pedidos, [])

    def test_pedido_nao_passa_por_proxy_do_ambiente(self):
        """A lista de arquivos vai direto ao Ollama desta máquina, mesmo com http_proxy definido."""
        falso = self.ollama()
        proxy = OllamaFalso(self.RESPOSTA)
        self.addCleanup(proxy.fechar)
        self.addCleanup(urllib.request.install_opener, None)
        urllib.request.install_opener(None)  # o urllib guarda os proxies da primeira chamada
        ambiente = {"http_proxy": proxy.url.rsplit("/api", 1)[0], "no_proxy": "", "NO_PROXY": ""}
        with unittest.mock.patch.dict(os.environ, ambiente):
            self.avaliar("--llm", "modelo-de-teste")
        self.assertEqual((len(falso.pedidos), proxy.pedidos), (1, []))

    def test_ollama_parado_avisa_depois_dos_fatos(self):
        self.ollama()
        espaco.OLLAMA = "http://127.0.0.1:1/api/generate"
        saida = io.StringIO()
        with contextlib.redirect_stdout(saida), self.assertRaisesRegex(SystemExit, "Ollama falhou"):
            espaco.main(["avaliar", self.raiz, "--llm", "modelo-de-teste"])
        self.assertIn("Pacote dono:", saida.getvalue())


class Fatos(ComPasta):
    def test_pasta_sem_processo(self):
        self.assertEqual(espaco.processos(os.path.join(self.raiz, "vazia"))[0], [])

    def test_lsof_conta_arquivos_por_processo_e_ignora_pasta_vizinha(self):
        texto = "p123\ncnode\nn/x/raiz/sub/a\nn/x/raiz/sub/b\nn/outro\np456\ncbash\nn/x/raizes/z\n"
        self.assertEqual(espaco.ler_lsof(texto, "/x/raiz"), [(123, "node", 2)])

    def test_dpkg_devolve_os_pacotes(self):
        self.assertEqual(espaco.ler_dpkg("coreutils, bash: /usr/bin\n"), "coreutils, bash")

    def test_dpkg_com_muitos_pacotes_e_resumido(self):
        self.assertEqual(espaco.ler_dpkg("a, b, c, d, e, f, g: /usr/share\n"), "a, b, c, d, e e mais 2")

    def test_trecho_para_a_ia_cabe_em_6000_caracteres_em_linhas_inteiras(self):
        raiz = espaco.Pasta("raiz", "")
        raiz.tamanho = 10_000
        for i in range(10):
            filho = espaco.Pasta(f"filho-{i}", "")
            filho.tamanho = 1000 - i
            for j in range(10):
                neto = espaco.Pasta(f"neto-{i}-{j}", "")
                neto.tamanho = 100 - j
                filho.filhos.append(neto)
            raiz.filhos.append(filho)
        trecho = espaco.trecho(raiz)
        self.assertGreater(len("\n".join(espaco.desenhar(raiz, 2))), 6000)
        self.assertLessEqual(len(trecho), 6000)
        self.assertIn("filho-0", trecho)
        self.assertRegex(trecho.splitlines()[-1], r"[█░]{20}\s+\d+,\d %$")


class Instalar(ComPasta):
    def caminho_sem_tree(self, *programas):
        """Um PATH só com programas falsos: cada um grava os argumentos que recebeu no arquivo $MARCA."""
        pasta = os.path.dirname(self.raiz)
        for nome in programas:
            escrever(os.path.join(pasta, "bin", nome), '#!/bin/sh\necho "$@" > "$MARCA"\n')
            os.chmod(os.path.join(pasta, "bin", nome), 0o755)
        os.makedirs(os.path.join(pasta, "bin"), exist_ok=True)
        return {"PATH": os.path.join(pasta, "bin"), "MARCA": os.path.join(pasta, "marca")}

    def test_linux_no_terminal_usa_sudo_e_o_gerenciador_que_existir(self):
        self.assertEqual(espaco.comando_instalar(True, "linux", {"dnf": "/usr/bin/dnf"}.get),
                         ["sudo", "dnf", "install", "-y", "tree"])

    def test_linux_na_janela_usa_pkexec(self):
        self.assertEqual(espaco.comando_instalar(False, "linux", {"apt-get": "/usr/bin/apt-get"}.get),
                         ["pkexec", "apt-get", "install", "-y", "tree"])

    def test_macos_usa_brew_sem_senha(self):
        self.assertEqual(espaco.comando_instalar(True, "darwin", {"brew": "/opt/homebrew/bin/brew"}.get),
                         ["brew", "install", "tree"])

    def test_sem_gerenciador_conhecido_nao_inventa_comando(self):
        self.assertIsNone(espaco.comando_instalar(True, "linux", {}.get))

    def test_sem_tree_a_janela_recebe_falta_com_o_comando(self):
        r = rodar("escanear", "--janela", self.raiz, env=self.caminho_sem_tree("apt-get", "pkexec"),
                  stdin=subprocess.DEVNULL)
        self.assertEqual((r.returncode, r.stdout), (3, "@falta\ttree\tpkexec apt-get install -y tree\n"))

    def test_sem_tree_fora_do_terminal_diz_como_instalar(self):
        r = rodar(self.raiz, env=self.caminho_sem_tree("apt-get"), stdin=subprocess.DEVNULL)
        self.assertEqual(r.returncode, 3)
        self.assertIn("tree não encontrado", r.stderr)
        self.assertIn("apt-get install -y tree", r.stderr)

    def test_instalar_chama_o_gerenciador(self):
        ambiente = self.caminho_sem_tree("apt-get", "pkexec")
        rodar("instalar", env=ambiente, stdin=subprocess.DEVNULL)
        with open(ambiente["MARCA"]) as f:
            self.assertEqual(f.read(), "apt-get install -y tree\n")

    def test_instalar_sem_pkexec_manda_para_o_terminal(self):
        r = rodar("instalar", env=self.caminho_sem_tree("apt-get"), stdin=subprocess.DEVNULL)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("sudo apt-get install -y tree", r.stderr)


class PerguntaAntesDeInstalar(unittest.TestCase):
    COMANDO = ["sudo", "apt-get", "install", "-y", "tree"]

    def exigir(self, resposta):
        """No terminal, sem tree, com a resposta dada à pergunta: (instalações pedidas, código de saída)."""
        pedidas = []
        mock = unittest.mock
        with mock.patch.object(espaco.shutil, "which", return_value=None), \
                mock.patch.object(espaco, "comando_instalar", return_value=self.COMANDO), \
                mock.patch.object(espaco, "instalar", pedidas.append), \
                mock.patch.object(espaco.sys, "stdin", mock.Mock(isatty=lambda: True)), \
                mock.patch("builtins.input", return_value=resposta), \
                contextlib.redirect_stderr(io.StringIO()):
            try:
                espaco.exigir_tree(janela=False)
            except SystemExit as e:
                return pedidas, e.code
        return pedidas, 0

    def test_enter_sozinho_nao_instala(self):
        self.assertEqual(self.exigir(""), ([], 3))

    def test_n_nao_instala(self):
        self.assertEqual(self.exigir("n"), ([], 3))

    def test_s_instala(self):
        self.assertEqual(self.exigir("s"), ([self.COMANDO], 0))


class ErroLimpo(ComPasta):
    def test_saida_estranha_do_tree_encerra_sem_tamanho_errado(self):
        pasta = os.path.dirname(self.raiz)
        escrever(os.path.join(pasta, "bin", "tree"), "#!/bin/sh\necho '['\necho '    {\"type\":\"directory\" lixo'\n")
        os.chmod(os.path.join(pasta, "bin", "tree"), 0o755)
        r = rodar("escanear", "--janela", self.raiz, env={"PATH": os.path.join(pasta, "bin")})
        self.assertEqual(r.returncode, 1)
        self.assertIn("linha do tree que não entendi", r.stderr)
        self.assertNotIn("Traceback", r.stderr)
        self.assertNotIn("@fim", r.stdout)

    @unittest.skipIf(os.geteuid() == 0, "root lê qualquer pasta")
    def test_pasta_pedida_sem_permissao_diz_o_motivo(self):
        r = rodar("avaliar", os.path.join(self.raiz, "trancada"))
        self.assertEqual(r.returncode, 1)
        self.assertIn("Sem permissão para ler", r.stderr)
        self.assertNotIn("Traceback", r.stderr)


class Cancelar(ComPasta):
    def test_sigterm_encerra_o_script_e_o_tree(self):
        pasta = os.path.dirname(self.raiz)
        marca = os.path.join(pasta, "pid")
        escrever(os.path.join(pasta, "bin", "tree"), '#!/bin/sh\necho $$ > "$MARCA"\nexec /bin/sleep 60\n')
        os.chmod(os.path.join(pasta, "bin", "tree"), 0o755)
        p = subprocess.Popen([sys.executable, SCRIPT, "escanear", "--janela", self.raiz],
                             env={"PATH": os.path.join(pasta, "bin"), "MARCA": marca},
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(p.kill)
        limite = time.monotonic() + 10
        while not (os.path.exists(marca) and os.path.getsize(marca)) and time.monotonic() < limite:
            time.sleep(0.05)
        with open(marca) as f:
            pid_do_tree = int(f.read())
        p.send_signal(signal.SIGTERM)
        self.assertEqual(p.wait(timeout=10), 130)
        with self.assertRaises(ProcessLookupError):
            os.kill(pid_do_tree, 0)


if __name__ == "__main__":
    unittest.main()
