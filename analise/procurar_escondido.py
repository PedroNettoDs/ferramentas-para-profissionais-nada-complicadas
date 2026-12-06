#!/usr/bin/env python3
"""Procura conteúdo escondido no código de um site salvo, sem executar nada e sem acessar a internet.

Uso:
    python3 procurar_escondido.py PASTA

PASTA é a que o download/baixar_site.py cria (paginas/, arquivos/, indice.tsv),
mas serve qualquer pasta com HTML, scripts e imagens. Lê tudo, subpastas
também, e lista o que não aparece para quem só olha a página:
    - comentários deixados no HTML
    - texto em elementos escondidos (hidden, display:none, fonte zero...),
      campos ocultos de formulário, alt e title
    - trechos codificados (base64, hexadecimal, binário, %XX, \\xXX) que viram
      texto legível
    - caracteres invisíveis no meio do texto das páginas
    - o que os scripts escritos na própria página mandam para o console ou
      decodificam (console.log, alert, atob, eval, fromCharCode)
    - links para fora e endereços do próprio site citados e não salvos
    - arquivos cujo conteúdo não bate com a extensão, dados depois do fim de
      uma imagem e texto guardado dentro dela
Mostra também o texto visível de cada página, para comparar.

O relatório fica em PASTA/escondidos.md. "Nada encontrado" quer dizer só que
estas buscas não acharam: esteganografia nos pixels, por exemplo, não é vista.
Dos metadados de foto (EXIF, XMP) diz apenas se existem, sem ler.

Só biblioteca padrão.
"""
import argparse
import base64
import binascii
import re
import sys
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote_to_bytes, urlsplit

RELATORIO = "escondidos.md"
MAX_ITENS = 25      # itens mostrados por seção; o resto vira "(+N)"
MAX_TRECHO = 220    # caracteres mostrados de cada achado
SEM_FECHO = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
ESTILO_ESCONDE = re.compile(r"display:\s*none|visibility:\s*hidden|opacity:\s*0(?![.\d])|font-size:\s*0(?![.\d])"
                            r"|color:\s*transparent|text-indent:\s*-\d{3,}|(?:left|top):\s*-\d{4,}", re.I)
INVISIVEIS = "​‌‍⁠﻿‪‫‬‭‮⁦⁧⁨⁩"
CHAMADAS = re.compile(r"\b(?:console\.\w+|alert|prompt|atob|eval|unescape|String\.fromCharCode)\s*\([^;]{0,160}")
CODIFICADOS = (   # nome, expressão, como virar bytes
    ("base64", re.compile(r"(?<![A-Za-z0-9+/=])[A-Za-z0-9+/]{24,}={0,2}(?![A-Za-z0-9+/=])"),
     lambda s: base64.b64decode(s + "=" * (-len(s) % 4), validate=True)),
    ("hexadecimal", re.compile(r"(?<![0-9A-Za-z])(?:[0-9a-fA-F]{2}){12,}(?![0-9A-Za-z])"), bytes.fromhex),
    ("binário", re.compile(r"(?<![01])(?:[01]{8} ?){6,}(?![01])"),
     lambda s: int(s.replace(" ", ""), 2).to_bytes(len(s.replace(" ", "")) // 8, "big")),
    ("%XX", re.compile(r"(?:%[0-9A-Fa-f]{2}){6,}"), unquote_to_bytes),
    ("\\xXX", re.compile(r"(?:\\x[0-9A-Fa-f]{2}){6,}"), lambda s: bytes.fromhex(s.replace("\\x", ""))),
)
# começo do arquivo → extensões em que esse conteúdo é o esperado
ASSINATURAS = {b"\xff\xd8\xff": (".jpg", ".jpeg"), b"\x89PNG": (".png",), b"GIF8": (".gif",), b"%PDF": (".pdf",),
               b"PK\x03\x04": (".zip", ".docx", ".xlsx", ".pptx", ".jar", ".apk", ".epub"), b"\x1f\x8b": (".gz",),
               b"Rar!": (".rar",), b"7z\xbc\xaf": (".7z",), b"\x7fELF": (), b"MZ": (".exe", ".dll")}


def curto(texto):
    texto = " ".join(str(texto).split())
    return texto if len(texto) <= MAX_TRECHO else texto[:MAX_TRECHO] + "…"


def legivel(dados):
    """Os bytes decodificados são texto de gente? Hash e identificador aleatório viram lixo e ficam de fora."""
    try:
        t = dados.decode("utf-8")
    except UnicodeDecodeError:
        return ""
    if len(t) < 10 or len(set(t)) < 6 or not t.replace("\n", " ").replace("\t", " ").isprintable():
        return ""
    return t if sum(c.isalpha() or c == " " for c in t) / len(t) >= 0.7 else ""


class Pagina(HTMLParser):
    """Separa o que a página mostra do que ela carrega sem mostrar."""

    def __init__(self):
        super().__init__()
        self.comentarios, self.visivel, self.escondido, self.scripts, self.links = [], [], [], [], []
        self.abertas = []   # (tag, por que esconde ou "")

    def handle_comment(self, data):
        if data.strip():
            self.comentarios.append(data)

    def handle_starttag(self, tag, attrs):
        a = {k: v or "" for k, v in attrs}
        motivo = ("atributo hidden" if "hidden" in a else
                  "estilo que esconde" if ESTILO_ESCONDE.search(a.get("style", "")) else
                  tag if tag in ("script", "style", "noscript", "template") else "")
        if tag == "input" and a.get("type", "").lower() == "hidden" and a.get("value"):
            self.escondido.append(f'campo oculto {a.get("name", "?")} = {a["value"]}')
        for k in ("alt", "title"):
            if a.get(k, "").strip() and tag != "link":
                self.escondido.append(f"{k} de <{tag}>: {a[k]}")
        if tag == "a" and a.get("href"):
            self.links.append(a["href"])
        if tag not in SEM_FECHO:
            self.abertas.append((tag, motivo))
            if tag == "script" and not a.get("src"):
                self.scripts.append("")

    def handle_endtag(self, tag):
        for i in range(len(self.abertas) - 1, -1, -1):   # fecha até a tag que abriu: HTML real esquece fechos
            if self.abertas[i][0] == tag:
                del self.abertas[i:]
                break

    def handle_data(self, data):
        motivos = [m for _, m in self.abertas if m]
        if self.abertas and self.abertas[-1][0] == "script":
            if self.scripts:
                self.scripts[-1] += data
        elif not data.strip() or {"style", "noscript", "template"} & set(motivos):
            return
        elif motivos:
            self.escondido.append(f"{motivos[0]}: {data}")
        else:
            self.visivel.append(data)


def codificados(texto):
    for nome, expressao, decodificar in CODIFICADOS:
        vistos = set()
        for m in expressao.finditer(texto):
            achado = m.group(0)
            if achado in vistos:
                continue
            vistos.add(achado)
            try:
                claro = legivel(decodificar(achado))
            except (ValueError, binascii.Error, OverflowError):
                continue
            if claro:   # o que vem logo antes costuma dizer o que é: nome do campo, atributo, variável
                antes = " ".join(texto[max(0, m.start() - 30):m.start()].split())
                yield f"{nome}: {curto(achado)[:60]} → {claro} (vem logo depois de: {antes})"


def dentro_da_imagem(dados):
    """Texto e sobras em JPEG e PNG. Dos metadados de foto só diz que existem."""
    achados = []
    if dados[:2] == b"\xff\xd8":
        i = 2
        while i + 4 <= len(dados) and dados[i] == 0xFF and dados[i + 1] != 0xDA:
            tamanho = int.from_bytes(dados[i + 2:i + 4], "big")
            corpo = dados[i + 4:i + 2 + tamanho]
            if dados[i + 1] == 0xFE:
                achados.append(f"comentário no JPEG: {corpo.decode('utf-8', 'replace')}")
            elif dados[i + 1] == 0xE1:
                achados.append("tem metadados " + ("EXIF" if corpo[:4] == b"Exif" else "XMP") + " (não lidos)")
            i += 2 + tamanho
        fim = dados.rfind(b"\xff\xd9") + 2
    elif dados[:4] == b"\x89PNG":
        for m in re.finditer(rb"(tEXt|iTXt)", dados):
            tamanho = int.from_bytes(dados[m.start() - 4:m.start()], "big")
            achados.append("texto no PNG: "
                           + dados[m.end():m.end() + tamanho].decode("latin-1").replace("\0", ": "))
        fim = dados.rfind(b"IEND") + 8
    else:
        return achados
    if fim < len(dados):
        achados.append(f"{len(dados) - fim} bytes depois do fim da imagem, começando por {dados[fim:fim + 16].hex()}")
    return achados


def secao(titulo, itens):
    """Uma seção do relatório, de pares (arquivo, achado). O mesmo achado em vários arquivos vira uma linha só."""
    onde = {}
    for arquivo, achado in itens:
        onde.setdefault(curto(achado), {})[arquivo] = True
    linhas = [f"## {titulo}", ""]
    for achado, arquivos in list(onde.items())[:MAX_ITENS]:
        primeiro = next(iter(arquivos))
        linhas.append(f"- {achado} — em {primeiro if len(primeiro) <= 70 else '…' + primeiro[-70:]}"
                      + (f" e mais {len(arquivos) - 1}" if len(arquivos) > 1 else ""))
    if not onde:
        linhas.append("Nada encontrado.")
    if len(onde) > MAX_ITENS:
        linhas.append(f"- (+{len(onde) - MAX_ITENS} não mostrados)")
    return linhas + [""], len(onde)


def main():
    p = argparse.ArgumentParser(description="Procurar conteúdo escondido no código de um site salvo")
    p.add_argument("pasta", help="pasta do site salvo")
    args = p.parse_args()
    pasta = Path(args.pasta).expanduser().resolve()
    if not pasta.is_dir():
        sys.exit(f"Pasta não encontrada: {pasta}")
    arquivos = sorted(a for a in pasta.rglob("*") if a.is_file() and a.name != RELATORIO)
    if not arquivos:
        sys.exit(f"Nenhum arquivo em {pasta}")

    # indice.tsv do baixar_site.py: diz qual é o site e quais endereços foram salvos
    salvos, site = set(), ""
    indice = pasta / "indice.tsv"
    if indice.is_file():
        salvos = {linha.split("\t")[1].strip() for linha in indice.read_text(encoding="utf-8").splitlines()
                  if "\t" in linha}
        site = urlsplit(sorted(salvos, key=len)[0]).netloc if salvos else ""

    visivel, comentarios, escondido, cifrado, invisiveis, chamadas, fora, internos, estranhos = ([] for _ in range(9))
    for a in arquivos:
        nome = str(a.relative_to(pasta))
        dados = a.read_bytes()
        for assinatura, extensoes in ASSINATURAS.items():
            if dados.startswith(assinatura) and a.suffix.lower() not in extensoes:
                estranhos.append((nome, f"a extensão é {a.suffix or '(nenhuma)'}, mas o conteúdo começa como "
                                        f"{extensoes[0] if extensoes else 'programa executável'}"))
        estranhos += [(nome, x) for x in dentro_da_imagem(dados)]
        if b"\0" in dados[:8192]:
            continue   # binário: o que havia para olhar já foi olhado
        texto = dados.decode("utf-8", errors="replace")
        cifrado += [(nome, x) for x in codificados(texto)]
        if not re.search(r"<html|<!doctype html", texto[:2000], re.I):
            continue
        pagina = Pagina()
        pagina.feed(texto)
        visivel.append((nome, " | ".join(" ".join(t.split()) for t in pagina.visivel) or "(sem texto)"))
        comentarios += [(nome, c) for c in pagina.comentarios]
        escondido += [(nome, x) for x in pagina.escondido]
        ocultos = [c for c in texto.lstrip("﻿") if c in INVISIVEIS]
        if ocultos:
            invisiveis.append((nome, f"{len(ocultos)} caractere(s) invisível(is): "
                                     + ", ".join(sorted({f"U+{ord(c):04X}" for c in ocultos}))))
        chamadas += [(nome, c) for s in pagina.scripts for c in CHAMADAS.findall(s)]
        for link in pagina.links:
            u = urlsplit(link)
            if u.netloc and u.netloc != site:
                fora.append((nome, link))
            elif u.path and u.scheme in ("", "http", "https") and site:
                if not any(urlsplit(s).netloc == site and urlsplit(s).path.rstrip("/") == u.path.rstrip("/")
                           for s in salvos):
                    internos.append((nome, u.path))

    linhas = [f"# Conteúdo escondido em {pasta.name}", "",
              f"{len(arquivos)} arquivos lidos" + (f", site {site}" if site else "") + ". Nada foi executado.", ""]
    resumo = []
    for titulo, itens in (("Texto visível de cada página", visivel), ("Comentários no HTML", comentarios),
                          ("Texto escondido, campos ocultos, alt e title", escondido),
                          ("Trechos codificados que viram texto", cifrado),
                          ("Caracteres invisíveis nas páginas", invisiveis),
                          ("Console e decodificação nos scripts das páginas", chamadas),
                          ("Links para fora do site", fora),
                          ("Endereços do próprio site citados e não salvos", internos),
                          ("Arquivos com conteúdo estranho", estranhos)):
        bloco, quantos = secao(titulo, itens)
        linhas += bloco
        resumo.append(f"  {quantos:4d}  {titulo}")
    destino = pasta / RELATORIO
    destino.write_text("\n".join(linhas), encoding="utf-8")
    print("\n".join(resumo))
    print(f"Relatório salvo em: {destino}")


if __name__ == "__main__":
    main()
