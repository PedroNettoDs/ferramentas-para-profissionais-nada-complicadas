#!/usr/bin/env python3
"""Baixa TODOS os vídeos de um perfil do TikTok, ou um vídeo só pela URL dele.

Uso:
    python3 baixar_tiktok.py @usuario
    python3 baixar_tiktok.py https://www.tiktok.com/@usuario
    python3 baixar_tiktok.py -o pasta_destino @usuario
    python3 baixar_tiktok.py https://www.tiktok.com/@usuario/video/123   # só esse vídeo
    python3 baixar_tiktok.py https://vm.tiktok.com/ZMabc123/              # link curto do app

Perfil: os vídeos vão para ./<usuario>/ (ou a pasta do -o). Rodar de novo baixa
só os que faltam: os já baixados ficam registrados em .baixados.txt na pasta.
Vídeo único: vai para a pasta atual (ou a pasta do -o).

O nome do arquivo leva a data de publicação: "2026-11-20 - título [id].mp4".
A descrição completa de cada vídeo fica num arquivo de texto de mesmo nome com
extensão .description.

A cada execução o script cria um ambiente .env temporário ao lado dele,
instala as dependências (yt-dlp, curl_cffi) e apaga o .env no final.
Requer: python3-venv.
"""
import argparse
import os
import re
import shutil
import subprocess
import sys
import venv
from pathlib import Path

ENV_DIR = Path(__file__).resolve().parent / ".env"
DEPENDENCIAS = ["yt-dlp", "curl_cffi<0.17,>=0.10"]  # yt-dlp só suporta curl_cffi 0.5.10 ou 0.10.x-0.16.x

# Perfil: "usuario", "@usuario" ou "https://www.tiktok.com/@usuario?lang=pt".
# Qualquer outra coisa (…/@usuario/video/123, vm.tiktok.com/xyz) é URL de um vídeo só.
PERFIL = re.compile(r"^(?:(?:https?://)?(?:www\.|m\.)?tiktok\.com/)?@?([\w.]+)/?(?:[?#].*)?$")


def executar_em_env_temporario():
    """Roda o script dentro de um .env criado agora e removido ao terminar."""
    if os.environ.get("SCRIPT_ENV_ATIVO") == "1":
        return
    code = 1
    try:
        shutil.rmtree(ENV_DIR, ignore_errors=True)
        print("Criando .env temporário...", file=sys.stderr)
        venv.create(ENV_DIR, with_pip=True)
        py = ENV_DIR / ("Scripts" if os.name == "nt" else "bin") / "python"
        subprocess.run([py, "-m", "pip", "install", "-q", "--disable-pip-version-check",
                        *DEPENDENCIAS], check=True)
        r = subprocess.run([py, str(Path(__file__).resolve()), *sys.argv[1:]],
                           env={**os.environ, "SCRIPT_ENV_ATIVO": "1"})
        code = r.returncode
    except KeyboardInterrupt:
        code = 130
    except (subprocess.CalledProcessError, OSError) as e:
        print(f"Falha ao preparar dependências/.env: {e}", file=sys.stderr)
    finally:
        shutil.rmtree(ENV_DIR, ignore_errors=True)
    sys.exit(code)


def main():
    import yt_dlp
    from yt_dlp.networking.impersonate import ImpersonateTarget

    p = argparse.ArgumentParser(description="Baixar todos os vídeos de um perfil do TikTok, ou um vídeo só")
    p.add_argument("alvo", help="@usuario, URL do perfil ou URL de um vídeo")
    p.add_argument("-o", "--output",
                   help="pasta de destino (padrão: ./<usuario> para perfil, pasta atual para vídeo)")
    args = p.parse_args()

    perfil = PERFIL.match(args.alvo.strip())
    if perfil:
        usuario = perfil.group(1)
        url = f"https://www.tiktok.com/@{usuario}"
        pasta = Path(args.output or usuario)
    else:
        url = args.alvo if "://" in args.alvo else f"https://{args.alvo}"
        pasta = Path(args.output or ".")
    pasta.mkdir(parents=True, exist_ok=True)
    registro = pasta / ".baixados.txt"
    if perfil and registro.exists():
        with registro.open(encoding="utf-8") as fh:
            n = sum(1 for _ in fh)
        print(f"{n} vídeos já baixados (em {registro}) serão pulados; só os que faltam serão baixados.",
              file=sys.stderr)

    opts = {
        # Data de publicação + título cortado em 100 bytes (legendas do TikTok são longas) + id (títulos se repetem)
        "outtmpl": str(pasta / "%(upload_date>%Y-%m-%d)s - %(title).100B [%(id)s].%(ext)s"),
        "writedescription": True,   # descrição completa num .description (texto puro) ao lado do vídeo
        "windowsfilenames": True,   # remove caracteres inválidos (/ : * ? etc.)
        # Só no perfil: pula o que já foi baixado (no vídeo único criaria .baixados.txt na pasta atual)
        **({"download_archive": str(registro)} if perfil else {}),
        "ignoreerrors": True,       # um vídeo com erro não interrompe o resto do perfil
        "lazy_playlist": True,      # baixa conforme lista, em vez de paginar o perfil inteiro antes
        "sleep_interval_requests": 1,  # sem pausa o TikTok responde 429 no meio da listagem e corta o perfil
        "continuedl": True,
        "retries": 5,
        "impersonate": ImpersonateTarget("chrome"),  # precisa do pacote curl_cffi
    }
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            code = ydl.download([url])
    except KeyboardInterrupt:
        print("\nInterrompido. Rode de novo para continuar de onde parou.", file=sys.stderr)
        code = 130
    else:
        if code and perfil:
            print("\nHouve erros (veja acima): o perfil pode estar incompleto. "
                  "Rode de novo para baixar só o que faltou.", file=sys.stderr)
    sys.exit(code)


if __name__ == "__main__":
    executar_em_env_temporario()
    main()
