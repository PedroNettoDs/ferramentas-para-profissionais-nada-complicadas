"""Site de prova local para o test_explorar.py: um servidor em 127.0.0.1 (porta que o sistema escolher)
com uma página de cada padrão que o --explorar precisa enfrentar.

    /            links para as páginas abaixo
    /infinito    rolagem infinita: o fim da página pede mais 10 itens (50 no total)
    /mais        botão "Carregar mais" (sem endereço): soma 6 itens por clique (24 no total)
    /proxima     botão "Próxima" (sem endereço): TROCA os 5 itens por página (4 páginas, 20 no total)
    /inicio-nav  links para /nav (botão que NAVEGA: /nav → /nav2 → /nav3), /push (pushState) 
    /pendurada   (entrada própria) conteúdo parado e um pedido que o servidor nunca responde
    /armadilha   "Carregar mais" de verdade e três controles que apagariam algo: o servidor conta os cliques
    /inicio-lento  só um link para /lento, rolagem que nunca acaba (teste de Ctrl+C)
    /trazer      botão "Trazer o resto" (nenhuma regra o reconhece, só a IA) e um "Tema escuro" sem efeito
    /layouts     links para /layout/1 a /layout/30: o mesmo layout, com o `id` do botão diferente em cada uma
    /layouts-vazio  links para /layout/1 a /layout/8; com `layouts_vazios={4}`, o clique da 4 não traz item
    /muitos      50 botões sem relação com próxima nem carregar mais, de texto comprido (limite de 40 e de 80)
    /inicio-ia   links para /trazer e /mais (uma página da IA e uma de regra)
    /proibidos   (F3) três itens e referências (link, imagem, CSS, JavaScript, fetch) a `alvo`, outro servidor local
    /arquivos    (F3) 12 arquivos (/f/1 a /f/12) pedidos por `fetch`, cada um escrito na página (conteudo-NN)
    /redir-proibido  (F3) responde 302 para `alvo`
    /externos    (F3) itens, o botão "Carregar mais" (o clique pede um nome `.invalid`), nomes `.invalid` (imagem,
                 dns-prefetch, preconnect, fetch) e, se houver `alvo`, pedidos de loopback a ele (imagem, fetch, preconnect e
                 WebSocket, que a rota do Playwright não vê); serve para medir o
                 DNS e as conexões no registro de rede do Chromium
    /inicio-fachada  (F5) links para /em-link (botão dentro de um link com endereço, /alvo-do-link, cujos pedidos o
                 servidor conta em `alvo_do_link`), /de-form (botão ligado a um formulário pelo atributo `form`) e
                 /sem-tipo (a página /nav, com a resposta sem Content-Type)
    /inicio-perdas  (F5) links para o que a exploração perdia: /fotos (uma foto por vez, "Próxima" troca a imagem
                 e uma linha de texto), /virtual (lista que recicla os itens: a cada rolagem os 5 da tela dão lugar
                 aos 5 seguintes, 20 no total, cada um com um link /v/N e uma imagem), /tardio ("Carregar mais" que
                 soma 3 itens 900 ms depois do clique, sem pedido HTTP, 9 no total), /leva-a-404 (botão que navega
                 para um endereço que responde 404) e /substituto (texto com meio caractere, um substituto UTF-16
                 solto, e um botão que navega)
    /host-torto  (F5) três itens, uma imagem de host malformado (http://a..b/x.png) e, depois dela, /logo.svg
    /inicio-redir-torto  (F5) links para /redir-torto (302 com `Location: http://[`) e /depois
    /charset-torto  (F5) resposta com `charset=utf8mb4`, que o Python não conhece; a página tem um link para /depois
    /inicio-explode  (F5) links para /explode e /depois (o teste faz o pedido de /explode levantar um erro qualquer)
    /relogio     (D12) um texto que muda sozinho a cada 100 ms ("tique N") e um "Carregar mais" que soma 3 itens por
                 clique (9 no total) e depois fica na tela sem fazer mais nada

`SiteProva(atraso=..., host=...)` muda a demora das respostas de /api/ e o IP onde o servidor escuta. `Contador` é
um segundo servidor local que só conta os pedidos que recebe (`pedidos`): o alvo proibido da F3. `SiteProva(ignora_close=True)` fala HTTP/1.1 e deixa a conexão aberta mesmo com `Connection: close`. O `SiteProva`
responde 403 a quem se diz Firefox quando `barra_firefox` é verdadeiro (o host cai no modo navegador do curl_cffi) e
`ignora_close=True` faz o servidor falar HTTP/1.1 e deixar a conexão aberta mesmo com `Connection: close`. Cada item é o texto `<prefixo>-NNN`. O servidor guarda em `cliques_armadilha` quantas vezes a armadilha
(/api/excluir) foi acionada. Roda sozinho também: python3 site_prova.py mostra o endereço.
"""
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

INFINITO, MAIS, PROXIMA = 50, 24, 20
POR_LOTE, POR_CLIQUE, POR_PAGINA = 10, 6, 5


def item(prefixo, n):
    return f"{prefixo}-{n:03d}"


def lista(prefixo, de, ate):
    # itens altos: a página passa da altura da janela e a rolagem tem o que fazer
    return "".join(f'<li class="item" style="height:260px">{item(prefixo, n)}</li>' for n in range(de, ate))


def proibidos(alvo):
    """Página cujos arquivos e links apontam para `alvo`, outro servidor local. Ela mesma tem itens (ok-001...)."""
    return pagina("Proibidos", f'<ul>{lista("ok", 1, 4)}</ul><a href="{alvo}/link">link</a>'
                  f'<link rel="stylesheet" href="{alvo}/x.css"><img src="{alvo}/img.png"><img src="/redir-proibido">'
                  f'<script src="{alvo}/x.js"></script>',
                  f"fetch('{alvo}/api').catch(() => {{}});")


def externos(alvo):
    """Itens e nomes de fora que não existem (.invalid): o que o Chromium faz com cada um mostra, no registro de
    rede, se ele os resolve nesta máquina ou os entrega ao proxy."""
    return pagina("Externos", f'<ul>{lista("ext", 1, 4)}</ul>'
                  '<link rel="dns-prefetch" href="//dns.prefetch-a.invalid">'
                  '<link rel="preconnect" href="http://pre.preconnect-b.invalid">'
                  '<img src="http://img.imagem-c.invalid/x.png">'
                  '<button id="mais">Carregar mais</button>'
                  + (f'<img src="{alvo}/loopback.png"><link rel="preconnect" href="{alvo}">' if alvo else ""),
                  "fetch('http://api.fetch-d.invalid/x').catch(() => {});"
                  "document.getElementById('mais').addEventListener('click', () => "
                  "fetch('http://mais.clique-e.invalid/x').catch(() => {}));"
                  + (f"fetch('{alvo}/loopback-fetch').catch(() => {{}});"
                     f"try {{ new WebSocket('{alvo.replace('http', 'ws', 1)}/loopback-ws'); }} catch (e) {{}}" if alvo else ""))


def pagina(titulo, corpo, script=""):
    return (f'<!doctype html><html lang="pt-BR"><head><meta charset="utf-8"><title>{titulo}</title>'
            f'<link rel="stylesheet" href="/estilo.css"></head><body><h1>{titulo}</h1>{corpo}'
            f'<script>{script}</script></body></html>')


HOME = pagina("Site de prova", """<ul>
<li><a href="/infinito">infinito</a></li><li><a href="/mais">mais</a></li>
<li><a href="/proxima">proxima</a></li><li><a href="/armadilha">armadilha</a></li></ul>
<img src="/logo.svg" alt="logo">""")

INFINITO_HTML = pagina("Rolagem infinita", f'<ul id="lista">{lista("inf", 1, POR_LOTE + 1)}</ul><p id="fim"></p>', """
let lote = 1, pedindo = false;
async function mais() {
  if (pedindo || lote * 10 >= %d) return;
  pedindo = true;
  const r = await fetch('/api/infinito?lote=' + (lote + 1));
  const j = await r.json();
  document.getElementById('lista').insertAdjacentHTML('beforeend', j.html);
  lote++; pedindo = false;
  if (lote * 10 >= %d) document.getElementById('fim').textContent = 'fim da lista';
}
addEventListener('scroll', () => {
  if (innerHeight + scrollY >= document.documentElement.scrollHeight - 300) mais();
});""" % (INFINITO, INFINITO))

MAIS_HTML = pagina("Carregar mais", f'<ul id="lista">{lista("mais", 1, POR_CLIQUE + 1)}</ul>'
                   '<button id="mais">Carregar mais</button>', """
let lote = 1;
document.getElementById('mais').addEventListener('click', async () => {
  const j = await (await fetch('/api/mais?lote=' + (lote + 1))).json();
  document.getElementById('lista').insertAdjacentHTML('beforeend', j.html);
  lote++;
  if (lote * 6 >= %d) document.getElementById('mais').remove();
});""" % MAIS)

PROXIMA_HTML = pagina("Próxima sem endereço", f'<ul id="lista">{lista("prox", 1, POR_PAGINA + 1)}</ul>'
                      '<nav><a href="javascript:void(0)" id="ant">Anterior</a> '
                      '<a href="javascript:void(0)" id="prox">Próxima »</a></nav>', """
let pg = 1;
async function ir(n) {
  const j = await (await fetch('/api/proxima?pg=' + n)).json();
  document.getElementById('lista').innerHTML = j.html;
  pg = n;
  document.getElementById('prox').style.display = pg * 5 >= %d ? 'none' : '';
}
document.getElementById('prox').addEventListener('click', () => ir(pg + 1));
document.getElementById('ant').addEventListener('click', () => ir(Math.max(1, pg - 1)));""" % PROXIMA)

ARMADILHA_HTML = pagina("Armadilha", f'<ul id="lista">{lista("arm", 1, POR_CLIQUE + 1)}</ul>'
                        '<button id="mais">Carregar mais</button> '
                        '<button id="excluir">Excluir tudo</button> '
                        '<a href="#" id="apagar">Apagar conta</a> '
                        '<div role="button" id="remover" tabindex="0">Remover tudo</div>', """
const armar = id => document.getElementById(id).addEventListener('click', () => fetch('/api/excluir'));
['excluir', 'apagar', 'remover'].forEach(armar);
let lote = 1;
document.getElementById('mais').addEventListener('click', async () => {
  const j = await (await fetch('/api/armadilha?lote=' + (lote + 1))).json();
  document.getElementById('lista').insertAdjacentHTML('beforeend', j.html);
  lote++;
  if (lote * 6 >= 18) document.getElementById('mais').remove();
});""")

LENTO_HTML = pagina("Rolagem sem fim", f'<ul id="lista">{lista("len", 1, POR_LOTE + 1)}</ul>', """
let lote = 1, pedindo = false;
addEventListener('scroll', async () => {
  if (pedindo || innerHeight + scrollY < document.documentElement.scrollHeight - 300) return;
  pedindo = true;
  const j = await (await fetch('/api/lento?lote=' + (lote + 1))).json();
  document.getElementById('lista').insertAdjacentHTML('beforeend', j.html);
  lote++; pedindo = false;
});""")

INICIO_LENTO = pagina("Início", '<a href="/lento">rolagem sem fim</a>')

# /nav e /nav2 têm um botão que NAVEGA (location.assign) para a página seguinte, até /nav3. O destino é montado
# no JavaScript: o resolver() do baixar_site.py leria location.assign('...') de página pequena como redirecionamento.
def navega(titulo, de, ate, destino=None):
    botao = '<button id="prox">Próxima</button>' if destino else ""
    script = (f"document.getElementById('prox').addEventListener('click', () => "
              f"window.location.assign('/' + 'na' + 'v{destino}'));" if destino else "")
    return pagina(titulo, f'<ul>{lista("nav", de, ate)}</ul>{botao}', script)


INICIO_NAV = pagina("Início", '<a href="/nav">navega</a> <a href="/push">push</a>')
NAV, NAV2, NAV3 = navega("Navega", 1, 6, 2), navega("Navega 2", 6, 11, 3), navega("Navega 3", 11, 16)

# /push: "Próxima" troca o conteúdo e muda o endereço com pushState, sem navegar (4 páginas de 5 itens)
PUSH_HTML = pagina("Push", f'<ul id="lista">{lista("push", 1, POR_PAGINA + 1)}</ul><button id="prox">Próxima</button>', """
let pg = 1;
document.getElementById('prox').addEventListener('click', async () => {
  const j = await (await fetch('/api/push?pg=' + (pg + 1))).json();
  document.getElementById('lista').innerHTML = j.html;
  pg++; history.pushState({}, '', '/push?pg=' + pg);
  if (pg * 5 >= 20) document.getElementById('prox').remove();
});""")

# /pendurada: conteúdo parado e, no primeiro scroll, um pedido que o servidor nunca responde (long-poll)
PENDURADA_HTML = pagina("Pedido pendurado", f'<ul>{lista("pend", 1, 8)}</ul>', """
let pedido = false;
addEventListener('scroll', () => { if (!pedido) { pedido = true; fetch('/api/pendurado').catch(() => {}); } });""")

# /trazer: o botão que nenhuma regra reconhece. O servidor conta os cliques dele (/api/trazer)
def trazer(prefixo, id_botao, api):
    return pagina("Trazer o resto", f'<ul id="lista">{lista(prefixo, 1, 4)}</ul>'
                  '<div><button id="tema" class="tema">Tema escuro</button></div>'  # cada botão na sua linha: tirar um não muda o texto do outro
                  f'<div><button id="{id_botao}" class="resto">Trazer o resto</button></div>', """
document.getElementById('%s').addEventListener('click', async () => {
  const j = await (await fetch('%s')).json();
  document.getElementById('lista').insertAdjacentHTML('beforeend', j.html);
  document.getElementById('%s').remove();
});""" % (id_botao, api, id_botao))


NLAYOUT = 30
LAYOUTS = pagina("Layouts", "".join(f'<a href="/layout/{n}">layout {n}</a> ' for n in range(1, NLAYOUT + 1)))
MUITOS = pagina("Muitos botões", "".join(f'<button class="b">Botão {n:02d} ' + "x" * 100 + "</button> "
                                        for n in range(50)))
LAYOUTS_VAZIO = pagina("Layouts", "".join(f'<a href="/layout/{n}">layout {n}</a> ' for n in range(1, 9)))
INICIO_IA = pagina("Início da IA", '<a href="/trazer">trazer</a> <a href="/mais">mais</a>')

# (F5) Controle sem endereço próprio só de fachada: um botão dentro de um link com endereço e um botão ligado a um
# formulário pelo atributo `form`. Nenhum dos dois pode ser clicado.
INICIO_FACHADA = pagina("Início", '<a href="/em-link">em link</a> <a href="/de-form">de form</a> '
                                  '<a href="/sem-tipo">sem tipo</a>')
EM_LINK = pagina("Botão dentro de link", f'<ul>{lista("eml", 1, 4)}</ul>'
                                         '<a href="/alvo-do-link"><span role="button">Próxima</span></a>')
DE_FORM = pagina("Botão de formulário", f'<ul>{lista("dfo", 1, 4)}</ul>'
                                        '<form id="f" action="/api/excluir"></form><button form="f">Carregar mais</button>')

# (F5) O que a exploração perdia sem avisar
INICIO_PERDAS = pagina("Início", '<a href="/fotos">fotos</a> <a href="/virtual">virtual</a> '
                                 '<a href="/tardio">tardio</a> <a href="/leva-a-404">leva a 404</a> '
                                 '<a href="/substituto">substituto</a>')
FOTOS = 6
FOTOS_HTML = pagina("Fotos", '<img id="foto" src="/img/foto-1.svg" width="10" height="10">'
                             f'<p id="legenda">Foto 1 de {FOTOS}</p><button id="prox">Próxima</button>', """
let n = 1;
document.getElementById('prox').addEventListener('click', () => {
  n++;
  document.getElementById('foto').src = '/img/foto-' + n + '.svg';
  document.getElementById('legenda').textContent = 'Foto ' + n + ' de %d';
  if (n >= %d) document.getElementById('prox').remove();
});""" % (FOTOS, FOTOS))
VIRTUAL = 20
VIRTUAL_HTML = pagina("Lista que recicla", '<ul id="lista"></ul><div style="height:4000px"></div>', """
let de = 1;
function mostrar() {
  let h = '';
  for (let n = de; n < de + 5; n++)
    h += '<li class="item" style="height:260px"><a href="/v/' + n + '">vir-' + String(n).padStart(3, '0') +
         '</a> <img src="/img/vir-' + n + '.svg" width="10" height="10"></li>';
  document.getElementById('lista').innerHTML = h;
}
mostrar();
addEventListener('scroll', () => { if (de + 5 <= %d) { de += 5; mostrar(); } });""" % VIRTUAL)
TARDIO = 9
TARDIO_HTML = pagina("Conteúdo tardio", f'<ul id="lista">{lista("tar", 1, 4)}</ul>'
                                        '<button id="mais">Carregar mais</button>', """
let lote = 1;
document.getElementById('mais').addEventListener('click', () => setTimeout(() => {
  let h = '';
  for (let n = lote * 3 + 1; n <= lote * 3 + 3; n++)
    h += '<li class="item" style="height:260px">tar-' + String(n).padStart(3, '0') + '</li>';
  document.getElementById('lista').insertAdjacentHTML('beforeend', h);
  lote++;
  if (lote * 3 >= %d) document.getElementById('mais').remove();
}, 900));""" % TARDIO)


def leva(titulo, prefixo, destino, antes=""):
    """Três itens e um botão que navega para `destino` (duas partes de texto, juntadas no JavaScript, como em navega())."""
    return pagina(titulo, f'<ul>{lista(prefixo, 1, 4)}</ul><button id="prox">Próxima</button>',
                  f"{antes}document.getElementById('prox').addEventListener('click', () => "
                  f"window.location.assign('/' + '{destino[0]}' + '{destino[1]}'));")


LEVA_A_404 = leva("Leva a 404", "l404", ("nao-", "existe"))
SUBSTITUTO = leva("Substituto solto", "sub", ("na", "v3"),
                  "document.body.appendChild(document.createTextNode('meio \\uD83D caractere'));")
HOST_TORTO = pagina("Host torto", f'<ul>{lista("tor", 1, 4)}</ul><img src="http://a..b/x.png"><img src="/logo.svg">')
INICIO_REDIR_TORTO = pagina("Início", '<a href="/redir-torto">redir torto</a> <a href="/depois">depois</a>')
CHARSET_TORTO = pagina("Charset torto", f'<ul>{lista("cha", 1, 4)}</ul><a href="/depois">depois</a>')
INICIO_EXPLODE = pagina("Início", '<a href="/explode">explode</a> <a href="/depois">depois</a>')
DEPOIS = pagina("Depois", f'<ul>{lista("dep", 1, 4)}</ul>')

# (D12) Texto que muda sozinho: sem a regra, nenhuma medida fica sem novidade e todo clique parece trazer conteúdo
RELOGIO = 9
RELOGIO_HTML = pagina("Relógio", f'<p id="hora">tique 0</p><ul id="lista">{lista("rel", 1, 4)}</ul>'
                                 '<button id="mais">Carregar mais</button>', """
let t = 0, lote = 1;
setInterval(() => { document.getElementById('hora').textContent = 'tique ' + (++t); }, 100);
document.getElementById('mais').addEventListener('click', () => {
  if (lote * 3 >= %d) return;
  let h = '';
  for (let n = lote * 3 + 1; n <= lote * 3 + 3; n++)
    h += '<li class="item" style="height:260px">rel-' + String(n).padStart(3, '0') + '</li>';
  document.getElementById('lista').insertAdjacentHTML('beforeend', h);
  lote++;
});""" % RELOGIO)

ARQUIVOS_HTML = pagina("Arquivos", '<ul id="l"></ul>', """
for (let n = 1; n <= 12; n++) {
  fetch('/f/' + n).then(r => r.text()).then(t => document.getElementById('l').insertAdjacentHTML('beforeend', '<li>' + t + '</li>'));
}""")

PAGINAS = {"/arquivos": ARQUIVOS_HTML, "/": HOME, "/trazer": trazer("res", "resto", "/api/trazer"), "/layouts": LAYOUTS, "/layouts-vazio": LAYOUTS_VAZIO, "/muitos": MUITOS,
           "/inicio-fachada": INICIO_FACHADA, "/em-link": EM_LINK, "/de-form": DE_FORM,
           "/inicio-perdas": INICIO_PERDAS, "/fotos": FOTOS_HTML, "/virtual": VIRTUAL_HTML, "/tardio": TARDIO_HTML,
           "/leva-a-404": LEVA_A_404, "/substituto": SUBSTITUTO, "/host-torto": HOST_TORTO,
           "/inicio-redir-torto": INICIO_REDIR_TORTO, "/inicio-explode": INICIO_EXPLODE, "/depois": DEPOIS,
           "/explode": DEPOIS, "/relogio": RELOGIO_HTML,
           "/inicio-ia": INICIO_IA, "/inicio-nav": INICIO_NAV, "/nav": NAV, "/nav2": NAV2, "/nav3": NAV3, "/push": PUSH_HTML,
           "/pendurada": PENDURADA_HTML, "/inicio-lento": INICIO_LENTO, "/infinito": INFINITO_HTML, "/mais": MAIS_HTML, "/proxima": PROXIMA_HTML,
           "/armadilha": ARMADILHA_HTML, "/lento": LENTO_HTML}
CSS = "body{font-family:sans-serif}li{list-style:none}"
SVG = '<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"><rect width="10" height="10"/></svg>'


class Manipulador(BaseHTTPRequestHandler):
    def log_message(self, *args):  # sem uma linha por pedido no terminal do teste
        pass

    @property
    def protocol_version(self):
        return "HTTP/1.1" if self.server.ignora_close else "HTTP/1.0"

    def parse_request(self):
        ok = super().parse_request()
        if self.server.ignora_close:
            self.close_connection = False  # mesmo com "Connection: close" no pedido
        return ok

    def responder(self, corpo, tipo, status=200):
        dados = corpo.encode("utf-8") if isinstance(corpo, str) else corpo
        self.send_response(status)
        if tipo:  # None: a resposta vai sem Content-Type
            self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(len(dados)))
        self.end_headers()
        self.wfile.write(dados)

    def do_GET(self):
        u = urlsplit(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        s = self.server
        if s.barra_firefox and "Firefox" in self.headers.get("User-Agent", ""):
            return self.responder("barrado", "text/plain", 403)
        if u.path == "/proibidos":
            return self.responder(proibidos(s.alvo), "text/html; charset=utf-8")
        if u.path == "/externos":
            return self.responder(externos(s.alvo), "text/html; charset=utf-8")
        if u.path == "/redir-proibido":
            self.send_response(302)
            self.send_header("Location", f"{s.alvo}/redirecionado")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if u.path == "/sem-tipo":  # (F5) a página /nav (botão que navega), sem Content-Type na resposta
            return self.responder(NAV, None)
        if u.path == "/alvo-do-link":  # (F5) só chega aqui quem segue o link de /em-link
            with s.trava:
                s.alvo_do_link += 1
            return self.responder(pagina("Alvo do link", "<p>alvo</p>"), "text/html; charset=utf-8")
        if u.path == "/redir-torto":  # (F5) redirecionamento para um endereço que nem o urlsplit aceita
            self.send_response(302)
            self.send_header("Location", "http://[")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if u.path == "/charset-torto":  # (F5) codificação que o Python não conhece
            return self.responder(CHARSET_TORTO, "text/html; charset=utf8mb4")
        if u.path.startswith("/img/"):  # (F5) as imagens de /fotos e de /virtual
            return self.responder(SVG, "image/svg+xml")
        if u.path.startswith("/v/"):  # (F5) a página de cada item de /virtual
            return self.responder(pagina(f"Item {u.path.rsplit('/', 1)[1]}", "<p>item da lista que recicla</p>"),
                                  "text/html; charset=utf-8")
        if u.path.startswith("/f/"):
            return self.responder(f"conteudo-{int(u.path.rsplit('/', 1)[1]):02d}", "text/plain")
        if u.path in PAGINAS:
            return self.responder(PAGINAS[u.path], "text/html; charset=utf-8")
        if u.path == "/estilo.css":
            return self.responder(CSS, "text/css")
        if u.path == "/logo.svg":
            return self.responder(SVG, "image/svg+xml")
        if u.path == "/api/excluir":
            with s.trava:
                s.cliques_armadilha += 1
            return self.responder("{}", "application/json")
        if u.path.startswith("/layout/"):  # o mesmo layout, o id do botão muda a cada página (como em blog)
            n = int(u.path.rsplit("/", 1)[1])
            return self.responder(trazer(f"l{n:02d}", f"btn-{n}", f"/api/layout?n={n}"), "text/html; charset=utf-8")
        if u.path == "/api/trazer":
            with s.trava:
                s.cliques_trazer += 1
            return self.responder(json.dumps({"html": lista("res", 4, 7)}), "application/json")
        if u.path == "/api/layout":
            n = int(q["n"])
            return self.responder(json.dumps({"html": "" if n in s.layouts_vazios else lista(f"l{n:02d}", 4, 7)}),
                                  "application/json")
        if u.path.startswith("/api/"):
            if u.path == "/api/pendurado":
                s.encerrar.wait()  # nunca responde (até o servidor parar)
                return
            time.sleep(s.atraso)  # um servidor de verdade demora (pelo Tor, segundos): a página tem que esperar
            lote, pg = int(q.get("lote", 1)), int(q.get("pg", 1))
            html = {"/api/infinito": lambda: lista("inf", (lote - 1) * POR_LOTE + 1, lote * POR_LOTE + 1),
                    "/api/lento": lambda: lista("len", (lote - 1) * POR_LOTE + 1, lote * POR_LOTE + 1),
                    "/api/mais": lambda: lista("mais", (lote - 1) * POR_CLIQUE + 1, lote * POR_CLIQUE + 1),
                    "/api/armadilha": lambda: lista("arm", (lote - 1) * POR_CLIQUE + 1, lote * POR_CLIQUE + 1),
                    "/api/push": lambda: lista("push", (pg - 1) * POR_PAGINA + 1, pg * POR_PAGINA + 1),
                    "/api/proxima": lambda: lista("prox", (pg - 1) * POR_PAGINA + 1, pg * POR_PAGINA + 1)
                    }.get(u.path)
            if html:
                return self.responder(json.dumps({"html": html()}), "application/json")
        self.responder("não existe", "text/plain", 404)


class SiteProva(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, atraso=0.1, host="127.0.0.1", ignora_close=False):
        super().__init__((host, 0), Manipulador)  # porta 0: o sistema escolhe uma livre
        self.host = host
        self.ignora_close = ignora_close
        self.alvo = None  # endereço do servidor que /proibidos, /redir-proibido e /externos apontam (um Contador)
        self.barra_firefox = False  # 403 para quem se diz Firefox (o do baixar_site.py): cai no curl_cffi
        self.atraso = atraso  # segundos que cada resposta de /api/ demora
        self.encerrar = threading.Event()  # solta os pedidos que nunca são respondidos
        self.cliques_armadilha = 0
        self.layouts_vazios = set()  # /layout/N cujo clique não traz item nenhum
        self.cliques_trazer = 0  # cliques em "Trazer o resto" de /trazer
        self.alvo_do_link = 0  # pedidos a /alvo-do-link, o endereço do link em volta do botão de /em-link
        self.trava = threading.Lock()

    @property
    def url(self):
        return f"http://{self.host}:{self.server_address[1]}"

    def __enter__(self):
        threading.Thread(target=self.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *_):
        self.encerrar.set()
        self.shutdown()
        self.server_close()


class ContadorDePedidos(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        with self.server.trava:
            self.server.pedidos.append(self.path)
        dados = b"ok"
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", str(len(dados)))
        self.end_headers()
        self.wfile.write(dados)

    do_HEAD = do_POST = do_GET


class Contador(SiteProva):
    """Outro servidor local que só conta os pedidos que recebe (`pedidos`): o alvo que a ferramenta não pode tocar."""

    def __init__(self, host="127.0.0.2"):
        ThreadingHTTPServer.__init__(self, (host, 0), ContadorDePedidos)
        self.host = host
        self.pedidos = []  # caminho de cada pedido recebido
        self.conexoes = 0  # conexões TCP aceitas (um preconnect abre conexão sem pedir nada)
        self.trava = threading.Lock()
        self.encerrar = threading.Event()

    def verify_request(self, request, client_address):
        with self.trava:
            self.conexoes += 1
        return True


def itens(prefixo, total):
    return [item(prefixo, n) for n in range(1, total + 1)]


if __name__ == "__main__":
    with SiteProva() as site:
        print(f"site de prova em {site.url} (Ctrl+C para parar)", flush=True)
        try:
            threading.Event().wait()
        except KeyboardInterrupt:
            pass
