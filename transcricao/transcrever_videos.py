#!/usr/bin/env python3
"""Transcreve vários vídeos de uma vez com o Whisper já instalado na máquina.

Uso:
    python3 transcrever_videos.py PASTA
    python3 transcrever_videos.py video1.mp4 video2.mkv OUTRA_PASTA
    python3 transcrever_videos.py PASTA -m base -l pt

Pasta: entram todos os vídeos que estão direto nela (subpastas não).
Arquivo: entra como está, seja vídeo ou áudio.

O script lista o que encontrou, pergunta "Deseja prosseguir?" e grava a
transcrição ao lado de cada vídeo, com o mesmo nome e extensão .txt.
Quem já tem o .txt é pulado: rodar de novo continua de onde parou, e para
refazer uma transcrição basta apagar o .txt dela.

Diferente dos outros scripts, este não cria .env: usa o openai-whisper do
próprio sistema, na GPU quando houver.
Requer: openai-whisper (pip install openai-whisper) e ffmpeg.
"""
import argparse
import importlib.util
import shutil
import sys
from pathlib import Path

EXTENSOES_VIDEO = {".mp4", ".mkv", ".mov", ".webm", ".avi", ".flv", ".wmv", ".m4v",
                   ".mpg", ".mpeg", ".ts", ".3gp"}


def reunir_arquivos(caminhos):
    """Troca cada pasta pelos vídeos que ela contém; arquivos entram como estão."""
    arquivos = []
    for c in caminhos:
        c = Path(c).expanduser()
        if c.is_dir():
            arquivos += sorted(f for f in c.iterdir()
                               if f.is_file() and f.suffix.lower() in EXTENSOES_VIDEO)
        elif c.is_file():
            arquivos.append(c)
        else:
            sys.exit(f"Caminho não encontrado: {c}")
    return list(dict.fromkeys(arquivos))  # sem repetidos, mantendo a ordem


def main():
    p = argparse.ArgumentParser(description="Transcrever vários vídeos com o Whisper local")
    p.add_argument("caminhos", nargs="+", help="vídeos e/ou pastas com vídeos")
    p.add_argument("-m", "--modelo", default="medium",
                   help="modelo whisper: tiny, base, small, medium, large-v3, turbo (padrão: medium)")
    p.add_argument("-l", "--idioma", default=None,
                   help="código do idioma, ex.: pt, en (padrão: detectar automaticamente)")
    args = p.parse_args()

    if not importlib.util.find_spec("whisper"):
        sys.exit("Whisper não encontrado. Rode: pip install openai-whisper")
    if not shutil.which("ffmpeg"):
        sys.exit("ffmpeg não encontrado. Rode: sudo apt install ffmpeg")

    arquivos = reunir_arquivos(args.caminhos)
    pendentes = [a for a in arquivos if not a.with_suffix(".txt").exists()]
    if len(arquivos) > len(pendentes):
        print(f"{len(arquivos) - len(pendentes)} já transcrito(s), pulando.")
    if not pendentes:
        print("Nada para transcrever.")
        return

    print(f"{len(pendentes)} arquivo(s) para transcrever:")
    for a in pendentes:
        print(f"  {a}")
    if input("Deseja prosseguir? [s/N] ").strip().lower() not in ("s", "sim"):
        sys.exit("Cancelado.")

    import whisper

    print(f"Carregando modelo '{args.modelo}'...")
    modelo = whisper.load_model(args.modelo)

    falhas = []
    for i, a in enumerate(pendentes, start=1):
        print(f"[{i}/{len(pendentes)}] {a.name}")
        try:
            r = modelo.transcribe(str(a), language=args.idioma, verbose=False)
        except Exception as e:
            print(f"  Falhou (sem áudio ou arquivo corrompido?): "
                  f"{str(e).strip().splitlines()[-1]}", file=sys.stderr)
            falhas.append(a)
            continue
        saida = a.with_suffix(".txt")
        saida.write_text("".join(s["text"].strip() + "\n" for s in r["segments"]),
                         encoding="utf-8")
        print(f"  Transcrição salva em: {saida}")

    if falhas:
        sys.exit(f"{len(falhas)} arquivo(s) falharam:\n" + "\n".join(f"  {a}" for a in falhas))


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit("\nInterrompido. Rode de novo para continuar de onde parou.")
