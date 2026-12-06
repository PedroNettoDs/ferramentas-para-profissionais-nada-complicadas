#!/usr/bin/env python3
"""Transcreve o texto de uma imagem e descreve o que ela mostra, com modelos locais.

Uso:
    python3 analisar_imagem.py IMAGEM
    python3 analisar_imagem.py IMAGEM --contexto "o que quero saber da imagem"
    python3 analisar_imagem.py IMAGEM --json resultado.json

Passos:
    1. O modelo de visão (gemma4:12b, no Ollama) olha a imagem e diz se ela é um
       documento (página impressa ou digitalizada, print de tela) ou uma foto.
    2. Documento: o texto sai do tesseract (OCR), que copia letra por letra e
       não inventa. Foto: o próprio modelo de visão transcreve o que estiver
       escrito (cartaz, placa, roupa) e descreve a cena e as pessoas.
    3. O modelo confere a extração contra a imagem e o contexto: diz se o
       caminho escolhido no passo 1 foi o certo e se o texto está fiel.
    4. No terminal, abre a imagem no visualizador, mostra a transcrição e a
       descrição e pergunta se estão corretas. A resposta (e, se não, onde está
       o erro) vai para analise/exemplos_imagem/exemplos.jsonl, junto com o
       veredito do passo 3. São os exemplos conferidos por gente, para treinar
       depois quem escolhe o caminho.

Fora do terminal (chamado por outro programa) o passo 4 não acontece e nada é
gravado. O --json grava o resultado inteiro num arquivo, para outro programa ler.

O modelo de visão pode errar ou inventar texto, mais ainda em letra miúda: o
passo 3 e a conferência no terminal existem por isso. Ele descreve a pessoa, não
diz quem ela é. Aceita JPEG, PNG e WebP.

Só biblioteca padrão. Requer: Ollama rodando local (localhost:11434) com o
gemma4:12b, e o tesseract com português
(sudo apt install tesseract-ocr tesseract-ocr-por). Sem o português instalado,
o documento também vai para o modelo de visão. Com o ffmpeg instalado, o print
de tela é ampliado antes do OCR, que assim lê melhor a letra miúda.
"""
import argparse
import base64
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

OLLAMA_URL = "http://localhost:11434/api/generate"
MODELO = "gemma4:12b"
NUM_CTX = 8192            # imagem + transcrição longa não cabem no padrão do Ollama
LARGURA_OCR = 2000        # px: imagem mais estreita que isto é ampliada 2x antes do OCR
EXEMPLOS = Path(__file__).resolve().parent / "exemplos_imagem" / "exemplos.jsonl"
SIM = {"s", "sim", "y", "yes"}
NAO = {"n", "nao", "não", "no"}

PROMPT_OLHAR = """Em "descricao", diga em uma ou duas frases o que a imagem mostra. Depois classifique em "tipo":
- documento: quase toda a imagem é texto para ler. Página impressa ou digitalizada, print de tela, conversa de \
aplicativo, recibo, formulário, slide, tabela.
- foto: qualquer outra imagem. Cena, pessoa, objeto, lugar, paisagem, desenho ou ilustração, mesmo que apareça \
algo escrito nela (cartaz, placa, camiseta, embalagem). Imagem sem texto nenhum é sempre foto."""

PROMPT_FOTO = """Olhe a imagem com atenção.{contexto}
- transcricao: copie todo texto legível que aparece na imagem (cartazes, placas, roupas, telas), exatamente como \
está escrito, um trecho por linha. Não corrija, não traduza e não complete o que não dá para ler: escreva \
[ilegível] no lugar. Sem texto nenhum na imagem: deixe vazio.
- descricao: descreva o que a imagem mostra. As pessoas (aparência, roupa, postura, expressão, o que estão \
fazendo), os objetos, o lugar, e onde e como o texto aparece. Descreva só o que se vê. Não diga quem a pessoa é, \
a não ser que o nome esteja escrito na imagem."""

PROMPT_CONFERIR = """Você confere o trabalho de outro programa sobre esta imagem.{contexto}
A imagem foi classificada como "{tipo}" e por isso o texto foi extraído com: {metodo}.

Transcrição extraída:
<<<
{transcricao}
>>>

Descrição extraída:
<<<
{descricao}
>>>

Compare com a imagem e responda:
- rota_certa: o caminho usado foi o adequado? OCR serve só para documento e print de tela, em que quase toda a \
imagem é texto. Cena, pessoa, objeto, paisagem ou desenho com algo escrito (cartaz, placa, roupa) é caso do modelo \
de visão. Erro de leitura no texto não torna o caminho errado.
- fiel: a transcrição e a descrição correspondem ao que a imagem mostra, sem texto inventado, trocado ou faltando \
de forma relevante?
- problema: se algo estiver errado, diga o quê e onde, em uma frase. Tudo certo: deixe vazio."""

ESQUEMA_OLHAR = {"type": "object", "required": ["descricao", "tipo"],   # descreve antes de classificar
                 "properties": {"descricao": {"type": "string"},
                                "tipo": {"type": "string", "enum": ["documento", "foto"]}}}
ESQUEMA_FOTO = {"type": "object", "required": ["transcricao", "descricao"],
                "properties": {"transcricao": {"type": "string"}, "descricao": {"type": "string"}}}
ESQUEMA_CONFERIR = {"type": "object", "required": ["rota_certa", "fiel", "problema"],
                    "properties": {"rota_certa": {"type": "boolean"}, "fiel": {"type": "boolean"},
                                   "problema": {"type": "string"}}}


def perguntar(prompt, imagem_b64, esquema, num_ctx, saida_max):
    """Uma pergunta ao modelo de visão sobre a imagem; a resposta vem no formato de `esquema`."""
    corpo = json.dumps({"model": MODELO, "prompt": prompt, "images": [imagem_b64], "stream": False, "think": False,
                        "format": esquema,
                        "options": {"temperature": 0, "num_ctx": num_ctx, "num_predict": saida_max}}).encode()
    req = urllib.request.Request(OLLAMA_URL, data=corpo, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=600) as resp:
        return json.loads(json.load(resp)["response"])


def tem_portugues():
    """O tesseract está instalado com o português?"""
    if not shutil.which("tesseract"):
        return False
    linguas = subprocess.run(["tesseract", "--list-langs"], capture_output=True, text=True).stdout.split()
    return "por" in linguas


def ocr(imagem):
    """Texto da imagem pelo tesseract. Imagem estreita (print de tela) é ampliada 2x antes, com o ffmpeg: a letra
    miúda de uma interface fica abaixo do tamanho que o tesseract lê bem ("FPS: 15" saía "rs: 15 E")."""
    with tempfile.TemporaryDirectory() as tmp:
        ampliada = Path(tmp) / "ampliada.png"
        if shutil.which("ffmpeg") and subprocess.run(
                ["ffmpeg", "-loglevel", "error", "-y", "-i", str(imagem), "-frames:v", "1",
                 "-vf", f"scale='if(lt(iw,{LARGURA_OCR}),iw*2,iw)':-2:flags=lanczos", str(ampliada)],
                capture_output=True).returncode == 0:
            imagem = ampliada
        r = subprocess.run(["tesseract", str(imagem), "stdout", "-l", "por+eng"], capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"o tesseract falhou: {r.stderr.strip()[:300]}")
    return "\n".join(linha.rstrip() for linha in r.stdout.splitlines()).strip()


def analisar(imagem, contexto="", num_ctx=NUM_CTX):
    """Passos 1 a 3. Devolve {imagem, tipo, metodo, transcricao, descricao, conferencia, aviso}."""
    b64 = base64.b64encode(imagem.read_bytes()).decode("ascii")
    ctx = f"\nContexto dado por quem enviou a imagem: {contexto}" if contexto else ""
    olhar = perguntar(PROMPT_OLHAR, b64, ESQUEMA_OLHAR, num_ctx, 300)
    tipo, descricao, aviso = olhar["tipo"], olhar["descricao"].strip(), ""
    if tipo == "documento" and tem_portugues():
        metodo, transcricao = "OCR (tesseract)", ocr(imagem)
    else:
        if tipo == "documento":
            aviso = ("tesseract sem português: o documento foi lido pelo modelo de visão. "
                     "Instale com: sudo apt install tesseract-ocr tesseract-ocr-por")
        foto = perguntar(PROMPT_FOTO.format(contexto=ctx), b64, ESQUEMA_FOTO, num_ctx, 3000)
        metodo, transcricao, descricao = f"modelo de visão ({MODELO})", foto["transcricao"].strip(), foto["descricao"].strip()
    conferencia = perguntar(PROMPT_CONFERIR.format(contexto=ctx, tipo=tipo, metodo=metodo,
                                                   transcricao=transcricao or "(nenhum texto)", descricao=descricao),
                            b64, ESQUEMA_CONFERIR, num_ctx, 300)
    return {"imagem": str(imagem), "tipo": tipo, "metodo": metodo, "transcricao": transcricao, "descricao": descricao,
            "conferencia": conferencia, "aviso": aviso}


def mostrar(r):
    print(f"Imagem: {r['imagem']}")
    print(f"Tipo: {r['tipo']}, lida com {r['metodo']}")
    if r["aviso"]:
        print(f"Aviso: {r['aviso']}")
    print(f"\nTranscrição:\n{r['transcricao'] or '(nenhum texto na imagem)'}")
    print(f"\nDescrição:\n{r['descricao']}")
    c = r["conferencia"]
    if c["rota_certa"] and c["fiel"]:
        print("\nConferência do modelo: caminho certo e extração fiel.")
    else:
        print(f"\nConferência do modelo: {'caminho certo' if c['rota_certa'] else 'CAMINHO ERRADO'}, "
              f"{'extração fiel' if c['fiel'] else 'EXTRAÇÃO NÃO FIEL'}. {c['problema']}")


def conferir_com_gente(imagem, r, contexto):
    """Passo 4: abre a imagem, pergunta se a extração está correta e grava o exemplo conferido."""
    if shutil.which("xdg-open"):
        subprocess.Popen(["xdg-open", str(imagem)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)
    try:
        resposta = ""
        while resposta not in SIM | NAO:
            resposta = input("\nO contexto extraído está correto? [s/n] ").strip().lower()
        correto = resposta in SIM
        erro = "" if correto else input("Onde está o erro? ").strip()
    except (EOFError, KeyboardInterrupt):
        print("\nSem resposta: nada foi anotado.")
        return
    exemplo = {"quando": datetime.now().isoformat(timespec="seconds"),
               "sha256": hashlib.sha256(imagem.read_bytes()).hexdigest(), "contexto": contexto,
               **r, "humano": {"correto": correto, "erro": erro}}
    EXEMPLOS.parent.mkdir(exist_ok=True)
    with EXEMPLOS.open("a", encoding="utf-8") as f:
        f.write(json.dumps(exemplo, ensure_ascii=False) + "\n")
    print(f"Anotado como exemplo {'correto' if correto else 'com erro'} em {EXEMPLOS}")


def main():
    p = argparse.ArgumentParser(description="Transcreve e descreve uma imagem com modelos locais")
    p.add_argument("imagem", type=Path, help="arquivo JPEG ou PNG")
    p.add_argument("--contexto", default="", help="o que se quer saber da imagem, ou o que veio escrito com ela")
    p.add_argument("--json", type=Path, metavar="ARQUIVO", help="grava o resultado inteiro neste arquivo")
    p.add_argument("--num-ctx", type=int, default=NUM_CTX,
                   help=f"contexto do modelo (padrão {NUM_CTX}); igual ao de quem já usa o modelo evita recarregá-lo")
    args = p.parse_args()
    imagem = args.imagem.expanduser().resolve()
    if not imagem.is_file():
        sys.exit(f"Imagem não encontrada: {imagem}")
    try:
        r = analisar(imagem, args.contexto.strip(), args.num_ctx)
    except urllib.error.URLError as e:
        sys.exit(f"O Ollama não respondeu em {OLLAMA_URL} com o {MODELO}: {e}")
    except (ValueError, KeyError, RuntimeError) as e:
        sys.exit(f"A análise falhou: {e}")
    mostrar(r)
    if args.json:
        args.json.write_text(json.dumps(r, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if sys.stdin.isatty() and sys.stdout.isatty():
        conferir_com_gente(imagem, r, args.contexto.strip())


if __name__ == "__main__":
    main()
