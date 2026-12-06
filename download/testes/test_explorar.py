"""Testes do --explorar: roda o baixar_site.py de verdade contra o site_prova.py (127.0.0.1).

    python3 -m unittest discover -s download/testes

O Scrapling (e, na primeira vez, o Chromium) é instalado num ambiente temporário que o teste cria uma vez
e apaga no fim, como o próprio baixar_site.py faz. Nenhum pedido sai desta máquina, fora o pip.

A suíte nunca fala com o Ollama de verdade: todo processo que ela abre recebe, em EXPLORAR_OLLAMA_URL, o
endereço de um Ollama falso (ollama_falso.py, em 127.0.0.1), que não usa GPU.
"""
import atexit
import http.server
import json
import os
import queue
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import unittest.mock
import venv
from pathlib import Path

import ollama_falso
import site_prova

DOWNLOAD = Path(__file__).resolve().parent.parent
RAIZ = DOWNLOAD.parent
ANTES = DOWNLOAD / ".trabalho" / "antes-F1"  # o baixar_site.py de antes da F1, para comparar
ENV = dict(os.environ)  # vira o do ambiente com o Scrapling, se o python daqui não o tiver
OLLAMA = None  # o Ollama falso padrão, de todos os processos que a suíte abre
sys.path.insert(0, str(DOWNLOAD))  # para o teste da conferência do endereço do Ollama importar o explorar


def setUpModule():
    """Sobe o Ollama falso padrão e garante o Scrapling para os processos filhos."""
    global OLLAMA
    OLLAMA = ollama_falso.OllamaFalso().__enter__()
    unittest.addModuleCleanup(OLLAMA.__exit__)
    ENV["EXPLORAR_OLLAMA_URL"] = OLLAMA.url
    garantir_scrapling()


def garantir_scrapling():
    """Usa o Scrapling já instalado ou cria um ambiente (uma vez por execução, também para o test_privacidade.py;
    apagado quando o processo termina)."""
    if ENV.get("TESTE_SCRAPLING"):
        return
    ENV["TESTE_SCRAPLING"] = "1"
    try:
        import scrapling.fetchers  # noqa: F401
        return
    except ImportError:
        pass
    pasta = tempfile.mkdtemp(prefix="teste_explorar_env_")
    atexit.register(shutil.rmtree, pasta, True)
    venv.create(pasta, with_pip=True)
    python = str(Path(pasta) / "bin" / "python")
    subprocess.run([python, "-m", "pip", "install", "-q", "--disable-pip-version-check", "scrapling[fetchers]"],
                   check=True)
    purelib = subprocess.check_output([python, "-c", "import sysconfig; print(sysconfig.get_paths()['purelib'])"],
                                      text=True).strip()
    ENV["PYTHONPATH"] = purelib + os.pathsep + ENV.get("PYTHONPATH", "")


def baixar_site(script, *args, ollama=None, **kw):
    """Roda o baixar_site.py. `ollama`: endereço do Ollama deste processo (padrão: o falso do módulo)."""
    env = {**ENV, "EXPLORAR_OLLAMA_URL": ollama or ENV["EXPLORAR_OLLAMA_URL"]}
    return subprocess.run([sys.executable, str(script), *args], env=env, capture_output=True, text=True,
                          timeout=900, **kw)


def textos(pasta, nome):
    """O HTML de paginas/<nome>.html e de todas as paginas/<nome>__parte-N.html, juntos."""
    arquivos = [pasta / "paginas" / f"{nome}.html", *sorted((pasta / "paginas").glob(f"{nome}__parte-*.html"))]
    return "\n".join(a.read_text(encoding="utf-8") for a in arquivos)


class ComExplorar(unittest.TestCase):
    """Uma execução com --explorar no site de prova inteiro; cada teste confere uma parte do resultado."""

    @classmethod
    def setUpClass(cls):
        cls.pasta = Path(tempfile.mkdtemp(prefix="teste_explorar_"))
        cls.addClassCleanup(shutil.rmtree, cls.pasta, True)
        with site_prova.SiteProva() as site:
            cls.processo = baixar_site(DOWNLOAD / "baixar_site.py", "--explorar", "-o", str(cls.pasta / "saida"),
                                       site.url + "/")
            cls.cliques_armadilha = site.cliques_armadilha
        cls.saida = cls.pasta / "saida"

    def conferir(self, nome, prefixo, total):
        texto = textos(self.saida, nome)
        faltam = [i for i in site_prova.itens(prefixo, total) if i not in texto]
        self.assertEqual(faltam, [], f"itens que não chegaram aos arquivos salvos de {nome}\n"
                                     f"{self.processo.stderr[-3000:]}")

    def test_rolagem_infinita(self):
        self.conferir("infinito", "inf", site_prova.INFINITO)

    def test_carregar_mais(self):
        self.conferir("mais", "mais", site_prova.MAIS)

    def test_proxima_sem_endereco_troca_o_conteudo(self):
        self.conferir("proxima", "prox", site_prova.PROXIMA)
        partes = sorted((self.saida / "paginas").glob("proxima__parte-*.html"))
        # uma por página trocada antes da última: a última é o próprio proxima.html, sem cópia
        self.assertEqual(len(partes), site_prova.PROXIMA // site_prova.POR_PAGINA - 1)
        ultima = (self.saida / "paginas" / "proxima.html").read_text(encoding="utf-8")
        self.assertIn(site_prova.item("prox", site_prova.PROXIMA), ultima)
        for parte in partes:
            self.assertNotIn(site_prova.item("prox", site_prova.PROXIMA), parte.read_text(encoding="utf-8"))
        indice = (self.saida / "indice.tsv").read_text(encoding="utf-8")
        for parte in partes:
            self.assertIn(f"paginas/{parte.name}\t", indice)

    def test_pagina_que_so_soma_nao_gera_partes(self):
        self.assertEqual(list((self.saida / "paginas").glob("mais__parte-*")), [])
        self.assertEqual(list((self.saida / "paginas").glob("infinito__parte-*")), [])

    def test_botao_armadilha_recebe_zero_cliques(self):
        self.conferir("armadilha", "arm", 18)  # o "Carregar mais" de verdade foi clicado...
        self.assertEqual(self.cliques_armadilha, 0)  # ...e "Excluir tudo", "Apagar conta" e "Remover tudo", não

    def test_terminou_sem_falha(self):
        self.assertEqual(self.processo.returncode, 0, self.processo.stderr[-3000:])
        self.assertIn("0 falhas", self.processo.stderr)


class ApiLenta(unittest.TestCase):
    """A API leva 1,5 s por resposta (pelo Tor é assim): a exploração espera, e nenhum item se perde."""

    @classmethod
    def setUpClass(cls):
        cls.pasta = Path(tempfile.mkdtemp(prefix="teste_lenta_"))
        cls.addClassCleanup(shutil.rmtree, cls.pasta, True)
        with site_prova.SiteProva(atraso=1.5) as site:
            cls.processo = baixar_site(DOWNLOAD / "baixar_site.py", "--explorar", "-o", str(cls.pasta / "saida"),
                                       site.url + "/")
        cls.saida = cls.pasta / "saida"

    def conferir(self, nome, prefixo, total):
        texto = textos(self.saida, nome)
        faltam = [i for i in site_prova.itens(prefixo, total) if i not in texto]
        self.assertEqual(faltam, [], f"itens que não chegaram aos arquivos de {nome}\n{self.processo.stderr[-3000:]}")

    def test_rolagem_infinita(self):
        self.conferir("infinito", "inf", site_prova.INFINITO)

    def test_carregar_mais(self):
        self.conferir("mais", "mais", site_prova.MAIS)

    def test_proxima(self):
        self.conferir("proxima", "prox", site_prova.PROXIMA)


class Navegacao(unittest.TestCase):
    """Clique que muda o endereço: pushState é clique normal; navegação de verdade vira página da fila."""

    @classmethod
    def setUpClass(cls):
        cls.pasta = Path(tempfile.mkdtemp(prefix="teste_nav_"))
        cls.addClassCleanup(shutil.rmtree, cls.pasta, True)
        with site_prova.SiteProva() as site:
            cls.processo = baixar_site(DOWNLOAD / "baixar_site.py", "--explorar", "-o", str(cls.pasta / "saida"),
                                       site.url + "/inicio-nav")
        cls.saida = cls.pasta / "saida"
        cls.indice = (cls.saida / "indice.tsv").read_text(encoding="utf-8")

    def test_push_state_traz_as_quatro_paginas(self):
        texto = textos(self.saida, "push")
        faltam = [i for i in site_prova.itens("push", 20) if i not in texto]
        self.assertEqual(faltam, [], self.processo.stderr[-3000:])

    def test_navegacao_vira_pagina_da_fila(self):
        paginas = self.saida / "paginas"
        for nome, de, ate in (("nav", 1, 5), ("nav2", 6, 10), ("nav3", 11, 15)):
            texto = (paginas / f"{nome}.html").read_text(encoding="utf-8")  # cada arquivo tem os itens da sua página
            self.assertEqual([i for i in site_prova.itens("nav", 15) if i in texto],
                             [site_prova.item("nav", n) for n in range(de, ate + 1)], nome)
            self.assertIn(f"paginas/{nome}.html\t", self.indice)

    def test_terminou_sem_falha_nem_travar(self):
        self.assertEqual(self.processo.returncode, 0, self.processo.stderr[-3000:])
        self.assertNotIn("a exploração parou", self.processo.stderr)


class Fachada(unittest.TestCase):
    """(F5) Controle que só parece sem endereço: botão dentro de um link com endereço e botão ligado a um
    formulário pelo atributo `form`. Nenhum é clicado. E a página cuja resposta vem sem Content-Type, com um
    botão que navega: o download não cai."""

    @classmethod
    def setUpClass(cls):
        cls.pasta = Path(tempfile.mkdtemp(prefix="teste_fachada_"))
        cls.addClassCleanup(shutil.rmtree, cls.pasta, True)
        with site_prova.SiteProva() as site:
            cls.processo = baixar_site(DOWNLOAD / "baixar_site.py", "--explorar", "-o", str(cls.pasta / "saida"),
                                       site.url + "/inicio-fachada")
            cls.cliques_armadilha = site.cliques_armadilha
        cls.saida = cls.pasta / "saida"
        cls.cliques = [x for x in cls.processo.stderr.splitlines() if x.strip().startswith("clique ")]

    def test_botao_dentro_de_link_com_endereco_nao_e_clicado(self):
        self.assertEqual([x for x in self.cliques if "/alvo-do-link" in x], [])  # "clique N em ... navegou para ..."
        self.assertIn(site_prova.item("eml", 3), textos(self.saida, "em-link"))
        # o endereço do link segue na fila, como qualquer <a href>
        self.assertIn("paginas/alvo-do-link.html\t", (self.saida / "indice.tsv").read_text(encoding="utf-8"))

    def test_botao_ligado_a_formulario_pelo_atributo_form_nao_e_clicado(self):
        self.assertEqual(self.cliques_armadilha, 0, self.processo.stderr[-3000:])  # o formulário aponta para /api/excluir
        self.assertIn(site_prova.item("dfo", 3), textos(self.saida, "de-form"))

    def test_clique_que_navega_em_pagina_sem_content_type_nao_derruba_o_download(self):
        self.assertNotIn("Traceback", self.processo.stderr, self.processo.stderr[-3000:])
        self.assertEqual(self.processo.returncode, 0, self.processo.stderr[-3000:])
        texto = (self.saida / "paginas" / "sem-tipo.html").read_text(encoding="utf-8")
        self.assertIn(site_prova.item("nav", 5), texto)  # salva como estava antes do clique
        self.assertIn("paginas/nav2.html\t", (self.saida / "indice.tsv").read_text(encoding="utf-8"))


class Perdas(unittest.TestCase):
    """(F5) O que a exploração perdia sem avisar: troca pequena (uma foto por vez), lista que recicla os itens,
    conteúdo que chega depois do clique sem pedido HTTP, clique que navega para um 404 e texto com um substituto
    UTF-16 solto."""

    @classmethod
    def setUpClass(cls):
        cls.pasta = Path(tempfile.mkdtemp(prefix="teste_perdas_"))
        cls.addClassCleanup(shutil.rmtree, cls.pasta, True)
        with site_prova.SiteProva() as site:
            cls.processo = baixar_site(DOWNLOAD / "baixar_site.py", "--explorar", "-o", str(cls.pasta / "saida"),
                                       site.url + "/inicio-perdas")
        cls.saida = cls.pasta / "saida"
        indice = cls.saida / "indice.tsv"
        cls.indice = indice.read_text(encoding="utf-8") if indice.exists() else ""
        cls.tela = cls.processo.stderr[-4000:]

    def test_troca_de_uma_foto_por_vez_guarda_cada_estado(self):
        texto = textos(self.saida, "fotos")
        faltam = [n for n in range(1, site_prova.FOTOS + 1) if f"Foto {n} de {site_prova.FOTOS}" not in texto]
        self.assertEqual(faltam, [], self.tela)
        sem_imagem = [n for n in range(1, site_prova.FOTOS + 1) if f"/img/foto-{n}.svg\t" not in self.indice]
        self.assertEqual(sem_imagem, [], self.tela)

    def test_lista_que_recicla_os_itens_poe_todos_os_links_e_imagens_na_fila(self):
        total = range(1, site_prova.VIRTUAL + 1)
        self.assertEqual([n for n in total if f"paginas/v/{n}.html\t" not in self.indice], [], self.tela)
        self.assertEqual([n for n in total if f"/img/vir-{n}.svg\t" not in self.indice], [], self.tela)

    def test_conteudo_que_chega_depois_do_clique_sem_pedido_nao_e_dado_por_perdido(self):
        texto = textos(self.saida, "tardio")
        self.assertEqual([i for i in site_prova.itens("tar", site_prova.TARDIO) if i not in texto], [], self.tela)

    def test_clique_que_navega_para_um_404_nao_perde_a_pagina_explorada(self):
        self.assertIn("paginas/leva-a-404.html\t", self.indice, self.tela)
        self.assertIn(site_prova.item("l404", 3), textos(self.saida, "leva-a-404"))

    def test_substituto_solto_no_texto_nao_derruba_o_download(self):
        self.assertNotIn("Traceback", self.processo.stderr, self.tela)
        self.assertIn("paginas/substituto.html\t", self.indice, self.tela)
        self.assertIn(site_prova.item("sub", 3), textos(self.saida, "substituto"))

    def test_terminou(self):
        self.assertEqual(self.processo.returncode, 0, self.tela)
        self.assertNotIn("a exploração parou", self.processo.stderr)


EXPLODE = r"""
import sys
sys.path.insert(0, sys.argv[1])
import baixar_site as b
pedir = b.pedir
def pedir_que_explode(url):
    if url.endswith("/explode"):
        raise RuntimeError("erro que ninguém previu")
    return pedir(url)
b.pedir = pedir_que_explode
sys.argv = ["baixar_site.py", "-o", sys.argv[2], sys.argv[3]]
b.main()
"""


class EnderecoTorto(unittest.TestCase):
    """(F5) O que vem do site e não é OSError (host malformado, redirecionamento malformado, codificação que o
    Python não conhece, erro qualquer numa página) falha sozinho: o resto do download segue e o índice é gravado.
    Pedido comum, sem Chromium."""

    def rodar(self, caminho, script=None):
        self.pasta = Path(tempfile.mkdtemp(prefix="teste_torto_"))
        self.addCleanup(shutil.rmtree, self.pasta, True)
        with site_prova.SiteProva() as site:
            if script:
                r = subprocess.run([sys.executable, "-c", script, str(DOWNLOAD), str(self.pasta), site.url + caminho],
                                   env=ENV, capture_output=True, text=True, timeout=120)
            else:
                r = baixar_site(SCRIPT, "-o", str(self.pasta), site.url + caminho)
        self.assertNotIn("Traceback", r.stderr, r.stderr[-3000:])
        self.assertEqual(r.returncode, 0, r.stderr[-3000:])
        return r, (self.pasta / "indice.tsv").read_text(encoding="utf-8")

    def test_imagem_de_host_malformado_e_recusada_e_os_outros_arquivos_vem(self):
        r, indice = self.rodar("/host-torto")
        self.assertIn("recusado: http://a..b/x.png", r.stderr)
        self.assertIn("/logo.svg\t", indice)  # vem depois da imagem torta na página

    def test_redirecionamento_para_endereco_malformado_falha_so_aquela_pagina(self):
        r, indice = self.rodar("/inicio-redir-torto")
        self.assertIn("/redir-torto (redirecionamento", r.stderr)
        self.assertIn("paginas/depois.html\t", indice)
        self.assertIn("(1 falhas)", r.stderr)

    def test_codificacao_desconhecida_vale_utf8(self):
        r, indice = self.rodar("/charset-torto")
        self.assertIn(site_prova.item("cha", 3), textos(self.pasta, "charset-torto"))
        self.assertIn("paginas/depois.html\t", indice)  # o link da página foi lido

    def test_erro_que_ninguem_previu_numa_pagina_nao_derruba_o_download(self):
        r, indice = self.rodar("/inicio-explode", EXPLODE)
        self.assertIn("/explode (RuntimeError: erro que ninguém previu)", r.stderr)
        self.assertIn("paginas/depois.html\t", indice)


TETOS = r"""
import sys
sys.path.insert(0, sys.argv[1])
import explorar
explorar.ROLAGENS, explorar.CLIQUES = int(sys.argv[2]), int(sys.argv[3])
import baixar_site as b
sys.argv = ["baixar_site.py", "--explorar", "-o", sys.argv[4], sys.argv[5]]
b.main()
"""


class Tetos(unittest.TestCase):
    """(D11, D12) Os tetos por página, baixados pelo teste para a prova caber em segundos. O de rolagens volta a
    zero a cada clique que traz conteúdo; texto que muda sozinho (relógio) não conta como novidade, nem na rolagem
    nem no clique."""

    def rodar(self, caminho, rolagens, cliques=200):
        pasta = Path(tempfile.mkdtemp(prefix="teste_tetos_"))
        self.addCleanup(shutil.rmtree, pasta, True)
        with site_prova.SiteProva() as site:
            r = subprocess.run([sys.executable, "-c", TETOS, str(DOWNLOAD), str(rolagens), str(cliques), str(pasta),
                                site.url + caminho], env=ENV, capture_output=True, text=True, timeout=300)
        self.assertEqual(r.returncode, 0, r.stderr[-3000:])
        return r.stderr, pasta

    def test_lista_longa_de_carregar_mais_nao_para_no_teto_de_rolagens(self):
        tela, pasta = self.rodar("/mais", 8)  # a página inteira pede mais de 8 rolagens; entre dois cliques, menos
        self.assertNotIn("teto de", tela, tela[-3000:])
        texto = textos(pasta, "mais")
        self.assertEqual([i for i in site_prova.itens("mais", site_prova.MAIS) if i not in texto], [], tela[-3000:])
        rolagens = [int(n) for n in re.findall(r"rolagem (\d+):", tela)]
        self.assertGreater(max(rolagens), 8, tela[-3000:])  # a página toda pediu mais rolagens que o teto

    def test_rolagem_sem_fim_ainda_para_no_teto_de_rolagens(self):
        tela, pasta = self.rodar("/lento", 8)
        self.assertIn("teto de 8 rolagens", tela, tela[-3000:])
        self.assertIn(site_prova.item("len", 1), textos(pasta, "lento"))

    def test_relogio_na_pagina_nao_gasta_as_rolagens_nem_rende_clique_sem_fim(self):
        tela, pasta = self.rodar("/relogio", 30, 6)
        self.assertNotIn("teto de", tela, tela[-3000:])
        texto = textos(pasta, "relogio")
        self.assertEqual([i for i in site_prova.itens("rel", site_prova.RELOGIO) if i not in texto], [], tela[-3000:])
        # o botão esgotado continua na tela, com o relógio andando: um clique sem conteúdo e ele é descartado
        self.assertIn("clique 3 em 'Carregar mais': nada de novo; descartado", tela, tela[-3000:])
        self.assertNotIn("clique 4", tela)


class ListaGrande(unittest.TestCase):
    """(D13) A lista de controles mandada à IA tem um teto em caracteres, para caber no contexto padrão do Ollama.
    Passando dele, cada controle encolhe os campos até caber na sua parte (das classes ao texto, que é o último) e
    nenhum controle sai da lista. A classe IA fala com um Ollama falso, sem Chromium."""

    RESTO = {"tag": "button", "texto": "Trazer o resto", "aria": "", "title": "", "rel": "", "id": "resto",
             "classe": "resto"}

    def perguntar(self, candidatos):
        import explorar
        avisos = []
        with ollama_falso.OllamaFalso() as ollama, \
                unittest.mock.patch.dict(os.environ, {explorar.OLLAMA_ENV: ollama.url}):
            ia = explorar.IA("modelo-de-teste:1b", aviso=avisos.append)
            resposta = ia.perguntar("http://exemplo.com/", "t", candidatos)
            ia.descarregar()
            prompt = ollama.pedidos[0]["prompt"]
        lista = prompt.split("Controles:\n", 1)[1]
        self.assertLessEqual(len(lista), explorar.LISTA)
        controles = ollama_falso.controles_do_prompt(prompt)
        self.assertEqual([c["indice"] for c in controles], list(range(len(candidatos))))  # nenhum saiu da lista
        return resposta, controles, [a for a in avisos if "encurt" in a]

    def test_classes_e_ids_compridos_encolhem_e_os_textos_ficam_inteiros(self):
        enfeites = [{"tag": "button", "texto": f"Filtro {n:02d}", "aria": "", "title": "", "rel": "",
                     "id": f"filtro-{n:02d}-" + "i" * 60, "classe": f"css-{n:02d} " + "c" * 200} for n in range(39)]
        resposta, controles, avisos = self.perguntar([*enfeites, self.RESTO])
        self.assertEqual(resposta, (39, "carregar_mais"))
        self.assertEqual([c["texto"] for c in controles], [f"Filtro {n:02d}" for n in range(39)] + ["Trazer o resto"])
        self.assertTrue(all(len(c["classes"]) < 80 and len(c["id"]) < 80 for c in controles[:39]))
        self.assertEqual(len(avisos), 1, avisos)

    def test_todos_os_campos_compridos_ainda_cabem_e_o_texto_e_o_ultimo_a_encolher(self):
        enfeites = [{"tag": "button", "texto": f"t{n:02d} " + "t" * 200, "aria": f"a{n:02d} " + "a" * 200,
                     "title": f"l{n:02d} " + "l" * 200, "rel": "", "id": f"i{n:02d}-" + "i" * 200,
                     "classe": f"c{n:02d} " + "c" * 200} for n in range(39)]
        resposta, controles, avisos = self.perguntar([*enfeites, self.RESTO])
        self.assertEqual(resposta, (39, "carregar_mais"))
        self.assertEqual(controles[39]["texto"], "Trazer o resto")
        for n, c in enumerate(controles[:39]):
            self.assertEqual((c["classes"], c["id"], c["title"], c["aria-label"]), ("", "", "", ""), c)
            self.assertTrue(c["texto"].startswith(f"t{n:02d} ttttttttttttttttttttt"), c)  # o texto ainda diz quem é
        self.assertEqual(len(avisos), 1, avisos)

    def test_lista_que_cabe_vai_como_sempre_foi(self):
        comuns = [{"tag": "button", "texto": f"Filtro {n:02d}", "aria": "", "title": "", "rel": "",
                   "id": f"filtro-{n:02d}", "classe": "c" * 200} for n in range(9)]
        resposta, controles, avisos = self.perguntar([*comuns, self.RESTO])
        self.assertEqual(resposta, (9, "carregar_mais"))
        self.assertTrue(all(c["classes"] == "c" * 80 and c["id"] == f"filtro-{n:02d}"
                            for n, c in enumerate(controles[:9])))
        self.assertEqual(avisos, [])


class PalavrasProibidas(unittest.TestCase):
    def test_entrar_sair_e_cancelar_assinatura_escritos_juntos(self):
        import explorar
        vazio = {"tag": "button", "texto": "", "aria": "", "title": "", "rel": "", "id": "", "classe": ""}
        for texto in ("Signin", "Signup", "Signout", "Unsubscribe", "Sign-in", "Log out"):
            for campo in ("texto", "aria", "title"):
                with self.subTest(texto=texto, campo=campo):
                    self.assertTrue(explorar.proibido({**vazio, campo: texto}))
        for texto in ("Próxima »", "Ver mais", "Carregar mais", "Mais antigas"):
            with self.subTest(texto=texto):
                self.assertFalse(explorar.proibido({**vazio, "texto": texto}))


class ModeloDeNuvem(unittest.TestCase):
    """(F5) Modelo de nuvem do Ollama (nome terminado em "cloud"): o Ollama local mandaria a lista de controles
    para fora. A IA fica de fora e seguem só as regras. Nomes fictícios."""

    def test_modelo_de_nuvem_e_recusado_sem_nenhum_pedido(self):
        import explorar
        for modelo, de_nuvem in (("ficticio:cloud", True), ("ficticio:120b-cloud", True), ("FICTICIO:CLOUD", True),
                                 ("modelo-de-teste:1b", False), ("nuvem-ficticia:7b", False)):
            with self.subTest(modelo=modelo), ollama_falso.OllamaFalso() as ollama, \
                    unittest.mock.patch.dict(os.environ, {explorar.OLLAMA_ENV: ollama.url}):
                avisos = []
                ia = explorar.IA(modelo, aviso=avisos.append)
                self.assertEqual(ia.fora, de_nuvem)
                self.assertEqual(any("nuvem" in a for a in avisos), de_nuvem, avisos)
                resposta = ia.perguntar("http://exemplo.com/", "t", ModeloDeOutroPrograma.CONTROLES)
                ia.descarregar()
                self.assertEqual(resposta is None, de_nuvem)
                self.assertEqual(ollama.chamadas + ollama.consultas == 0, de_nuvem)


class PedidoPendurado(unittest.TestCase):
    def test_pedido_que_nunca_responde_nao_trava_a_exploracao(self):
        with tempfile.TemporaryDirectory(prefix="teste_pend_") as tmp, site_prova.SiteProva() as site:
            inicio = time.monotonic()
            r = baixar_site(DOWNLOAD / "baixar_site.py", "--explorar", "-o", tmp, site.url + "/pendurada")
            demorou = time.monotonic() - inicio
            self.assertEqual(r.returncode, 0, r.stderr[-3000:])
            self.assertLess(demorou, 60, f"{demorou:.0f} s\n{r.stderr[-2000:]}")
            self.assertIn("sem resposta há", r.stderr)  # o pedido pendurado foi notado e deixado de lado
            self.assertIn("pend-007", textos(Path(tmp), "pendurada"))


SCRIPT = DOWNLOAD / "baixar_site.py"


def porta_fechada():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]  # fechada ao sair do with: ninguém escuta nela


class IaNaDuvida(unittest.TestCase):
    """O controle que nenhuma regra reconhece ("Trazer o resto"): o Ollama falso o aponta."""

    @classmethod
    def setUpClass(cls):
        cls.pasta = Path(tempfile.mkdtemp(prefix="teste_ia_"))
        cls.addClassCleanup(shutil.rmtree, cls.pasta, True)
        cls.ollama = ollama_falso.OllamaFalso().__enter__()
        cls.addClassCleanup(cls.ollama.__exit__)
        with site_prova.SiteProva() as site:
            cls.processo = baixar_site(SCRIPT, "--explorar", "--llm", "modelo-de-teste:1b", "-o",
                                       str(cls.pasta / "saida"), site.url + "/inicio-ia", ollama=cls.ollama.url)
            cls.cliques_trazer = site.cliques_trazer
        cls.saida = cls.pasta / "saida"

    def test_todos_os_itens_aparecem_nos_arquivos_salvos(self):
        texto = textos(self.saida, "trazer")
        faltam = [i for i in site_prova.itens("res", 6) if i not in texto]
        self.assertEqual(faltam, [], self.processo.stderr[-3000:])
        self.assertEqual(self.cliques_trazer, 1)

    def test_a_tela_mostra_a_escolha_da_ia(self):
        self.assertIn('IA escolheu \'Trazer o resto\' (carregar mais)', self.processo.stderr)

    def test_a_pagina_de_regra_nao_pergunta_a_ia(self):
        # só /trazer pergunta (duas vezes: antes do clique e, sobrando o "Tema escuro", depois); /mais casou por regra
        self.assertEqual(self.ollama.chamadas, 2, self.processo.stderr[-2000:])
        for pedido in self.ollama.pedidos:
            self.assertRegex(pedido["prompt"], r"Endereço da página: http://127\.0\.0\.1:\d+/trazer\n")
        texto = textos(self.saida, "mais")
        self.assertEqual([i for i in site_prova.itens("mais", site_prova.MAIS) if i not in texto], [])

    def test_o_pedido_que_o_ollama_recebeu(self):
        pedido = self.ollama.pedidos[0]
        self.assertEqual(pedido["model"], "modelo-de-teste:1b")  # o do --llm
        self.assertIs(pedido["stream"], False)
        self.assertIs(pedido["think"], False)
        self.assertEqual(pedido["options"]["temperature"], 0)
        esquema = pedido["format"]
        self.assertEqual(sorted(esquema["properties"]), ["indice", "tipo"])
        self.assertEqual(esquema["properties"]["tipo"]["enum"], ["proxima", "carregar_mais", "nenhum"])
        self.assertEqual(esquema["required"], ["indice", "tipo"])
        self.assertIn("/trazer", pedido["prompt"])  # endereço da página
        self.assertIn("Trazer o resto", pedido["prompt"])
        self.assertIn("só dados", pedido["prompt"])  # o texto da página não é ordem

    def test_o_modelo_e_descarregado_no_fim(self):
        self.assertEqual([d["model"] for d in self.ollama.descargas], ["modelo-de-teste:1b"])
        self.assertEqual(self.processo.returncode, 0, self.processo.stderr[-3000:])


class LimitesDoPedido(unittest.TestCase):
    def test_no_maximo_40_candidatos_com_texto_de_ate_80_caracteres(self):
        with tempfile.TemporaryDirectory(prefix="teste_muitos_") as tmp, site_prova.SiteProva() as site, \
                ollama_falso.OllamaFalso(lambda p, c: json.dumps({"indice": None, "tipo": "nenhum"})) as ollama:
            r = baixar_site(SCRIPT, "--explorar", "-o", tmp, site.url + "/muitos", ollama=ollama.url)
            self.assertEqual(r.returncode, 0, r.stderr[-3000:])
            self.assertEqual(ollama.chamadas, 1)
            controles = ollama_falso.controles_do_prompt(ollama.pedidos[0]["prompt"])
            self.assertEqual(len(controles), 40)  # a página tem 50
            self.assertEqual([c["indice"] for c in controles], list(range(40)))
            # os 105 caracteres de cada texto foram cortados em 80 e, com a lista passando do teto, em menos
            self.assertTrue(all(c["texto"].startswith("Botão ") and 30 < len(c["texto"]) <= 80 for c in controles))
            self.assertLessEqual(len(ollama.pedidos[0]["prompt"].split("Controles:\n", 1)[1]), 6000)
            self.assertIn('IA respondeu "nenhum"', r.stderr)


class RespostaRuim(unittest.TestCase):
    """O que a IA devolve de errado vale "nenhum": nada é clicado e o download termina bem."""

    def rodar(self, resposta):
        with tempfile.TemporaryDirectory(prefix="teste_ruim_") as tmp, site_prova.SiteProva() as site, \
                ollama_falso.OllamaFalso(lambda p, c: resposta) as ollama:
            r = baixar_site(SCRIPT, "--explorar", "-o", tmp, site.url + "/trazer", ollama=ollama.url)
            self.assertEqual(ollama.chamadas, 1)
            return r, site.cliques_trazer, textos(Path(tmp), "trazer")

    def test_respostas_invalidas(self):
        casos = {"índice fora da lista": json.dumps({"indice": 99, "tipo": "carregar_mais"}),
                 "índice negativo": json.dumps({"indice": -1, "tipo": "proxima"}),
                 "tipo fora do esquema": json.dumps({"indice": 1, "tipo": "apagar_tudo"}),
                 "tipo nenhum com índice": json.dumps({"indice": 1, "tipo": "nenhum"}),
                 "índice que não é número": json.dumps({"indice": "1", "tipo": "proxima"}),
                 "JSON quebrado": '{"indice": 1, "tipo": "carre'}
        for nome, resposta in casos.items():
            with self.subTest(nome):
                r, cliques, texto = self.rodar(resposta)
                self.assertEqual(r.returncode, 0, r.stderr[-3000:])
                self.assertEqual(cliques, 0)  # nada foi clicado
                self.assertNotIn(site_prova.item("res", 4), texto)
                self.assertIn('IA respondeu "nenhum"', r.stderr)


class OllamaParado(unittest.TestCase):
    def test_avisa_uma_vez_o_que_fazer_e_as_regras_continuam(self):
        with tempfile.TemporaryDirectory(prefix="teste_parado_") as tmp, site_prova.SiteProva() as site:
            r = baixar_site(SCRIPT, "--explorar", "-o", tmp, site.url + "/inicio-ia",
                            ollama=f"http://127.0.0.1:{porta_fechada()}")
            self.assertEqual(r.returncode, 0, r.stderr[-3000:])
            self.assertEqual(r.stderr.count("ollama serve"), 1)  # avisa uma vez
            self.assertIn("ollama pull gemma4:12b", r.stderr)
            self.assertEqual(site.cliques_trazer, 0)  # sem IA, na dúvida não clica
            texto = textos(Path(tmp), "mais")  # o caso de regra segue funcionando
            self.assertEqual([i for i in site_prova.itens("mais", site_prova.MAIS) if i not in texto], [])

    def test_modelo_ausente_avisa_o_pull(self):
        class SemModelo(ollama_falso.Manipulador):
            def do_POST(self):
                self.rfile.read(int(self.headers.get("Content-Length", 0)))
                dados = json.dumps({"error": "model 'x' not found"}).encode()
                self.send_response(404)
                self.send_header("Content-Length", str(len(dados)))
                self.end_headers()
                self.wfile.write(dados)

        servidor = http.server.ThreadingHTTPServer(("127.0.0.1", 0), SemModelo)
        servidor.carregados = None  # o /api/ps deste servidor responde 404
        threading.Thread(target=servidor.serve_forever, daemon=True).start()
        try:
            with tempfile.TemporaryDirectory(prefix="teste_semmodelo_") as tmp, site_prova.SiteProva() as site:
                r = baixar_site(SCRIPT, "--explorar", "--llm", "nao-existe:1b", "-o", tmp, site.url + "/trazer",
                                ollama=f"http://127.0.0.1:{servidor.server_address[1]}")
                self.assertEqual(r.returncode, 0, r.stderr[-3000:])
                self.assertIn("ollama pull nao-existe:1b", r.stderr)
                self.assertIn("model 'x' not found", r.stderr)
        finally:
            servidor.shutdown()
            servidor.server_close()


class EnderecoDoOllama(unittest.TestCase):
    """Só 127.0.0.1, localhost e ::1: a lista de controles nunca sai da máquina."""

    def endereco(self, valor):
        import explorar
        antigo = os.environ.get(explorar.OLLAMA_ENV)
        os.environ[explorar.OLLAMA_ENV] = valor
        try:
            return explorar.endereco_ollama()
        finally:
            if antigo is None:
                del os.environ[explorar.OLLAMA_ENV]
            else:
                os.environ[explorar.OLLAMA_ENV] = antigo

    def test_locais_passam(self):
        for v, esperado in (("http://127.0.0.1:11434", "http://127.0.0.1:11434/api/generate"),
                            ("http://localhost:11434", "http://localhost:11434/api/generate"),
                            ("http://[::1]:11434", "http://[::1]:11434/api/generate")):
            with self.subTest(v):
                self.assertEqual(self.endereco(v), (esperado, None))

    def test_nao_locais_sao_recusados(self):
        for v in ("http://example.com:11434", "http://192.168.0.10:11434", "http://10.0.0.1", "http://0.0.0.0:11434",
                  "http://localhost.evil.com:11434", "http://127.0.0.1.evil.com", "http://localhost@evil.com",
                  "http://evil.com#@localhost", "ftp://127.0.0.1", "127.0.0.1:11434"):
            with self.subTest(v):
                url, motivo = self.endereco(v)
                self.assertIsNone(url)
                self.assertIn("recusei", motivo)

    def test_processo_com_endereco_de_fora_avisa_e_segue_so_com_regras(self):
        with tempfile.TemporaryDirectory(prefix="teste_fora_") as tmp, site_prova.SiteProva() as site:
            r = baixar_site(SCRIPT, "--explorar", "-o", tmp, site.url + "/trazer", ollama="http://example.com:11434")
            self.assertEqual(r.returncode, 0, r.stderr[-3000:])
            self.assertIn("recusei o endereço do Ollama", r.stderr)
            self.assertNotIn("ollama serve", r.stderr)  # não tentou falar com ele
            self.assertEqual(site.cliques_trazer, 0)


class ModeloDeOutroPrograma(unittest.TestCase):
    """(F5) O modelo que já estava na memória do Ollama antes da primeira pergunta fica lá no fim: outro programa
    o usa. A classe IA fala com um Ollama falso, sem Chromium."""

    CONTROLES = [{"tag": "button", "texto": "Trazer o resto", "aria": "", "title": "", "rel": "", "id": "b",
                  "classe": ""}]

    def usar(self, modelo, carregados, perguntas=1):
        import explorar
        avisos = []
        with ollama_falso.OllamaFalso(carregados=carregados) as ollama, \
                unittest.mock.patch.dict(os.environ, {explorar.OLLAMA_ENV: ollama.url}):
            ia = explorar.IA(modelo, aviso=avisos.append)
            for n in range(perguntas):
                self.assertEqual(ia.perguntar(f"http://exemplo.com/{n}", "t", [{**self.CONTROLES[0], "classe": str(n)}]),
                                 (0, "carregar_mais"))
            ia.descarregar()
            return ollama, avisos

    def test_modelo_que_ja_estava_carregado_nao_e_descarregado(self):
        ollama, avisos = self.usar("modelo-de-teste:1b", ["outro:2b", "modelo-de-teste:1b"], perguntas=3)
        self.assertEqual(ollama.descargas, [])
        self.assertEqual(ollama.consultas, 1)  # só antes da primeira pergunta
        self.assertEqual(len([a for a in avisos if "já estava na memória" in a]), 1)

    def test_nome_sem_etiqueta_vale_pelo_latest(self):
        ollama, _ = self.usar("modelo-de-teste", ["modelo-de-teste:latest"])
        self.assertEqual(ollama.descargas, [])

    def test_so_outro_modelo_carregado_descarrega_o_da_ferramenta(self):
        ollama, avisos = self.usar("modelo-de-teste:1b", ["outro:2b", "modelo-de-teste:7b"])
        self.assertEqual([d["model"] for d in ollama.descargas], ["modelo-de-teste:1b"])
        self.assertEqual([a for a in avisos if "já estava na memória" in a], [])

    def test_sem_resposta_do_ps_descarrega_como_antes(self):
        ollama, _ = self.usar("modelo-de-teste:1b", None)
        self.assertEqual([d["model"] for d in ollama.descargas], ["modelo-de-teste:1b"])


class MemoriaPorLayout(unittest.TestCase):
    def test_30_paginas_do_mesmo_layout_com_ids_diferentes_perguntam_no_maximo_duas_vezes(self):
        with tempfile.TemporaryDirectory(prefix="teste_layouts_") as tmp, site_prova.SiteProva() as site, \
                ollama_falso.OllamaFalso() as ollama:
            r = baixar_site(SCRIPT, "--explorar", "-o", tmp, site.url + "/layouts", ollama=ollama.url)
            self.assertEqual(r.returncode, 0, r.stderr[-3000:])
            self.assertLessEqual(ollama.chamadas, 2, r.stderr[-3000:])
            saida = Path(tmp)
            for n in (1, 2, 15, 30):  # a resposta guardada também clica nas páginas seguintes
                self.assertIn(site_prova.item(f"l{n:02d}", 6), textos(saida, f"layout/{n}"), n)
            faltam = [n for n in range(1, site_prova.NLAYOUT + 1)
                      if site_prova.item(f"l{n:02d}", 6) not in textos(saida, f"layout/{n}")]
            self.assertEqual(faltam, [])


    def test_pagina_do_meio_sem_conteudo_nao_apaga_a_resposta_guardada(self):
        """Na página 4 o clique guardado não traz nada; as páginas 5 a 8 continuam recebendo o clique."""
        with tempfile.TemporaryDirectory(prefix="teste_vazio_") as tmp, site_prova.SiteProva() as site, \
                ollama_falso.OllamaFalso() as ollama:
            site.layouts_vazios = {4}
            r = baixar_site(SCRIPT, "--explorar", "-o", tmp, site.url + "/layouts-vazio", ollama=ollama.url)
            self.assertEqual(r.returncode, 0, r.stderr[-3000:])
            self.assertLessEqual(ollama.chamadas, 2, r.stderr[-3000:])
            saida = Path(tmp)
            sem = [n for n in range(1, 9) if site_prova.item(f"l{n:02d}", 6) not in textos(saida, f"layout/{n}")]
            self.assertEqual(sem, [4], r.stderr[-3000:])  # só a que não tem o que trazer


def servidor_http(manipulador):
    servidor = http.server.ThreadingHTTPServer(("127.0.0.1", 0), manipulador)
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    return servidor


class RedirecionamentoDoOllama(unittest.TestCase):
    def test_redirecionamento_nao_e_seguido(self):
        pedidos_do_destino = []

        class Destino(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                pedidos_do_destino.append(self.path)
                self.send_response(200)
                self.end_headers()

        destino = servidor_http(Destino)

        class Redireciona(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                self.rfile.read(int(self.headers.get("Content-Length", 0)))
                self.send_response(307)
                self.send_header("Location", f"http://127.0.0.1:{destino.server_address[1]}/api/generate")
                self.send_header("Content-Length", "0")
                self.end_headers()

        origem = servidor_http(Redireciona)
        try:
            with tempfile.TemporaryDirectory(prefix="teste_redir_") as tmp, site_prova.SiteProva() as site:
                r = baixar_site(SCRIPT, "--explorar", "-o", tmp, site.url + "/trazer",
                                ollama=f"http://127.0.0.1:{origem.server_address[1]}")
                self.assertEqual(r.returncode, 0, r.stderr[-3000:])
                self.assertEqual(pedidos_do_destino, [])  # o segundo servidor não recebeu nada
                self.assertEqual(r.stderr.count("ollama serve"), 1)
                self.assertEqual(site.cliques_trazer, 0)
        finally:
            for x in (origem, destino):
                x.shutdown()
                x.server_close()


class CtrlCComIa(unittest.TestCase):
    """Ctrl+C depois de a IA ter sido usada, ou no meio da chamada a ela: o modelo é descarregado."""

    def interromper(self, ollama, alvo, inicio_url, ate=60):
        """Roda o baixar_site.py em grupo próprio, espera `alvo()` ficar verdadeiro e manda SIGINT.
        Devolve (stderr, segundos que o processo levou para sair depois do SIGINT)."""
        with tempfile.TemporaryDirectory(prefix="teste_ctrlc_ia_") as tmp, site_prova.SiteProva() as site:
            env = {**ENV, "EXPLORAR_OLLAMA_URL": ollama.url}
            filho = subprocess.Popen([sys.executable, str(SCRIPT), "--explorar", "-o", tmp, site.url + inicio_url],
                                     env=env, text=True, stderr=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                     start_new_session=True)
            linhas = []
            threading.Thread(target=lambda: [linhas.append(x) for x in filho.stderr], daemon=True).start()
            try:
                fim = time.monotonic() + 300
                while not alvo() and time.monotonic() < fim and filho.poll() is None:
                    time.sleep(0.2)
                self.assertIsNone(filho.poll(), "o download acabou antes do Ctrl+C\n" + "".join(linhas[-20:]))
                self.assertTrue(alvo(), "".join(linhas[-20:]))
                inicio = time.monotonic()
                filho.send_signal(signal.SIGINT)
                filho.wait(timeout=ate)
                return "".join(linhas), time.monotonic() - inicio
            finally:
                if filho.poll() is None:
                    os.killpg(filho.pid, signal.SIGKILL)
                filho.stderr.close()
                try:  # sobra de Chromium deste grupo, se houver
                    os.killpg(filho.pid, signal.SIGKILL)
                except OSError:
                    pass

    def test_depois_de_a_ia_responder(self):
        with ollama_falso.OllamaFalso() as ollama:
            log, _ = self.interromper(ollama, lambda: ollama.chamadas >= 1, "/layouts")  # 30 páginas: é o meio
            self.assertIn("Interrompido", log)
            self.assertEqual(len(ollama.descargas), 1, log[-2000:])

    def test_no_meio_da_chamada_a_ia(self):
        def demora(pedido, controles):
            time.sleep(25)
            return apontar

        apontar = json.dumps({"indice": None, "tipo": "nenhum"})
        with ollama_falso.OllamaFalso(demora) as ollama:
            log, levou = self.interromper(ollama, lambda: ollama.chamadas >= 1, "/trazer")
            self.assertLess(levou, 20, f"saiu em {levou:.0f} s: esperou a resposta da IA\n{log[-2000:]}")
            self.assertEqual(len(ollama.descargas), 1, log[-2000:])


class SemExplorar(unittest.TestCase):
    """Sem --explorar, a saída é a de antes da F1, arquivo por arquivo."""

    @unittest.skipUnless((ANTES / "baixar_site.py").exists(), f"falta a cópia de antes da F1 em {ANTES}")
    def test_saida_igual_a_de_antes(self):
        with tempfile.TemporaryDirectory(prefix="teste_antes_") as tmp, site_prova.SiteProva() as site:
            tmp = Path(tmp)
            (tmp / "download").mkdir()
            for nome in ("baixar_site.py", "busca_profunda.py"):
                shutil.copy(ANTES / nome, tmp / "download" / nome)
            (tmp / "rede").symlink_to(RAIZ / "rede")  # o script de antes acha o rede/tor.py ao lado da pasta dele
            antes = baixar_site(tmp / "download" / "baixar_site.py", "-o", str(tmp / "antes"), site.url + "/")
            agora = baixar_site(DOWNLOAD / "baixar_site.py", "-o", str(tmp / "agora"), site.url + "/")
            self.assertEqual(antes.returncode, 0, antes.stderr)
            self.assertEqual(agora.returncode, 0, agora.stderr)
            ver = lambda raiz: {str(a.relative_to(raiz)): a.read_bytes() for a in raiz.rglob("*") if a.is_file()}
            a, b = ver(tmp / "antes"), ver(tmp / "agora")
            self.assertEqual(sorted(a), sorted(b))
            self.assertIn("indice.tsv", a)
            for nome in a:
                self.assertEqual(a[nome], b[nome], f"{nome} mudou")
            # a única linha nova é o aviso da F3 de que o endereço digitado (127.0.0.1) é local; o resto é igual
            avisos = [l for l in agora.stderr.splitlines(True) if l.startswith("Aviso: 127.0.0.1:")]
            self.assertEqual(len(avisos), 1, agora.stderr)
            self.assertEqual(antes.stderr.replace(str(tmp / "antes"), "X"),
                             agora.stderr.replace(avisos[0], "").replace(str(tmp / "agora"), "X"))


def descendentes(pid):
    """{pid: início} do processo e de todos os filhos, netos etc., lidos do /proc."""
    filhos, inicio = {}, {}
    for d in Path("/proc").glob("[0-9]*"):
        try:
            resto = (d / "stat").read_text().rsplit(")", 1)[1].split()
        except (OSError, IndexError):
            continue
        filhos.setdefault(int(resto[1]), []).append(int(d.name))
        inicio[int(d.name)] = resto[19]
    achados, pilha = {}, [pid]
    while pilha:
        p = pilha.pop()
        if p in inicio:
            achados[p] = inicio[p]
        pilha += filhos.get(p, [])
    return achados


def vivos(grupo, conhecidos):
    """Processos do grupo (o que começou com o filho do teste) ou da lista `conhecidos` que ainda rodam."""
    achados = []
    for d in Path("/proc").glob("[0-9]*"):
        try:
            resto = (d / "stat").read_text().rsplit(")", 1)[1].split()
        except (OSError, IndexError):
            continue
        pid = int(d.name)
        if resto[0] != "Z" and (int(resto[2]) == grupo or conhecidos.get(pid) == resto[19]):
            achados.append(pid)
    return achados


class Interrupcao(unittest.TestCase):
    def test_ctrl_c_no_meio_da_rolagem_grava_o_indice_e_nao_deixa_chromium(self):
        with tempfile.TemporaryDirectory(prefix="teste_ctrlc_") as tmp, site_prova.SiteProva() as site:
            saida = Path(tmp) / "saida"
            # grupo próprio: só os processos deste teste entram na conta; o Chromium do Pedro não
            filho = subprocess.Popen([sys.executable, str(DOWNLOAD / "baixar_site.py"), "--explorar", "-o",
                                      str(saida), site.url + "/inicio-lento"], env=ENV, text=True,
                                     stderr=subprocess.PIPE, stdout=subprocess.DEVNULL, start_new_session=True)
            linhas = queue.Queue()
            threading.Thread(target=lambda: [linhas.put(x) for x in filho.stderr], daemon=True).start()
            log, conhecidos = [], {}
            try:
                fim = time.monotonic() + 600
                while time.monotonic() < fim:
                    try:
                        log.append(linhas.get(timeout=5))
                    except queue.Empty:
                        if filho.poll() is not None:
                            break
                        continue
                    if re.search(r"rolagem \d+: \+\d+ itens", log[-1]) and any("explorando" in x and "/lento" in x for x in log):
                        break  # já está rolando /lento: é o meio da rolagem
                else:
                    self.fail("a rolagem de /lento não começou\n" + "".join(log[-30:]))
                self.assertIsNone(filho.poll(), "o download acabou antes do Ctrl+C\n" + "".join(log[-30:]))
                conhecidos = descendentes(filho.pid)
                self.assertGreater(len(conhecidos), 1, "o Chromium não estava rodando")
                filho.send_signal(signal.SIGINT)
                filho.wait(timeout=120)
                while not linhas.empty():
                    log.append(linhas.get())
                indice = saida / "indice.tsv"
                self.assertTrue(indice.exists(), "".join(log[-30:]))
                self.assertIn("paginas/inicio-lento.html", indice.read_text(encoding="utf-8"))
                self.assertIn("Interrompido", "".join(log))
                for _ in range(100):  # o Chromium leva um instante para sair
                    sobraram = vivos(filho.pid, conhecidos)
                    if not sobraram:
                        break
                    time.sleep(0.1)
                self.assertEqual(sobraram, [], "processos deste teste ainda rodando")
            finally:
                if filho.poll() is None:
                    os.killpg(filho.pid, signal.SIGKILL)
                filho.stderr.close()
                for p in vivos(filho.pid, conhecidos):  # limpeza: só o que é deste teste
                    try:
                        os.kill(p, signal.SIGKILL)
                    except OSError:
                        pass


if __name__ == "__main__":
    unittest.main()
