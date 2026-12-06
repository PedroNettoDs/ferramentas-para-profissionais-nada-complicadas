#!/usr/bin/env python3
"""Converte um WEBP para PNG, JPEG ou GIF usando Pillow.

Uso:
    python3 webp_para_imagem.py IMAGEM.webp
    python3 webp_para_imagem.py IMAGEM.webp -o saida.png
    python3 webp_para_imagem.py IMAGEM.webp --formato jpeg

Por padrão a saída é salva ao lado da imagem, com o mesmo nome e extensão
.png. Um WEBP animado pode ser convertido para GIF (mantém a animação) ou
para PNG/JPEG (usa só o primeiro quadro).
A cada execução o script cria um ambiente .env temporário ao lado dele e
apaga o .env no final.
Requer: python3-venv (o Pillow é instalado nesse .env).
"""
import argparse
import os
import shutil
import subprocess
import sys
import venv
from pathlib import Path

ENV_DIR = Path(__file__).resolve().parent / ".env"
DEPENDENCIAS = ["Pillow"]
EXTENSOES = {"png": ".png", "jpeg": ".jpg", "gif": ".gif"}


def executar_em_env_temporario():
    """Roda o script dentro de um .env criado agora e removido ao terminar."""
    if os.environ.get("SCRIPT_ENV_ATIVO") == "1":
        return
    code = 1
    try:
        shutil.rmtree(ENV_DIR, ignore_errors=True)
        print("Criando .env temporário...", file=sys.stderr)
        venv.create(ENV_DIR, with_pip=bool(DEPENDENCIAS))
        py = ENV_DIR / ("Scripts" if os.name == "nt" else "bin") / "python"
        if DEPENDENCIAS:
            subprocess.run([py, "-m", "pip", "install", "-q", "--disable-pip-version-check",
                            *DEPENDENCIAS], check=True)
        r = subprocess.run([py, str(Path(__file__).resolve()), *sys.argv[1:]],
                           env={**os.environ, "SCRIPT_ENV_ATIVO": "1"})
        code = r.returncode
    except KeyboardInterrupt:
        code = 130
    except (subprocess.CalledProcessError, OSError) as e:
        print(f"Falha ao preparar o .env: {e}", file=sys.stderr)
    finally:
        shutil.rmtree(ENV_DIR, ignore_errors=True)
    sys.exit(code)


def converter(imagem, saida):
    from PIL import Image, ImageSequence

    with Image.open(imagem) as img:
        animado = getattr(img, "is_animated", False)
        if saida.suffix.lower() == ".gif":
            if animado:
                quadros = [q.convert("RGBA") for q in ImageSequence.Iterator(img)]
                duracoes = [q.info.get("duration", 100) for q in ImageSequence.Iterator(img)]
                quadros[0].save(saida, save_all=True, append_images=quadros[1:],
                                duration=duracoes, loop=0, disposal=2)
            else:
                img.convert("RGBA").save(saida)
        elif saida.suffix.lower() in (".jpg", ".jpeg"):
            fundo = Image.new("RGB", img.size, "white")
            fundo.paste(img.convert("RGBA"), mask=img.convert("RGBA").getchannel("A"))
            fundo.save(saida, quality=90)
        else:
            img.convert("RGBA").save(saida)


def main():
    p = argparse.ArgumentParser(description="Converter WEBP em PNG, JPEG ou GIF")
    p.add_argument("imagem", help="arquivo .webp de entrada")
    p.add_argument("-o", "--saida", help="arquivo de saída")
    p.add_argument("--formato", choices=sorted(EXTENSOES), default="png",
                   help="formato de saída quando -o não é informado (padrão: png)")
    args = p.parse_args()

    imagem = Path(args.imagem).expanduser()
    if not imagem.is_file():
        sys.exit(f"Arquivo não encontrado: {imagem}")
    saida = (Path(args.saida).expanduser() if args.saida
             else imagem.with_suffix(EXTENSOES[args.formato]))

    try:
        converter(imagem, saida)
    except Exception as e:
        sys.exit(f"Falha ao converter: {e}")
    print(f"Imagem salva em: {saida} ({saida.stat().st_size / 1_048_576:.2f} MB)")


if __name__ == "__main__":
    executar_em_env_temporario()
    main()
