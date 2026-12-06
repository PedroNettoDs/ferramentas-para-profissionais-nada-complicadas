"""Ollama falso para os testes: um servidor em 127.0.0.1 (porta que o sistema escolher) que fala o
/api/generate e não usa GPU. Conta as chamadas, guarda os pedidos e responde pelo `responder`.

    with OllamaFalso() as ollama:
        ollama.url          # vale para a variável EXPLORAR_OLLAMA_URL do baixar_site.py
        ollama.pedidos      # corpos (dict) das perguntas recebidas
        ollama.descargas    # corpos dos pedidos de descarregar o modelo (keep_alive 0, sem prompt)
        ollama.consultas    # quantas vezes o /api/ps (modelos na memória) foi consultado

`OllamaFalso(carregados=[...])`: os nomes que o /api/ps devolve como já carregados (padrão: nenhum); `None` faz o
/api/ps responder 404.

`responder(pedido, controles)` devolve o texto do campo "response": os `controles` são os dicts do JSON do
prompt, um por linha depois de "Controles:". O padrão aponta o controle "Trazer o resto" e, sem ele, "nenhum".
"""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def controles_do_prompt(prompt):
    depois = prompt.split("Controles:\n", 1)[1]
    return [json.loads(linha) for linha in depois.splitlines() if linha.startswith("{")]


def apontar_trazer_o_resto(pedido, controles):
    for c in controles:
        if "trazer o resto" in c["texto"].lower():
            return json.dumps({"indice": c["indice"], "tipo": "carregar_mais"})
    return json.dumps({"indice": None, "tipo": "nenhum"})


class Manipulador(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        s = self.server
        if self.path != "/api/ps" or s.carregados is None:
            return self.send_error(404)
        with s.trava:
            s.consultas += 1
        dados = json.dumps({"models": [{"name": n, "model": n} for n in s.carregados]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(dados)))
        self.end_headers()
        self.wfile.write(dados)

    def do_POST(self):
        corpo = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
        s = self.server
        if corpo.get("keep_alive") == 0 and "prompt" not in corpo:
            with s.trava:
                s.descargas.append(corpo)
            resposta = {"model": corpo.get("model"), "response": "", "done": True}
        else:
            with s.trava:
                s.pedidos.append(corpo)
            try:  # fora da trava: um responder lento não segura o pedido de descarga
                texto = s.responder(corpo, controles_do_prompt(corpo["prompt"]))
            except Exception as e:  # erro do teste: aparece na resposta e não some no silêncio
                texto = f"erro do Ollama falso: {e}"
            resposta = {"model": corpo.get("model"), "response": texto, "done": True}
        dados = json.dumps(resposta).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(dados)))
        self.end_headers()
        try:
            self.wfile.write(dados)
        except (BrokenPipeError, ConnectionResetError):  # o cliente deu Ctrl+C no meio da resposta
            pass


class OllamaFalso(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, responder=apontar_trazer_o_resto, carregados=()):
        super().__init__(("127.0.0.1", 0), Manipulador)
        self.responder = responder
        self.carregados = carregados
        self.pedidos, self.descargas, self.consultas = [], [], 0
        self.trava = threading.Lock()

    @property
    def url(self):
        return f"http://127.0.0.1:{self.server_address[1]}"

    @property
    def chamadas(self):
        return len(self.pedidos)

    def __enter__(self):
        threading.Thread(target=self.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *_):
        self.shutdown()
        self.server_close()
