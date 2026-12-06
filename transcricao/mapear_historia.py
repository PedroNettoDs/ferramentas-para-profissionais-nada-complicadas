#!/usr/bin/env python3
"""Mapeia a história contada numa pasta de transcrições, com modelos locais do Ollama.

Uso:
    python3 mapear_historia.py PASTA
    python3 mapear_historia.py PASTA --saida OUTRA_PASTA
    python3 mapear_historia.py PASTA --modelo-notas gemma4:e4b --modelo-sintese gemma4:12b

Entram os .txt que estão direto na PASTA (menos os ocultos), em ordem de
nome: com a data no começo do nome, como grava o baixar_tiktok.py, a ordem é
a cronológica. Se houver um .description com o mesmo nome, ele entra junto.

Tudo de uma vez não cabe no contexto de um modelo local, então são duas etapas:
    1. Notas: os vídeos são numerados (#1, #2...) e lidos em lotes. De cada
       lote um modelo leve tira acontecimentos, personagens, termos e temas,
       citando o número do vídeo.
    2. Mapa: um modelo maior junta as notas em resumo, linha do tempo,
       personagens, temas e pontas soltas. Se as notas somadas também não
       couberem no contexto, antes elas são condensadas em grupos.

Saída (padrão: PASTA/mapa-da-historia/):
    mapa-da-historia.md   o mapa, com o índice "número → vídeo" no final
    notas/                as notas de cada lote e os resumos dos grupos

Nota já tirada é pulada: rodar de novo continua de onde parou. Não pergunta
nada, então pode ser chamado por outro programa. Demora: 514 vídeos curtos
levaram 22 minutos numa RTX 3060. Quem chamar com limite de tempo deve dar
30 minutos; se for cortado antes, basta rodar de novo.

O mapa sai de um modelo local, que pode ligar coisas que os vídeos não ligam:
confira pelo número citado. Feito para vídeos curtos.

Só biblioteca padrão. Requer: Ollama rodando local (localhost:11434).
"""
import argparse
import hashlib
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

OLLAMA_URL = "http://localhost:11434/api/generate"
NUM_CTX = 32768           # tokens de contexto pedidos ao Ollama nas duas etapas
LOTE_CHARS = 24000        # texto por lote (uns 6 mil tokens)
NOTAS_MAX_CHARS = 80000   # mais que isso e as notas não cabem inteiras no NUM_CTX da etapa do mapa

PROMPT_NOTAS = """Você vai ler transcrições de vídeos curtos de um mesmo perfil, em ordem cronológica. \
Juntos, os vídeos contam uma história. Este é o lote {i} de {total}.

Cada vídeo começa com "### #número — nome do arquivo" (o nome traz a data e o título), seguido da descrição \
publicada, quando há, e da fala transcrita.

{texto}

Escreva em português as notas deste lote, em Markdown, com estas seções:

**Acontecimentos**: o que acontece ou é contado, na ordem dos vídeos. Um item por acontecimento, com a data.
**Personagens**: quem aparece ou é citado e o que o texto diz de cada um.
**Lugares, objetos e termos que se repetem**: com o sentido que o texto dá a eles.
**Temas e tom**
**Pistas e perguntas em aberto**
**Sem conteúdo narrativo**: só os números dos vídeos que são música, frase solta ou erro de transcrição.

Regras:
- Use só o que está no texto. Não invente ligação que os vídeos não fazem.
- Todo item termina com o número do vídeo de onde saiu, assim: (#12) ou (#12, #15).
- Cite as falas marcantes entre aspas, no idioma original.
- A transcrição é automática e pode ter palavra errada: na dúvida, diga que o trecho é incerto.
- Sem introdução nem fecho: comece direto pela primeira seção."""

# as duas etapas seguintes recebem as notas em trechos, cada um com o título que trecho() escreve
TRECHOS = """em trechos consecutivos e em ordem cronológica. O título de cada trecho diz o intervalo de vídeos e \
o nome do primeiro e do último (o nome traz a data). Os números entre parênteses, como (#12), dizem de qual vídeo \
saiu cada item."""

PROMPT_CONDENSAR = """Abaixo estão notas tiradas das transcrições de vídeos curtos de um mesmo perfil, """ + TRECHOS + """

{notas}

Junte essas notas numa só, em português, com as mesmas seções, em no máximo metade do tamanho.

Regras:
- Mantenha os acontecimentos em ordem, juntando os parecidos num item só. Não divida em fases numeradas.
- Mantenha os nomes, os termos que se repetem, as falas citadas mais importantes e o número do vídeo em cada item.
- Não acrescente nada que não esteja nas notas.
- Sem introdução, sem fecho e sem título de trecho: comece direto pela primeira seção."""

PROMPT_MAPA = """Abaixo estão notas tiradas das transcrições de {total} vídeos curtos de um mesmo perfil, """ + TRECHOS + """

{notas}

Com base só nessas notas, escreva em português o mapa da história contada pelos vídeos, em Markdown, com \
estas seções:

# Mapa da história
## Resumo
Um ou dois parágrafos: que história é essa e como ela é contada.
## Linha do tempo
Os arcos ou fases da história em ordem, do primeiro vídeo ao último, sem pular nenhum trecho. Os trechos são \
cortes por tamanho, não fases: divida conforme o que muda na história. Cada fase em um parágrafo, com o intervalo \
de vídeos (#de a #até), as datas, o que acontece e o que muda, citando os vídeos que marcam a fase.
## Personagens
Quem são, o que querem e como mudam ao longo da história.
## Lugares, objetos e termos
O que se repete e o que significa.
## Temas
## Pontas soltas
Perguntas que a história deixa em aberto e contradições entre vídeos.

Regras:
- Mantenha os números dos vídeos em cada afirmação, como nas notas.
- É um mapa, não a lista de todos os vídeos: junte o que se repete e cite os vídeos que marcam cada virada.
- Não invente fato nem ligação que as notas não trazem. O que for leitura sua, comece com "Interpretação:".
- Sem introdução nem fecho: comece direto pelo título."""


def bloco(numero, txt):
    """Texto de um vídeo para o modelo: cabeçalho numerado, descrição (se houver) e fala."""
    partes = [f"### #{numero} — {txt.stem}"]
    descricao = txt.with_suffix(".description")
    if descricao.is_file():
        d = descricao.read_text(encoding="utf-8", errors="ignore").strip()
        if d and d not in txt.stem:   # o título do arquivo costuma ser a própria descrição
            partes.append(f"Descrição: {d}")
    fala = txt.read_text(encoding="utf-8", errors="ignore").strip()
    partes.append(f"Fala:\n{fala}" if fala else "(sem fala transcrita)")
    return "\n".join(partes)


def trecho(txts, primeiro, ultimo, texto):
    """Nota com o intervalo de vídeos que ela cobre. Quem diz de quando é cada trecho é o script, não o modelo."""
    return (f'## Vídeos #{primeiro} a #{ultimo}: de "{txts[primeiro - 1].stem}" a "{txts[ultimo - 1].stem}"'
            f"\n\n{texto}")


def dividir_em_lotes(itens, limite, tamanho=len):
    lotes, atual, soma = [], [], 0
    for item in itens:
        if atual and soma + tamanho(item) > limite:
            lotes.append(atual)
            atual, soma = [], 0
        atual.append(item)
        soma += tamanho(item)
    lotes.append(atual)
    return lotes


def perguntar_ollama(modelo, prompt):
    body = json.dumps({"model": modelo, "prompt": prompt, "stream": False, "think": False,
                       "options": {"num_ctx": NUM_CTX, "temperature": 0.2}}).encode()
    req = urllib.request.Request(OLLAMA_URL, data=body, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=1800) as resp:
        resposta = json.loads(resp.read())["response"].strip()
    if not resposta:   # contexto cheio costuma dar nisso; nota vazia não pode ser salva como pronta
        sys.exit(f"O modelo {modelo} devolveu resposta vazia.")
    return resposta


def pedir(pasta, nome, modelo, prompt):
    """Resposta do modelo guardada em arquivo: o que já foi feito não é pedido de novo."""
    # a marca muda se mudar o texto, o modelo ou o pedido: resposta velha não é reaproveitada por engano
    marca = hashlib.sha1((modelo + prompt).encode()).hexdigest()[:8]
    arquivo = pasta / f"{nome}-{marca}.md"
    if arquivo.exists():
        print(f"{nome}: já feito, pulando.")
    else:
        print(f"{nome}: pedindo ao {modelo}...")
        arquivo.write_text(perguntar_ollama(modelo, prompt) + "\n", encoding="utf-8")
    return arquivo.read_text(encoding="utf-8").strip()


def main():
    p = argparse.ArgumentParser(description="Mapear a história contada numa pasta de transcrições")
    p.add_argument("pasta", help="pasta com os .txt das transcrições")
    p.add_argument("--saida", help="pasta de saída (padrão: PASTA/mapa-da-historia)")
    p.add_argument("--modelo-notas", default="gemma4:12b",
                   help="modelo Ollama que lê os lotes (padrão: gemma4:12b)")
    p.add_argument("--modelo-sintese", default="qwen3.6:35b-a3b",
                   help="modelo Ollama que monta o mapa (padrão: qwen3.6:35b-a3b)")
    args = p.parse_args()
    sys.stdout.reconfigure(line_buffering=True)   # chamado por outro programa, o andamento sai na hora

    pasta = Path(args.pasta).expanduser().resolve()
    if not pasta.is_dir():
        sys.exit(f"Pasta não encontrada: {pasta}")
    # sem os ocultos: o baixar_tiktok.py guarda na mesma pasta um .baixados.txt que não é transcrição
    txts = sorted(t for t in pasta.glob("*.txt") if not t.name.startswith("."))
    if not txts:
        sys.exit(f"Nenhum .txt em {pasta}")
    saida = Path(args.saida).expanduser().resolve() if args.saida else pasta / "mapa-da-historia"
    pasta_notas = saida / "notas"
    pasta_notas.mkdir(parents=True, exist_ok=True)

    lotes = dividir_em_lotes([bloco(n, t) for n, t in enumerate(txts, start=1)], LOTE_CHARS)
    print(f"{len(txts)} transcrições em {len(lotes)} lote(s). Saída: {saida}")
    notas, primeiro = [], 1   # (primeiro vídeo, último vídeo, texto da nota)
    for i, lote in enumerate(lotes, start=1):
        texto = pedir(pasta_notas, f"lote-{i:02d}-de-{len(lotes):02d}", args.modelo_notas,
                      PROMPT_NOTAS.format(i=i, total=len(lotes), texto="\n\n".join(lote)))
        notas.append((primeiro, primeiro + len(lote) - 1, texto))
        primeiro += len(lote)

    rodada, tamanho = 0, sum(len(n[2]) for n in notas)
    while tamanho > NOTAS_MAX_CHARS:   # não cabem no contexto do modelo do mapa: condensa em grupos
        rodada += 1
        # grupos pequenos: juntar poucas notas de cada vez perde menos detalhe e deixa mais trechos datados
        grupos = dividir_em_lotes(notas, NOTAS_MAX_CHARS // 4, tamanho=lambda n: len(n[2]))
        print(f"Notas com {tamanho} caracteres: condensando em {len(grupos)} grupo(s).")
        notas = [(g[0][0], g[-1][1],
                  pedir(pasta_notas, f"resumo-{rodada}-{j:02d}-de-{len(grupos):02d}", args.modelo_notas,
                        PROMPT_CONDENSAR.format(notas="\n\n".join(trecho(txts, *n) for n in g))))
                 for j, g in enumerate(grupos, start=1)]
        anterior, tamanho = tamanho, sum(len(n[2]) for n in notas)
        if tamanho >= anterior:
            sys.exit(f"As notas não diminuíram ao condensar. Elas estão em {pasta_notas}.")

    print(f"Montando o mapa ({args.modelo_sintese}). Pode demorar...")
    mapa = perguntar_ollama(args.modelo_sintese, PROMPT_MAPA.format(
        total=len(txts), notas="\n\n".join(trecho(txts, *n) for n in notas)))
    indice = "\n".join(f"- #{n} — {t.stem}" for n, t in enumerate(txts, start=1))
    destino = saida / "mapa-da-historia.md"
    destino.write_text(f"{mapa}\n\n## Índice dos vídeos\n\n{indice}\n", encoding="utf-8")
    print(f"Mapa salvo em: {destino}")


if __name__ == "__main__":
    try:
        main()
    except urllib.error.URLError as e:
        sys.exit(f"Ollama falhou ({e}). Ele está rodando e o modelo está instalado? "
                 "As notas já tiradas ficaram salvas: rode de novo para continuar.")
    except KeyboardInterrupt:
        sys.exit("\nInterrompido. Rode de novo para continuar de onde parou.")
