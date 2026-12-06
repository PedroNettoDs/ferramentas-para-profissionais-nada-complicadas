#!/usr/bin/env python3
"""Lê qualquer arquivo e devolve o texto dele, com a ferramenta mais leve instalada para cada tipo.

Uso:
    python3 ler_arquivo.py ARQUIVO
    python3 ler_arquivo.py ARQUIVO --inicio 6001          # a página seguinte
    python3 ler_arquivo.py ARQUIVO --json resultado.json  # para outro programa ler
    python3 ler_arquivo.py --ferramentas                  # o que está instalado para cada tipo

Passos:
    1. Descobre o tipo pelo conteúdo (assinatura do arquivo, nomes dentro do
       zip, comando file). A extensão só desempata DOC, XLS e PPT antigos.
    2. Tenta as ferramentas do tipo na ordem da tabela CADEIAS: primeiro a de
       Rust, depois a reserva. Ferramenta que falta, falha ou volta sem texto
       passa a vez para a próxima.
    3. Mostra o texto em páginas de --tamanho caracteres a partir de --inicio.

Tipos: texto e código, PDF, DOCX, PPTX, XLSX, XLS, DOC, PPT, RTF, ODT, ODS, ODP,
EPUB, HTML, imagem (pelo analisar_imagem.py, ao lado; o que não é JPEG, PNG ou
WebP vira PNG antes, com o ffmpeg), áudio e vídeo (só a ficha: duração e
faixas), compactados (só a lista do que há dentro) e, para o que sobrar, o que
o comando file diz e os trechos legíveis.

Nada sai da máquina. Só biblioteca padrão. Nenhuma ferramenta é obrigatória:
--ferramentas mostra quais estão instaladas e como instalar as que faltam. As
de Rust (cargo install pdf_oxide_cli anytomd) têm prioridade quando existem. O
que ainda roda em Python, C ou C++ está em plans.md, com os #todo de Rust.
"""
import argparse
import html
import json
import mimetypes
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from pathlib import Path

TAMANHO = 6000                  # caracteres por página
LIMITE = 50 * 1024 * 1024       # bytes lidos de um arquivo ou de um item de zip (contra arquivo-bomba)
ESPERA = 180                    # s por ferramenta
ESPERA_IMAGEM = 600             # s do analisar_imagem.py: três perguntas ao modelo de visão
AQUI = Path(__file__).resolve().parent
OPCOES = {"num_ctx": None}      # --num-ctx, repassado ao analisar_imagem.py
OLE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"   # DOC, XLS e PPT antigos
COMPACTADOS = {"application/x-7z-compressed", "application/x-rar", "application/vnd.rar", "application/gzip",
               "application/x-bzip2", "application/x-xz", "application/zstd"}
INSTALAR = {
    "pdf-oxide": "cargo install pdf_oxide_cli",
    "anytomd": "cargo install anytomd",
    "pdftotext": "sudo apt install poppler-utils (macOS: brew install poppler)",
    "libreoffice": "sudo apt install libreoffice (macOS: brew install --cask libreoffice)",
    "ffmpeg": "sudo apt install ffmpeg (macOS: brew install ffmpeg)",
    "ffprobe": "sudo apt install ffmpeg (macOS: brew install ffmpeg)",
    "7z": "sudo apt install 7zip (macOS: brew install sevenzip)",
    "file": "sudo apt install file",
}


class Falhou(Exception):
    """A ferramenta falta, falhou ou não serve para este arquivo: a próxima da cadeia tenta."""


def achar(nome):
    """Caminho do programa: no PATH ou em ~/.cargo/bin, onde o cargo install grava."""
    cargo = Path.home() / ".cargo" / "bin" / nome
    return shutil.which(nome) or (str(cargo) if cargo.is_file() else None)


def rodar(nome, *argumentos):
    """Roda o programa e devolve a saída dele. Falhou se ele falta, demora demais ou sai com erro."""
    programa = achar(nome)
    if not programa:
        raise Falhou(f"{nome} não está instalado ({INSTALAR[nome]})")
    try:
        r = subprocess.run([programa, *map(str, argumentos)], stdin=subprocess.DEVNULL, capture_output=True,
                           timeout=ESPERA)
    except subprocess.TimeoutExpired:
        raise Falhou(f"{nome} passou de {ESPERA} s") from None
    if r.returncode != 0:
        raise Falhou(f"{nome} falhou: {r.stderr.decode('utf-8', 'replace').strip()[-200:]}")
    return r.stdout.decode("utf-8", "replace")


def decodificar(dados):
    """Bytes de texto → str: UTF-16 com marca, UTF-8 e, por último, Windows-1252 (arquivo antigo em português)."""
    if dados[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return dados.decode("utf-16", "replace")
    try:
        return dados.decode("utf-8-sig")
    except UnicodeDecodeError:
        return dados.decode("cp1252", "replace")


def tamanho_legivel(n):
    for unidade in ("B", "KB", "MB", "GB"):
        if n < 1024 or unidade == "GB":
            return f"{n:.0f} {unidade}" if unidade == "B" else f"{n:.1f} {unidade}"
        n /= 1024


# ── leitores: cada um recebe o caminho e devolve o texto ──

def texto_puro(a):
    with a.open("rb") as f:
        return decodificar(f.read(LIMITE))


def pdf_oxide(a):
    # markdown, não text: só ele mantém a tabela (o text separa as células em linhas soltas ou junta as linhas)
    return rodar("pdf-oxide", "markdown", a)


def pdftotext(a):
    return rodar("pdftotext", "-layout", a, "-")


def anytomd(a):
    return rodar("anytomd", a)   # nunca com --gemini: mandaria as imagens do documento para fora


def libreoffice(formato):
    """Leitor que converte com o LibreOffice, sem janela, para `formato` e lê o resultado. O perfil temporário
    deixa a conversão rodar com o LibreOffice de Pedro aberto."""
    def ler(a):
        with tempfile.TemporaryDirectory() as tmp:
            rodar("libreoffice", f"-env:UserInstallation=file://{tmp}/perfil", "--headless", "--convert-to", formato,
                  "--outdir", tmp, a)
            saida = next(Path(tmp).glob(f"*.{formato.split(':')[0]}"), None)
            if not saida:
                raise Falhou("o libreoffice não converteu o arquivo")
            if saida.suffix == ".pdf":
                return extrair("pdf", saida)[0]
            return decodificar(saida.read_bytes())
    return ler


def membro(z, nome):
    """Um item do zip como texto, até LIMITE bytes."""
    with z.open(nome) as f:
        return f.read(LIMITE).decode("utf-8", "replace")


def numero(nome):
    return int(re.search(r"(\d+)\.xml$", nome).group(1))


def sem_marcas(xml, linha, celula=None):
    """XML → texto: as marcas de `linha` viram quebra de linha, as de `celula` tabulação e o resto some."""
    xml = re.sub(linha, "\n", xml)
    if celula:
        xml = re.sub(celula, "\t", xml)
    return html.unescape(re.sub(r"<[^>]+>", "", xml))


def sem_html(pagina):
    pagina = re.sub(r"(?is)<(script|style|head)\b.*?</\1>", "", pagina)
    texto = sem_marcas(pagina, r"(?i)</(p|div|h\d|li|tr|section|article)>|<br[^>]*>")
    return re.sub(r"\n\s*\n\s*", "\n\n", texto)


def html_python(a):
    return sem_html(texto_puro(a))


def docx(a):
    with zipfile.ZipFile(a) as z:
        return sem_marcas(membro(z, "word/document.xml"), r"</w:p>|<w:br[^>]*>", r"</w:tc>|<w:tab/>")


def pptx(a):
    with zipfile.ZipFile(a) as z:
        slides = sorted((n for n in z.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)), key=numero)
        return "\n\n".join(f"## Slide {i}\n{sem_marcas(membro(z, n), r'</a:p>').strip()}"
                           for i, n in enumerate(slides, 1))


def xlsx(a):
    """Cada planilha com uma linha por linha e tabulação entre as colunas. Data aparece como número de série."""
    texto_de = r"<t(?:\s[^>/]*)?>(.*?)</t>"
    with zipfile.ZipFile(a) as z:
        nomes = z.namelist()
        comuns = []   # os textos ficam numa lista à parte e a célula guarda só a posição
        if "xl/sharedStrings.xml" in nomes:
            comuns = [html.unescape("".join(re.findall(texto_de, si, re.S)))
                      for si in re.findall(r"<si>(.*?)</si>", membro(z, "xl/sharedStrings.xml"), re.S)]
        planilhas = []
        for i, nome in enumerate(sorted((n for n in nomes if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", n)),
                                        key=numero), 1):
            linhas = []
            for linha in re.findall(r"<row[^>]*>(.*?)</row>", membro(z, nome), re.S):
                celulas = {}
                for atributos, dentro in re.findall(r"<c\b([^>]*?)(?:/>|>(.*?)</c>)", linha, re.S):
                    v = re.search(r"<v>(.*?)</v>", dentro, re.S)
                    if 't="s"' in atributos and v:
                        valor = comuns[int(v.group(1))]
                    elif 't="inlineStr"' in atributos:
                        valor = html.unescape("".join(re.findall(texto_de, dentro, re.S)))
                    else:
                        valor = html.unescape(v.group(1)) if v else ""
                    letras = re.search(r'r="([A-Z]+)\d+"', atributos)
                    coluna = len(celulas) + 1
                    if letras:   # "AB" → 28
                        coluna = sum((ord(c) - 64) * 26 ** p for p, c in enumerate(reversed(letras.group(1))))
                    celulas[coluna] = valor
                if any(celulas.values()):
                    linhas.append("\t".join(celulas.get(c, "") for c in range(1, max(celulas) + 1)))
            planilhas.append(f"## Planilha {i}\n" + "\n".join(linhas))
        return "\n\n".join(planilhas)


def odf(a):
    with zipfile.ZipFile(a) as z:
        tipo, conteudo = membro(z, "mimetype"), re.sub(r"<text:s[^>]*/>", " ", membro(z, "content.xml"))
    if "spreadsheet" in tipo:
        def vazias(m):   # célula vazia não fecha com </table:table-cell> e pode valer por várias colunas
            n = re.search(r'number-columns-repeated="(\d+)"', m.group(0))
            return "\t" * min(int(n.group(1)) if n else 1, 100)
        conteudo = re.sub(r"<table:table-cell[^>]*/>", vazias, conteudo)
        return re.sub(r"(?m)\t+$", "", sem_marcas(conteudo, r"</table:table-row>", r"</table:table-cell>"))
    return sem_marcas(conteudo, r"</text:p>|</text:h>|<text:line-break/>", r"<text:tab/>")


def epub(a):
    with zipfile.ZipFile(a) as z:
        return "\n\n".join(sem_html(membro(z, n)).strip() for n in z.namelist()
                           if n.lower().endswith((".xhtml", ".html", ".htm")))


def imagem(a):
    """Transcrição e descrição pelo analisar_imagem.py (ao lado). O que não é JPEG, PNG ou WebP vira PNG antes."""
    with a.open("rb") as f:
        cabeca = f.read(12)
    with tempfile.TemporaryDirectory() as tmp:
        if not (cabeca[:3] == b"\xff\xd8\xff" or cabeca[:8] == b"\x89PNG\r\n\x1a\n"
                or (cabeca[:4] == b"RIFF" and cabeca[8:12] == b"WEBP")):
            png = Path(tmp) / "imagem.png"
            rodar("ffmpeg", "-loglevel", "error", "-y", "-i", a, "-frames:v", "1", png)
            a = png
        resultado = Path(tmp) / "resultado.json"
        comando = [sys.executable, str(AQUI / "analisar_imagem.py"), str(a), "--json", str(resultado)]
        if OPCOES["num_ctx"]:
            comando += ["--num-ctx", str(OPCOES["num_ctx"])]
        try:
            r = subprocess.run(comando, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                               timeout=ESPERA_IMAGEM)
        except subprocess.TimeoutExpired:
            raise Falhou(f"analisar_imagem.py passou de {ESPERA_IMAGEM} s") from None
        if not resultado.is_file():
            raise Falhou(f"analisar_imagem.py falhou: {(r.stdout + r.stderr).strip()[-300:]}")
        d = json.loads(resultado.read_text(encoding="utf-8"))
    partes = [f"Transcrição do texto na imagem:\n{d['transcricao'] or '(nenhum texto na imagem)'}",
              f"Descrição da imagem:\n{d['descricao']}"]
    if not (d["conferencia"]["rota_certa"] and d["conferencia"]["fiel"]):
        partes.append(f"Atenção: a conferência automática apontou problema na extração. {d['conferencia']['problema']}")
    return "\n\n".join(partes)


def ficha_midia(a):
    """Duração e faixas de um áudio ou vídeo, pelo ffprobe. Quem transcreve é o transcricao/transcrever.py."""
    d = json.loads(rodar("ffprobe", "-v", "error", "-of", "json", "-show_entries",
                         "format=duration:stream=codec_type,codec_name,width,height,channels", a))
    faixas = []
    for s in d.get("streams", []):
        detalhe = f"{s['width']}x{s['height']}" if s.get("width") else f"canais: {s['channels']}" if s.get("channels") else ""
        faixas.append(" ".join(p for p in (s.get("codec_type", ""), s.get("codec_name", ""), detalhe) if p))
    segundos = int(float(d.get("format", {}).get("duration") or 0))
    return (f"Duração: {segundos // 60} min {segundos % 60} s\nFaixas: {'; '.join(faixas) or '(nenhuma)'}\n"
            f"Este arquivo não foi transcrito. Para transcrever: python3 {AQUI.parent / 'transcricao' / 'transcrever.py'} "
            f"ARQUIVO")


def lista_zip(a):
    with zipfile.ZipFile(a) as z:
        return "\n".join(f"{i.filename} ({tamanho_legivel(i.file_size)})" for i in z.infolist())


def lista_tar(a):
    with tarfile.open(a) as t:
        return "\n".join(f"{m.name} ({tamanho_legivel(m.size)})" for m in t)


def lista_7z(a):
    return rodar("7z", "l", "-ba", a)


def trechos(a):
    """O que o comando file diz e os trechos legíveis dos primeiros 2 MB."""
    with a.open("rb") as f:
        achados = re.findall(rb"[\x20-\x7e]{6,}", f.read(2 * 1024 * 1024))
    try:
        descricao = f"O comando file diz: {rodar('file', '-b', a).strip()}\n\n"
    except Falhou:
        descricao = ""
    return descricao + "Trechos legíveis:\n" + (b"\n".join(achados).decode("ascii") or "(nenhum)")


# tipo → (nome para gente, [(ferramenta, linguagem, leitor), ...]), na ordem de preferência: Rust primeiro.
# Ferramenta que é um programa tem o mesmo nome em INSTALAR.
ANYTOMD = ("anytomd", "Rust", anytomd)
CADEIAS = {
    "texto": ("texto", [("leitura direta", "Python", texto_puro)]),
    "html": ("página HTML", [ANYTOMD, ("tirar marcação", "Python", html_python)]),
    "pdf": ("PDF", [("pdf-oxide", "Rust", pdf_oxide), ("pdftotext", "C++", pdftotext)]),
    "docx": ("Word (DOCX)", [ANYTOMD, ("zip+XML", "Python", docx)]),
    "pptx": ("PowerPoint (PPTX)", [ANYTOMD, ("zip+XML", "Python", pptx)]),
    "xlsx": ("Excel (XLSX)", [ANYTOMD, ("zip+XML", "Python", xlsx)]),
    "xls": ("Excel antigo (XLS)", [ANYTOMD, ("libreoffice", "C++", libreoffice("csv"))]),
    "doc": ("Word antigo (DOC)", [("libreoffice", "C++", libreoffice("txt:Text"))]),
    "ppt": ("PowerPoint antigo (PPT)", [("libreoffice", "C++", libreoffice("pdf"))]),
    "rtf": ("RTF", [("libreoffice", "C++", libreoffice("txt:Text"))]),
    "odf": ("OpenDocument (ODT, ODS, ODP)", [("zip+XML", "Python", odf)]),
    "epub": ("livro EPUB", [("zip+XML", "Python", epub)]),
    "imagem": ("imagem", [("analisar_imagem.py", "Python", imagem)]),
    "midia": ("áudio ou vídeo", [("ffprobe", "C", ficha_midia)]),
    "zip": ("compactado ZIP", [("zipfile", "Python", lista_zip)]),
    "tar": ("compactado TAR", [("tarfile", "Python", lista_tar)]),
    "compactado": ("compactado", [("7z", "C++", lista_7z)]),
    "desconhecido": ("desconhecido", [("file e trechos legíveis", "C", trechos)]),
}


def tipo_do_zip(a):
    try:
        with zipfile.ZipFile(a) as z:
            nomes = set(z.namelist())
            tipo = membro(z, "mimetype").strip() if "mimetype" in nomes else ""
    except zipfile.BadZipFile:
        return "compactado"
    if "word/document.xml" in nomes:
        return "docx"
    if "xl/workbook.xml" in nomes:
        return "xlsx"
    if "ppt/presentation.xml" in nomes:
        return "pptx"
    if tipo == "application/epub+zip":
        return "epub"
    if tipo.startswith("application/vnd.oasis.opendocument.") and "content.xml" in nomes:
        return "odf"
    return "zip"


def tipo_de(a):
    """O tipo pelo conteúdo: assinatura, nomes dentro do zip e, para imagem, mídia e compactado, o comando file
    (sem ele, a extensão)."""
    with a.open("rb") as f:
        cabeca = f.read(8192)
    extensao = a.suffix.lower()
    if cabeca.startswith(b"%PDF"):
        return "pdf"
    if cabeca.startswith(b"PK\x03\x04"):
        return tipo_do_zip(a)
    if cabeca.startswith(OLE):
        return {".xls": "xls", ".ppt": "ppt"}.get(extensao, "doc")
    if cabeca.startswith(b"{\\rtf"):
        return "rtf"
    if cabeca[:2] in (b"\xff\xfe", b"\xfe\xff") or b"\0" not in cabeca:
        if re.match(rb"\s*(<!doctype html|<html)", cabeca, re.I) or extensao in (".html", ".htm"):
            return "html"
        return "texto"
    try:
        mime = rodar("file", "--mime-type", "-b", a).strip()
    except Falhou:
        mime = mimetypes.guess_type(a.name)[0] or ""
    if mime.startswith("image/"):
        return "imagem"
    if mime.startswith(("audio/", "video/")):
        return "midia"
    if tarfile.is_tarfile(a):
        return "tar"
    return "compactado" if mime in COMPACTADOS else "desconhecido"


def extrair(tipo, a):
    """Tenta a cadeia do tipo. → (texto, ferramenta, linguagem, tentativas que não deram certo)."""
    tentativas = []
    for nome, linguagem, leitor in CADEIAS[tipo][1]:
        try:
            texto = leitor(a).strip()
        except Falhou as e:
            tentativas.append(str(e))
            continue
        except Exception as e:   # arquivo quebrado derruba o leitor: a vez passa para o próximo
            tentativas.append(f"{nome} falhou: {type(e).__name__}: {e}")
            continue
        if texto:
            return texto, nome, linguagem, tentativas
        tentativas.append(f"{nome} não achou texto")
    return "", "", "", tentativas


def ler(a, inicio=1, tamanho=TAMANHO):
    """Lê o arquivo e devolve a página pedida: {arquivo, tipo, bytes, tamanho, ferramenta, linguagem, total,
    inicio, fim, texto, aviso, tentativas}. `inicio` e `fim` contam caracteres a partir de 1."""
    tipo, bytes_ = tipo_de(a), a.stat().st_size
    texto, ferramenta, linguagem, tentativas = extrair(tipo, a)
    aviso = ""
    if not texto and tipo not in ("texto", "desconhecido"):
        aviso = f"Não consegui ler como {CADEIAS[tipo][0]}: {'; '.join(tentativas)}."
        if tipo == "pdf":
            aviso += " PDF sem texto para copiar costuma ser digitalizado, e este leitor ainda não faz OCR de PDF."
        texto, ferramenta, linguagem, _ = extrair("desconhecido", a)
    elif tipo == "texto" and bytes_ > LIMITE:
        aviso = f"Só os primeiros {tamanho_legivel(LIMITE)} foram lidos."
    i = min(max(inicio, 1) - 1, len(texto))
    pagina = texto[i:i + tamanho]
    if i + tamanho < len(texto) and (corte := pagina.rfind("\n", tamanho // 2)) > 0:
        pagina = pagina[:corte + 1]   # não corta uma linha no meio
    return {"arquivo": str(a), "tipo": CADEIAS[tipo][0], "bytes": bytes_, "tamanho": tamanho_legivel(bytes_),
            "ferramenta": ferramenta, "linguagem": linguagem, "total": len(texto), "inicio": i + 1 if pagina else 0,
            "fim": i + len(pagina), "texto": pagina, "aviso": aviso, "tentativas": tentativas}


def mostrar(r, com_texto=True):
    print(f"Arquivo: {r['arquivo']} ({r['tamanho']})")
    print(f"Tipo: {r['tipo']}" + (f", lido com {r['ferramenta']} ({r['linguagem']})" if r["ferramenta"] else ""))
    for t in r["tentativas"]:
        print(f"Antes: {t}")
    if r["aviso"]:
        print(f"Aviso: {r['aviso']}")
    if not r["texto"]:
        return print(f"Texto: nenhum nesta página (o arquivo tem {r['total']} caracteres)")
    print(f"Texto: caracteres {r['inicio']} a {r['fim']} de {r['total']}")
    if com_texto:
        print(f"\n{r['texto']}")
        if r["fim"] < r["total"]:
            print(f"\n… continua: --inicio {r['fim'] + 1}")


def mostrar_ferramentas():
    for nome, cadeia in CADEIAS.values():
        partes = []
        for ferramenta, linguagem, _ in cadeia:
            if ferramenta in INSTALAR:
                estado = "instalada" if achar(ferramenta) else f"falta: {INSTALAR[ferramenta]}"
            elif ferramenta == "analisar_imagem.py":
                estado = "ao lado" if (AQUI / ferramenta).is_file() else "falta o script ao lado"
            else:
                estado = "embutida"
            partes.append(f"{ferramenta} ({linguagem}) [{estado}]")
        print(f"{nome}: {' → '.join(partes)}")


def main():
    p = argparse.ArgumentParser(description="Lê qualquer arquivo com a ferramenta mais leve instalada")
    p.add_argument("arquivo", type=Path, nargs="?", help="o arquivo a ler")
    p.add_argument("--inicio", type=int, default=1, help="primeiro caractere da página (padrão 1)")
    p.add_argument("--tamanho", type=int, default=TAMANHO, help=f"caracteres por página (padrão {TAMANHO})")
    p.add_argument("--json", type=Path, metavar="ARQUIVO", help="grava o resultado neste arquivo e não mostra o texto")
    p.add_argument("--num-ctx", type=int,
                   help="só para imagem: contexto do modelo de visão, repassado ao analisar_imagem.py")
    p.add_argument("--ferramentas", action="store_true",
                   help="mostra as ferramentas de cada tipo, na ordem, e quais estão instaladas")
    args = p.parse_args()
    if args.ferramentas:
        return mostrar_ferramentas()
    if not args.arquivo:
        p.error("diga o arquivo a ler (ou use --ferramentas)")
    arquivo = args.arquivo.expanduser().resolve()
    if not arquivo.is_file():
        sys.exit(f"Arquivo não encontrado: {arquivo}")
    OPCOES["num_ctx"] = args.num_ctx
    r = ler(arquivo, args.inicio, max(args.tamanho, 1))
    mostrar(r, com_texto=not args.json)
    if args.json:
        args.json.write_text(json.dumps(r, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
