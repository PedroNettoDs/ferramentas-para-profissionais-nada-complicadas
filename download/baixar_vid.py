#!/usr/bin/env python3
"""Baixa vídeos do Pornhub usando o título como nome do arquivo.

Uso:
    python3 baixar_vid.py URL [URL ...]
    python3 baixar_vid.py -o pasta_destino URL
    python3 baixar_vid.py -f lista.txt        # uma URL por linha

A cada execução o script cria um ambiente .env temporário ao lado dele,
instala as dependências (yt-dlp, curl_cffi) e apaga o .env no final.
Com --tor, tudo passa pela rede Tor (rede/tor.py, com o nome resolvido na saída) e o
download que só o ffmpeg ou o rtmpdump fariam (live, RTMP) é recusado: eles não usam
o SOCKS e sairiam direto.
Requer: python3-venv e ffmpeg (para juntar áudio/vídeo).
"""
import argparse
import os
import shutil
import subprocess
import sys
import time
import venv
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "rede"))
from tor import rede_tor  # noqa: E402  (o Tor comum das ferramentas: rede/tor.py)

ENV_DIR = Path(__file__).resolve().parent / ".env"
DEPENDENCIAS = ["yt-dlp", "curl_cffi<0.17,>=0.10", "yt-dlp-ejs"]  # yt-dlp só suporta curl_cffi 0.5.10 ou 0.10.x-0.16.x
# yt-dlp-ejs resolve o "n challenge" do YouTube, mas precisa de um runtime JS no sistema (deno/node)

# binário -> pacote apt (verificado com shutil.which; instalado via sudo apt se faltar)
DEPENDENCIAS_SISTEMA = {
    "ffmpeg": "ffmpeg",
    "node": "nodejs",
    "tor": "tor",
}


def verificar_dependencias_sistema():
    """Checa binários do sistema e instala via apt (com sudo) os que faltarem."""
    faltando = [pkg for bin_, pkg in DEPENDENCIAS_SISTEMA.items() if not shutil.which(bin_)]
    if not faltando:
        return
    print(f"Instalando dependências do sistema: {', '.join(faltando)}", file=sys.stderr)
    subprocess.run(["sudo", "apt", "install", "-y", *faltando], check=True)


def executar_em_env_temporario():
    """Roda o script dentro de um .env criado agora e removido ao terminar."""
    if os.environ.get("SCRIPT_ENV_ATIVO") == "1":
        return
    code = 1
    try:
        verificar_dependencias_sistema()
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


NAVEGADORES_SUPORTADOS = ("chrome", "firefox", "edge", "brave", "opera", "vivaldi", "safari")


NAVEGADORES_SUPORTADOS = ("chrome", "firefox", "edge", "brave", "opera", "vivaldi", "safari")
def main():
    import yt_dlp
    from yt_dlp.networking.impersonate import ImpersonateTarget

    p = argparse.ArgumentParser(description="Baixar vídeos do Pornhub pelo título")
    p.add_argument("urls", nargs="*", help="URLs dos vídeos")
    p.add_argument("-f", "--file", help="arquivo com uma URL por linha")
    p.add_argument("-o", "--output", default=".", help="pasta de destino (padrão: atual)")
    p.add_argument("-q", "--quality", type=int, default=None,
                   help="altura máxima, ex.: 720 (padrão: melhor disponível)")
    p.add_argument("--cookies", action="store_true",
                   help="usar cookies de login do navegador (evita bloqueio do YouTube)")
    p.add_argument("--navegador", choices=NAVEGADORES_SUPORTADOS, default=None,
                   help="usar os cookies de login deste navegador (com --cookies sozinho: firefox)")
    p.add_argument("--tor", action="store_true", help="passar o download pela rede Tor")
    args = p.parse_args()

    urls = list(args.urls)
    if args.file:
        with open(args.file, encoding="utf-8") as fh:
            urls += [l.strip() for l in fh if l.strip() and not l.startswith("#")]

    # Pasta existente passada sem -o (ex.: "baixar_vid.py URL ~/Downloads") vira destino, não URL
    if len(urls) >= 2 and args.output == "." and os.path.isdir(urls[-1]):
        args.output = urls.pop()

    if not urls:
        p.error("informe ao menos uma URL")

    fmt = "bv*+ba/b"
    if args.quality:
        fmt = f"bv*[height<={args.quality}]+ba/b[height<={args.quality}]/b"

    # Escolher o navegador já liga os cookies dele; --cookies sozinho usa o firefox
    navegador = args.navegador or ("firefox" if args.cookies else None)
    usar_tor = args.tor

    def montar_opts(proxy=None):
        return {
            **({"cookiesfrombrowser": (navegador,)} if navegador else {}),
            **({"proxy": proxy} if proxy else {}),
            "format": fmt,
            "js_runtimes": {"node": {}},  # yt-dlp só habilita deno por padrão; node é quem o script instala
            # Título como nome do arquivo; restrictfilenames=False mantém acentos/espaços
            "outtmpl": f"{args.output}/%(title)s.%(ext)s",
            "restrictfilenames": False,
            "windowsfilenames": True,   # remove caracteres inválidos (/ : * ? etc.)
            "merge_output_format": "mp4",
            "noplaylist": True,
            "continuedl": True,
            "retries": 5,
            # Sem isso o site responde 403; precisa do pacote curl_cffi
            "impersonate": ImpersonateTarget("chrome"),
        }

    if usar_tor:
        # ffmpeg, rtmpdump e afins não usam o SOCKS do Tor: o download por eles sairia direto, do seu IP.
        # Pelo Tor, o HLS fica com o downloader do próprio yt-dlp, e o que só eles baixam (live, HLS que o
        # yt-dlp não entende, RTMP, RTSP) é recusado.
        from yt_dlp.downloader.external import ExternalFD
        from yt_dlp.downloader.rtmp import RtmpFD
        from yt_dlp.downloader.rtsp import RtspFD

        def recusar(self, filename, info_dict):
            self.report_error(f"pelo Tor, o {type(self).__name__} sairia direto (não usa o SOCKS do Tor): recusado")
            return False

        for classe in (ExternalFD, RtmpFD, RtspFD):
            classe.real_download = recusar
        with rede_tor() as proxy, yt_dlp.YoutubeDL(
                {**montar_opts(proxy), "external_downloader": {"default": "native"}}) as ydl:
            code = ydl.download(urls)
    else:
        with yt_dlp.YoutubeDL(montar_opts()) as ydl:
            code = ydl.download(urls)
    sys.exit(code)


if __name__ == "__main__":
    executar_em_env_temporario()
    main()
