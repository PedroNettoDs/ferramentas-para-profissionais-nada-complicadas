#!/usr/bin/env python3
"""Cria músicas novas na pegada de uma referência com o ACE-Step 1.5 local.

Uso:
    python3 criar_musica.py REFERENCIA --estilo "pagode, cavaquinho" --letra letra.txt
    python3 criar_musica.py REFERENCIA --estilo "..." --instrumental --versoes 4 --duracao 120
    python3 criar_musica.py refazer musica/saida/x/x-v2.wav --de 30 --ate 45
    python3 criar_musica.py extrair video.mp4 --formato mp3

REFERENCIA é qualquer áudio ou vídeo que o ffmpeg lê. Ela serve só de guia de
estilo: a ferramenta mede duração, BPM e tom (librosa) e gera músicas novas em
musica/saida/<nome>/, com um <nome>.json que guarda os parâmetros e a semente
de cada versão. "refazer" gera de novo só um trecho de um WAV já gerado.

A API do ACE-Step sobe sozinha na porta 8011 e é derrubada no fim, para liberar
a GPU. Se já estiver no ar, é usada e continua no ar. Nada sai da máquina.

Só biblioteca padrão. Requer: ACE-Step 1.5 instalado (padrão ~/dev/ACE-Step-1.5,
ou a variável ACESTEP_DIR), uv, ffmpeg e GPU NVIDIA.
"""
import argparse
import contextlib
import json
import os
import random
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

PORTA = 8011
API = f"http://127.0.0.1:{PORTA}"
MODELOS = {"turbo": "acestep-v15-turbo", "xl": "acestep-v15-xl-turbo"}
VRAM_MINIMA_MIB = 7000
SAIDA_PADRAO = Path(__file__).resolve().parent / "saida"

# Roda dentro do ambiente do uv, que tem librosa. O tom é uma estimativa:
# compara o cromagrama médio com os perfis de Krumhansl para os 24 tons.
ANALISE = """
import json, sys
import librosa, numpy as np
y, sr = librosa.load(sys.argv[1], sr=22050, mono=True)
bpm = float(np.atleast_1d(librosa.beat.beat_track(y=y, sr=sr)[0])[0])
croma = librosa.feature.chroma_cqt(y=y, sr=sr).mean(axis=1)
perfis = {
    "major": [6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88],
    "minor": [6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17],
}
notas = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
tom = ""
if np.std(croma) > 0:
    tom = max((np.corrcoef(croma, np.roll(p, i))[0, 1], f"{notas[i]} {modo}")
              for modo, p in perfis.items() for i in range(12))[1]
print(json.dumps({"duracao": len(y) / sr, "bpm": round(bpm), "tom": tom}))
"""


def conferir_acestep(pasta: Path):
    if not (pasta / "pyproject.toml").is_file() or not (pasta / "acestep").is_dir():
        sys.exit(f"ACE-Step não encontrado em {pasta}. Instale com:\n"
                 f"  git clone https://github.com/ACE-Step/ACE-Step-1.5.git ~/dev/ACE-Step-1.5\n"
                 f"  cd ~/dev/ACE-Step-1.5 && uv sync\n"
                 f"ou indique a pasta com --acestep ou ACESTEP_DIR.")
    for programa in ("uv", "ffmpeg"):
        if not shutil.which(programa):
            sys.exit(f"{programa} não encontrado no PATH.")


def converter_para_wav(origem: Path, destino: Path):
    if not origem.is_file():
        sys.exit(f"Referência não encontrada: {origem}")
    r = subprocess.run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", str(origem),
                        "-vn", "-ac", "2", "-ar", "48000", "-c:a", "pcm_s16le", str(destino)],
                       capture_output=True, text=True)
    if r.returncode != 0:
        sys.exit(f"Não consegui ler o áudio de {origem}:\n{r.stderr.strip()}")


def analisar(wav: Path, acestep: Path) -> dict:
    r = subprocess.run(["uv", "run", "--project", str(acestep), "--with", "librosa",
                        "python", "-c", ANALISE, str(wav)], capture_output=True, text=True)
    if r.returncode != 0:
        sys.exit(f"A análise com librosa falhou:\n{r.stderr.strip()[-2000:]}")
    return json.loads(r.stdout.strip().splitlines()[-1])


def avisar_vram():
    try:
        r = subprocess.run(["nvidia-smi", "--query-gpu=memory.free", "--format=csv,noheader,nounits"],
                           capture_output=True, text=True, check=True)
        livre = int(r.stdout.split()[0])
    except (OSError, subprocess.CalledProcessError, ValueError, IndexError):
        print("Aviso: não consegui ler a VRAM livre com o nvidia-smi.", file=sys.stderr)
        return
    if livre < VRAM_MINIMA_MIB:
        print(f"Aviso: só {livre} MiB de VRAM livre (o ideal é ~{VRAM_MINIMA_MIB}). Feche o que "
              "usa a GPU (ex.: modelo carregado no Ollama) ou a geração pode travar.", file=sys.stderr)


def api_no_ar() -> bool:
    try:
        with urllib.request.urlopen(f"{API}/health", timeout=5) as r:
            return r.status == 200
    except OSError:
        return False


def fim_do_log(log: Path, linhas: int = 25) -> str:
    return "\n".join(log.read_text(errors="replace").splitlines()[-linhas:])


class Servidor:
    """Sobe a API do ACE-Step se ela não estiver no ar e derruba só a que subiu."""

    def __init__(self, acestep: Path, modelo: str):
        self.acestep, self.modelo = acestep, modelo
        self.processo = self.log = None

    def __enter__(self):
        if api_no_ar():
            print(f"API já no ar em {API}; vai continuar no ar no fim.")
            avisar_vram()
            return self
        conferir_acestep(self.acestep)
        if self.modelo == MODELOS["xl"] and not (self.acestep / "checkpoints" / self.modelo).is_dir():
            sys.exit(f"Modelo XL não baixado (~20 GB). Baixe com:\n"
                     f"  cd {self.acestep} && uv run acestep-download --model {self.modelo}")
        avisar_vram()
        descritor, nome = tempfile.mkstemp(prefix="acestep-api-", suffix=".log")
        self.log = Path(nome)
        ambiente = dict(os.environ, ACESTEP_INIT_LLM="false", ACESTEP_CONFIG_PATH=self.modelo)
        ambiente.pop("VIRTUAL_ENV", None)
        print("Subindo a API do ACE-Step...")
        with os.fdopen(descritor, "wb") as saida:
            # Sessão própria: o Ctrl+C chega só neste script, que encerra o grupo inteiro.
            self.processo = subprocess.Popen(
                ["uv", "run", "acestep-api", "--host", "127.0.0.1", "--port", str(PORTA)],
                cwd=self.acestep, env=ambiente, stdout=saida, stderr=subprocess.STDOUT,
                start_new_session=True)
        try:
            limite = time.time() + 300
            while not api_no_ar():
                if self.processo.poll() is not None or time.time() > limite:
                    sys.exit(f"A API não subiu. Fim do log:\n{fim_do_log(self.log)}")
                time.sleep(2)
        except BaseException:
            self.__exit__()
            raise
        return self

    def __exit__(self, *_):
        if self.processo:
            # Se quem lia a saída já sumiu (janela morta), o print não pode impedir o kill.
            with contextlib.suppress(OSError):
                print("Derrubando a API...", flush=True)
            for sinal in (signal.SIGTERM, signal.SIGKILL):
                try:
                    os.killpg(self.processo.pid, sinal)
                    self.processo.wait(timeout=20)
                except ProcessLookupError:
                    break
                except subprocess.TimeoutExpired:
                    continue
            self.processo = None
        if self.log:
            self.log.unlink(missing_ok=True)
            self.log = None


def pedir(caminho: str, corpo: bytes, tipo: str):
    """POST na API; devolve o campo "data" da resposta."""
    pedido = urllib.request.Request(API + caminho, data=corpo, headers={"Content-Type": tipo})
    try:
        with urllib.request.urlopen(pedido, timeout=300) as r:
            resposta = json.load(r)
    except urllib.error.HTTPError as e:
        sys.exit(f"A API recusou {caminho} (HTTP {e.code}): {e.read().decode(errors='replace')}")
    if resposta.get("error"):
        sys.exit(f"Erro da API em {caminho}: {resposta['error']}")
    return resposta["data"]


def multipart(campos: dict, campo_arquivo: str, arquivo: Path):
    limite = uuid.uuid4().hex
    partes = [f'--{limite}\r\nContent-Disposition: form-data; name="{nome}"\r\n\r\n{valor}\r\n'.encode()
              for nome, valor in campos.items()]
    partes.append(f'--{limite}\r\nContent-Disposition: form-data; name="{campo_arquivo}"; '
                  f'filename="audio.wav"\r\nContent-Type: audio/wav\r\n\r\n'.encode())
    partes += [arquivo.read_bytes(), f"\r\n--{limite}--\r\n".encode()]
    return b"".join(partes), f"multipart/form-data; boundary={limite}"


def gerar_na_api(servidor: Servidor, campos: dict, campo_arquivo: str, arquivo: Path) -> list[dict]:
    """Envia a tarefa, espera ficar pronta e devolve um item por áudio gerado."""
    corpo, tipo = multipart(campos, campo_arquivo, arquivo)
    tarefa = pedir("/release_task", corpo, tipo)["task_id"]
    print("Gerando...")
    inicio = time.time()
    while True:
        time.sleep(3)
        dados = pedir("/query_result", json.dumps({"task_id_list": [tarefa]}).encode(),
                      "application/json")[0]
        if dados["status"] != 0:
            break
        if servidor.processo and servidor.processo.poll() is not None:
            sys.exit(f"A API caiu durante a geração. Fim do log:\n{fim_do_log(servidor.log)}")
    itens = json.loads(dados.get("result") or "[]")
    if dados["status"] != 1 or not itens or not itens[0].get("file"):
        erro = (itens[0].get("error") if itens else None) or dados.get("progress_text") or ""
        log = f"\nFim do log da API:\n{fim_do_log(servidor.log)}" if servidor.log else \
            "\nVeja o terminal onde a API está rodando."
        sys.exit(f"A geração falhou (status {dados['status']}). {erro}{log}")
    usado = itens[0].get("dit_model")
    if usado and usado != campos["model"]:
        print(f"Aviso: a API já no ar usou o modelo {usado}, não {campos['model']}. "
              "Derrube-a e rode de novo para trocar.", file=sys.stderr)
    print(f"Pronto em {time.time() - inicio:.0f} s.")
    return itens


def baixar(url_relativa: str, destino: Path):
    with urllib.request.urlopen(API + url_relativa, timeout=300) as r, open(destino, "wb") as f:
        shutil.copyfileobj(r, f)
    print(f"  {destino}")


def campos_comuns(estilo: str, letra: str, idioma: str, modelo: str, sementes: list[int]) -> dict:
    return {"prompt": estilo, "lyrics": letra, "vocal_language": idioma, "model": modelo,
            "batch_size": len(sementes), "use_random_seed": "false",
            "seed": ",".join(map(str, sementes)), "thinking": "false",
            "inference_steps": 8, "audio_format": "wav"}


def sortear_sementes(semente: int | None, quantas: int) -> list[int]:
    primeira = random.randrange(2**31) if semente is None else semente
    return [(primeira + i) % 2**32 for i in range(quantas)]


def ler_letra(caminho: str) -> str:
    try:
        return Path(caminho).expanduser().read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as e:
        sys.exit(f"Não consegui ler a letra: {e}")


def opcoes_comuns(p: argparse.ArgumentParser):
    p.add_argument("--idioma", default="pt", help="idioma da letra (padrão: pt)")
    p.add_argument("--semente", type=int, help="semente da primeira versão (padrão: sorteada)")
    p.add_argument("--acestep", default=os.environ.get("ACESTEP_DIR", "~/dev/ACE-Step-1.5"),
                   help="pasta do ACE-Step (padrão: ACESTEP_DIR ou ~/dev/ACE-Step-1.5)")


def gerar(argv):
    p = argparse.ArgumentParser(
        description="Criar músicas novas na pegada de uma referência (ACE-Step local)",
        epilog="Para refazer um trecho: criar_musica.py refazer ARQUIVO.wav --de S --ate S")
    p.add_argument("referencia", help="áudio ou vídeo que guia o estilo")
    p.add_argument("--estilo", required=True, help="gênero, instrumentos, voz, clima")
    voz = p.add_mutually_exclusive_group(required=True)
    voz.add_argument("--letra", help="arquivo de texto com a letra")
    voz.add_argument("--instrumental", action="store_true", help="sem voz")
    p.add_argument("--versoes", type=int, default=2, choices=range(1, 9), metavar="1-8",
                   help="quantas versões gerar (padrão: 2)")
    p.add_argument("--duracao", type=float, help="segundos, de 10 a 600 (padrão: a da referência)")
    p.add_argument("--bpm", type=int, help="de 30 a 300 (padrão: o medido)")
    p.add_argument("--tom", help='ex.: "G major", "F# minor" (padrão: o estimado)')
    p.add_argument("--modelo", choices=MODELOS, default="turbo")
    p.add_argument("-o", "--saida", help="pasta de saída (padrão: musica/saida/<nome>/)")
    opcoes_comuns(p)
    a = p.parse_args(argv)

    if a.duracao is not None and not 10 <= a.duracao <= 600:
        p.error("--duracao vai de 10 a 600 segundos")
    if a.bpm is not None and not 30 <= a.bpm <= 300:
        p.error("--bpm vai de 30 a 300")
    if a.tom is not None and not re.fullmatch(r"[A-G][#b]? (major|minor)", a.tom):
        p.error('--tom deve ser como "G major" ou "F# minor"')

    referencia = Path(a.referencia).expanduser()
    nome = referencia.stem
    pasta = Path(a.saida).expanduser() if a.saida else SAIDA_PADRAO / nome
    resumo = pasta / f"{nome}.json"
    acestep = Path(a.acestep).expanduser().resolve()
    conferir_acestep(acestep)
    if resumo.exists():
        sys.exit(f"Já há uma geração em {pasta}. Use -o com outra pasta para não sobrescrever.")
    letra = "[Instrumental]" if a.instrumental else ler_letra(a.letra)

    with tempfile.TemporaryDirectory(prefix="criar-musica-") as tmp:
        wav = Path(tmp) / "referencia.wav"
        converter_para_wav(referencia, wav)
        print("Analisando a referência...")
        analise = analisar(wav, acestep)
        print(f"  duração {analise['duracao']:.1f} s, BPM {analise['bpm'] or '?'}, "
              f"tom {analise['tom'] or '?'}")

        duracao = a.duracao or min(max(analise["duracao"], 10), 600)
        bpm = a.bpm or (analise["bpm"] if 30 <= analise["bpm"] <= 300 else None)
        tom = a.tom or analise["tom"]
        sementes = sortear_sementes(a.semente, a.versoes)
        campos = campos_comuns(a.estilo, letra, a.idioma, MODELOS[a.modelo], sementes)
        campos["audio_duration"] = round(duracao, 2)
        if bpm:
            campos["bpm"] = bpm
        if tom:
            campos["key_scale"] = tom

        with Servidor(acestep, MODELOS[a.modelo]) as servidor:
            itens = gerar_na_api(servidor, campos, "reference_audio", wav)
            pasta.mkdir(parents=True, exist_ok=True)
            versoes = []
            for i, (item, semente) in enumerate(zip(itens, sementes), start=1):
                destino = pasta / f"{nome}-v{i}.wav"
                baixar(item["file"], destino)
                versoes.append({"arquivo": destino.name, "semente": semente})

    resumo.write_text(json.dumps(
        {"referencia": str(referencia.resolve()), "analise": analise, "parametros": campos,
         "versoes": versoes}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"  {resumo}")


def parametros_originais(arquivo: Path) -> dict:
    """Parâmetros do .json da geração de onde `arquivo` saiu, se ele existir."""
    nome = re.sub(r"(-v\d+)(-refeito-\d+)*$", "", arquivo.stem)
    try:
        return json.loads((arquivo.parent / f"{nome}.json").read_text(encoding="utf-8"))["parametros"]
    except (OSError, ValueError, KeyError):
        return {}


def refazer(argv):
    p = argparse.ArgumentParser(prog="criar_musica.py refazer",
                                description="Gerar de novo um trecho de um WAV")
    p.add_argument("arquivo", help="WAV gerado")
    p.add_argument("--de", type=float, required=True, help="início do trecho, em segundos")
    p.add_argument("--ate", type=float, required=True, help="fim do trecho, em segundos")
    p.add_argument("--estilo", help="padrão: o da geração original")
    p.add_argument("--letra", help="arquivo com a letra inteira (padrão: a da geração original)")
    opcoes_comuns(p)
    a = p.parse_args(argv)
    if not 0 <= a.de < a.ate:
        p.error("--de e --ate devem obedecer 0 <= de < ate")

    arquivo = Path(a.arquivo).expanduser()
    originais = parametros_originais(arquivo)
    estilo = a.estilo or originais.get("prompt")
    if not estilo:
        p.error("não achei o .json da geração; informe --estilo")
    letra = ler_letra(a.letra) if a.letra else originais.get("lyrics", "[Instrumental]")
    sementes = sortear_sementes(a.semente, 1)
    campos = campos_comuns(estilo, letra, a.idioma, originais.get("model", MODELOS["turbo"]), sementes)
    campos.update(task_type="repaint", repainting_start=a.de, repainting_end=a.ate)

    n = 1
    while (destino := arquivo.with_name(f"{arquivo.stem}-refeito-{n}.wav")).exists():
        n += 1

    acestep = Path(a.acestep).expanduser().resolve()
    conferir_acestep(acestep)
    with tempfile.TemporaryDirectory(prefix="criar-musica-") as tmp:
        wav = Path(tmp) / "origem.wav"
        converter_para_wav(arquivo, wav)
        with Servidor(acestep, campos["model"]) as servidor:
            itens = gerar_na_api(servidor, campos, "src_audio", wav)
            baixar(itens[0]["file"], destino)
    print(f"Semente: {sementes[0]}")


def extrair(argv):
    p = argparse.ArgumentParser(prog="criar_musica.py extrair",
                                description="Extrair a trilha de áudio de um vídeo (mp4 e outros)")
    p.add_argument("video", help="arquivo de vídeo")
    p.add_argument("-o", "--saida", help="arquivo de áudio de saída (padrão: <nome> ao lado do vídeo)")
    p.add_argument("--formato", choices=["wav", "mp3", "flac"], default="wav",
                   help="formato de saída (padrão: wav)")
    a = p.parse_args(argv)

    video = Path(a.video).expanduser()
    if not video.is_file():
        sys.exit(f"Vídeo não encontrado: {video}")
    if not shutil.which("ffmpeg"):
        sys.exit("ffmpeg não encontrado no PATH.")
    destino = Path(a.saida).expanduser() if a.saida else video.with_suffix(f".{a.formato}")
    codecs = {"wav": ["-c:a", "pcm_s16le"], "mp3": ["-c:a", "libmp3lame", "-q:a", "2"],
              "flac": ["-c:a", "flac"]}
    r = subprocess.run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", str(video),
                        "-vn", *codecs[a.formato], str(destino)], capture_output=True, text=True)
    if r.returncode != 0:
        sys.exit(f"ffmpeg falhou:\n{r.stderr}")
    print(f"  {destino}")


def interromper(*_):
    raise KeyboardInterrupt


if __name__ == "__main__":
    for sinal in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(sinal, interromper)
    argv = sys.argv[1:]
    try:
        if argv[:1] == ["refazer"]:
            refazer(argv[1:])
        elif argv[:1] == ["extrair"]:
            extrair(argv[1:])
        else:
            gerar(argv)
    except KeyboardInterrupt:
        sys.exit("\nInterrompido.")
