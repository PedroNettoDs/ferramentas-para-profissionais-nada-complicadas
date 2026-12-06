#!/usr/bin/env python3
"""Janela única que reúne os conversores da pasta, com menu bar para escolher
qual rodar. Cada item do menu troca a área central para um painel estilo
mini-terminal: você aponta o arquivo, ajusta as opções, vê uma prévia do
comando e do tamanho estimado, e só então roda a conversão (a saída do
ffmpeg aparece ao vivo, como num terminal).

Uso:
    python3 conversor.py

Requer: ffmpeg/ffprobe e PyQt6 (sudo apt install ffmpeg python3-pyqt6).
"""
import json
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

try:
    from PyQt6.QtCore import QObject, Qt, pyqtSignal
    from PyQt6.QtGui import QAction, QFont
    from PyQt6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDoubleSpinBox,
                                 QFileDialog, QFormLayout, QGroupBox, QHBoxLayout,
                                 QLabel, QLineEdit, QMainWindow, QMessageBox, QPushButton,
                                 QSpinBox, QStackedWidget, QTextEdit, QVBoxLayout, QWidget)
except ImportError:
    sys.exit("PyQt6 não encontrado. Rode: sudo apt install python3-pyqt6")

PASTA = Path(__file__).resolve().parent
FONTE_TERMINAL = "monospace"


def formatar_tamanho(n):
    n = float(n)
    for unidade in ("B", "KB", "MB", "GB"):
        if n < 1024 or unidade == "GB":
            break
        n /= 1024
    texto = f"{n:.0f}" if unidade == "B" else f"{n:.1f}".replace(".", ",")
    return f"{texto} {unidade}"


def duracao_video(caminho):
    cmd = ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
           "stream=duration:format=duration", "-of", "json", str(caminho)]
    dados = json.loads(subprocess.run(cmd, capture_output=True, text=True, check=True).stdout)
    s, f = (dados.get("streams") or [{}])[0], dados.get("format", {})
    return float(s.get("duration") or f.get("duration") or 0)


class Sinais(QObject):
    linha = pyqtSignal(str)
    concluido = pyqtSignal(int, float)
    estimativa = pyqtSignal(str)


class PainelBase(QWidget):
    """Base dos painéis: área de formulário + prévia do comando + mini-terminal."""

    def __init__(self, titulo, script):
        super().__init__()
        self.script = PASTA / script
        self.sinais = Sinais()
        self.sinais.linha.connect(self._escrever)
        self.sinais.concluido.connect(self._conversao_concluida)
        self.sinais.estimativa.connect(self._mostrar_estimativa)
        self._proc = None

        raiz = QVBoxLayout(self)
        raiz.addWidget(QLabel(f"<b>{titulo}</b>"))

        self.form_area = QVBoxLayout()
        raiz.addLayout(self.form_area)

        self.lbl_cmd = QLabel("")
        self.lbl_cmd.setFont(QFont(FONTE_TERMINAL))
        self.lbl_cmd.setWordWrap(True)
        self.lbl_cmd.setStyleSheet("color: #0a0; background: #000; padding: 6px;")
        raiz.addWidget(self.lbl_cmd)

        linha_botoes = QHBoxLayout()
        self.btn_estimar = QPushButton("Prever tamanho")
        self.btn_estimar.clicked.connect(self.estimar)
        self.btn_rodar = QPushButton("Converter")
        self.btn_rodar.clicked.connect(self.rodar)
        self.lbl_estimativa = QLabel("Tamanho previsto: —")
        linha_botoes.addWidget(self.btn_estimar)
        linha_botoes.addWidget(self.btn_rodar)
        linha_botoes.addWidget(self.lbl_estimativa, 1)
        raiz.addLayout(linha_botoes)

        self.console = QTextEdit(readOnly=True)
        self.console.setFont(QFont(FONTE_TERMINAL))
        self.console.setStyleSheet("background: #000; color: #ddd;")
        self.console.setMinimumHeight(220)
        raiz.addWidget(self.console, 1)

    # -------------------------------------------------- a implementar na subclasse
    def argumentos(self):
        raise NotImplementedError

    def arquivo_saida(self):
        raise NotImplementedError

    def atualizar_comando(self):
        args = self.argumentos()
        self.lbl_cmd.setText("$ python3 " + " ".join([self.script.name, *map(str, args)]))

    # ------------------------------------------------------------------ execução
    def _escrever(self, texto):
        self.console.append(texto)

    def _rodar_processo(self, args):
        self.console.clear()
        self.console.append("$ python3 " + " ".join([self.script.name, *map(str, args)]))
        inicio = time.monotonic()
        try:
            proc = subprocess.Popen([sys.executable, str(self.script), *map(str, args)],
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                    text=True, bufsize=1,
                                    env={"SCRIPT_ENV_ATIVO": "1", **__import__("os").environ})
        except OSError as e:
            self.sinais.linha.emit(f"Erro ao iniciar: {e}")
            return
        self._proc = proc

        def trabalho():
            for linha in proc.stdout:
                self.sinais.linha.emit(linha.rstrip())
            proc.wait()
            self.sinais.concluido.emit(proc.returncode, time.monotonic() - inicio)

        threading.Thread(target=trabalho, daemon=True).start()

    def rodar(self):
        if self._proc:
            return
        self.btn_rodar.setEnabled(False)
        self.btn_estimar.setEnabled(False)
        self._rodar_processo(self.argumentos())

    def _conversao_concluida(self, codigo, segundos):
        self._proc = None
        self.btn_rodar.setEnabled(True)
        self.btn_estimar.setEnabled(True)
        if codigo == 0:
            self.sinais.linha.emit(f"\n[concluído em {segundos:.1f}s]")
        else:
            self.sinais.linha.emit(f"\n[falhou, código {codigo}]")

    def _mostrar_estimativa(self, texto):
        self.lbl_estimativa.setText(texto)

    def escolher_arquivo(self, campo, filtro, titulo="Abrir arquivo"):
        caminho, _ = QFileDialog.getOpenFileName(self, titulo, str(Path.home()), filtro)
        if caminho:
            campo.setText(caminho)

    def escolher_destino(self, campo, filtro, titulo="Salvar como"):
        caminho, _ = QFileDialog.getSaveFileName(self, titulo, campo.text() or str(Path.home()),
                                                  filtro)
        if caminho:
            campo.setText(caminho)


class PainelVideoGif(PainelBase):
    def __init__(self):
        super().__init__("Vídeo → GIF", "video_para_gif.py")

        self.ed_video = QLineEdit()
        self.ed_video.textChanged.connect(self._video_mudou)
        btn_video = QPushButton("Procurar…")
        btn_video.clicked.connect(lambda: self.escolher_arquivo(
            self.ed_video, "Vídeos (*.mp4 *.mkv *.mov *.webm *.avi *.m4v);;Todos (*)"))
        linha_video = QHBoxLayout()
        linha_video.addWidget(self.ed_video, 1)
        linha_video.addWidget(btn_video)

        self.ed_saida = QLineEdit()
        btn_saida = QPushButton("Salvar como…")
        btn_saida.clicked.connect(lambda: self.escolher_destino(self.ed_saida, "GIF (*.gif)"))
        linha_saida = QHBoxLayout()
        linha_saida.addWidget(self.ed_saida, 1)
        linha_saida.addWidget(btn_saida)

        self.sp_fps = QSpinBox()
        self.sp_fps.setRange(1, 60)
        self.sp_fps.setValue(15)
        self.sp_largura = QSpinBox()
        self.sp_largura.setRange(0, 4096)
        self.sp_largura.setValue(720)
        self.sp_largura.setSpecialValueText("original")
        self.sp_inicio = QDoubleSpinBox()
        self.sp_inicio.setRange(0, 100000)
        self.sp_inicio.setSuffix(" s")
        self.sp_duracao = QDoubleSpinBox()
        self.sp_duracao.setRange(0, 100000)
        self.sp_duracao.setSpecialValueText("até o fim")
        self.sp_duracao.setSuffix(" s")
        self.chk_sem_loop = QCheckBox("Tocar só uma vez (sem loop)")

        form = QFormLayout()
        form.addRow("Vídeo de entrada:", linha_video)
        form.addRow("GIF de saída:", linha_saida)
        form.addRow("FPS:", self.sp_fps)
        form.addRow("Largura (px):", self.sp_largura)
        form.addRow("Início do trecho:", self.sp_inicio)
        form.addRow("Duração do trecho:", self.sp_duracao)
        form.addRow(self.chk_sem_loop)
        grupo = QGroupBox("Opções")
        grupo.setLayout(form)
        self.form_area.addWidget(grupo)

        for w in (self.sp_fps, self.sp_largura, self.sp_inicio, self.sp_duracao):
            w.valueChanged.connect(self.atualizar_comando)
        self.chk_sem_loop.toggled.connect(self.atualizar_comando)
        self.ed_saida.textChanged.connect(self.atualizar_comando)
        self.atualizar_comando()

    def _video_mudou(self, texto):
        caminho = Path(texto).expanduser()
        if caminho.is_file() and not self.ed_saida.text():
            self.ed_saida.setText(str(caminho.with_suffix(".gif")))
        self.atualizar_comando()

    def argumentos(self):
        args = [self.ed_video.text() or "ARQUIVO.mp4"]
        if self.ed_saida.text():
            args += ["-o", self.ed_saida.text()]
        args += ["--fps", self.sp_fps.value(), "--largura", self.sp_largura.value()]
        if self.sp_inicio.value() > 0:
            args += ["--inicio", self.sp_inicio.value()]
        if self.sp_duracao.value() > 0:
            args += ["--duracao", self.sp_duracao.value()]
        if self.chk_sem_loop.isChecked():
            args.append("--sem-loop")
        return args

    def arquivo_saida(self):
        return Path(self.ed_saida.text()) if self.ed_saida.text() else None

    def estimar(self):
        video = Path(self.ed_video.text()).expanduser()
        if not video.is_file():
            QMessageBox.warning(self, "Vídeo não encontrado", f"Arquivo inválido:\n{video}")
            return
        self.lbl_estimativa.setText("calculando…")
        inicio_corte = self.sp_inicio.value()
        duracao_pedida = self.sp_duracao.value()
        fps, largura = self.sp_fps.value(), self.sp_largura.value()

        def trabalho():
            try:
                total = duracao_video(video)
            except (subprocess.CalledProcessError, json.JSONDecodeError, OSError) as e:
                self.sinais.estimativa.emit(f"Erro ao ler vídeo: {e}")
                return
            duracao_real = duracao_pedida if duracao_pedida > 0 else max(0.0, total - inicio_corte)
            amostra = min(2.0, duracao_real) if duracao_real > 0 else 0
            if amostra <= 0:
                self.sinais.estimativa.emit("Trecho inválido")
                return
            escala = f",scale={largura}:-1:flags=lanczos" if largura > 0 else ""
            filtro = (f"fps={fps}{escala},split[a][b];[a]palettegen=stats_mode=diff[p];"
                      "[b][p]paletteuse=dither=bayer:bayer_scale=5:diff_mode=rectangle")
            cmd = ["ffmpeg", "-v", "error", "-ss", f"{inicio_corte:.3f}", "-t", f"{amostra:.3f}",
                   "-i", str(video), "-vf", filtro, "-loop", "0", "-f", "gif", "pipe:1"]
            r = subprocess.run(cmd, capture_output=True)
            if r.returncode != 0 or not r.stdout:
                self.sinais.estimativa.emit("Não foi possível estimar")
                return
            estimado = int(len(r.stdout) * duracao_real / amostra)
            self.sinais.estimativa.emit(
                f"Tamanho previsto: ≈ {formatar_tamanho(estimado)} (trecho de {duracao_real:.1f}s)")

        threading.Thread(target=trabalho, daemon=True).start()


class PainelWebp(PainelBase):
    FORMATOS = {"PNG": "png", "JPEG": "jpeg", "GIF (animado)": "gif"}

    def __init__(self):
        super().__init__("WEBP → Imagem", "webp_para_imagem.py")

        self.ed_imagem = QLineEdit()
        self.ed_imagem.textChanged.connect(self._imagem_mudou)
        btn_imagem = QPushButton("Procurar…")
        btn_imagem.clicked.connect(lambda: self.escolher_arquivo(
            self.ed_imagem, "WEBP (*.webp);;Todos (*)"))
        linha_imagem = QHBoxLayout()
        linha_imagem.addWidget(self.ed_imagem, 1)
        linha_imagem.addWidget(btn_imagem)

        self.cb_formato = QComboBox()
        for nome in self.FORMATOS:
            self.cb_formato.addItem(nome)
        self.cb_formato.currentIndexChanged.connect(self._formato_mudou)

        self.ed_saida = QLineEdit()
        btn_saida = QPushButton("Salvar como…")
        btn_saida.clicked.connect(lambda: self.escolher_destino(self.ed_saida, "Todos (*)"))
        linha_saida = QHBoxLayout()
        linha_saida.addWidget(self.ed_saida, 1)
        linha_saida.addWidget(btn_saida)

        form = QFormLayout()
        form.addRow("WEBP de entrada:", linha_imagem)
        form.addRow("Formato de saída:", self.cb_formato)
        form.addRow("Arquivo de saída:", linha_saida)
        grupo = QGroupBox("Opções")
        grupo.setLayout(form)
        self.form_area.addWidget(grupo)

        self.ed_saida.textChanged.connect(self.atualizar_comando)
        self.atualizar_comando()

    def _extensao(self):
        return {"png": ".png", "jpeg": ".jpg", "gif": ".gif"}[self.FORMATOS[self.cb_formato.currentText()]]

    def _imagem_mudou(self, texto):
        caminho = Path(texto).expanduser()
        if caminho.is_file():
            self.ed_saida.setText(str(caminho.with_suffix(self._extensao())))
        self.atualizar_comando()

    def _formato_mudou(self):
        if self.ed_imagem.text():
            caminho = Path(self.ed_imagem.text()).expanduser()
            self.ed_saida.setText(str(caminho.with_suffix(self._extensao())))
        self.atualizar_comando()

    def argumentos(self):
        formato = self.FORMATOS[self.cb_formato.currentText()]
        args = [self.ed_imagem.text() or "ARQUIVO.webp", "--formato", formato]
        if self.ed_saida.text():
            args += ["-o", self.ed_saida.text()]
        return args

    def arquivo_saida(self):
        return Path(self.ed_saida.text()) if self.ed_saida.text() else None

    def estimar(self):
        imagem = Path(self.ed_imagem.text()).expanduser()
        if not imagem.is_file():
            QMessageBox.warning(self, "Imagem não encontrada", f"Arquivo inválido:\n{imagem}")
            return
        self.lbl_estimativa.setText("calculando…")
        destino_tmp = PASTA / f".estimativa_tmp{self._extensao()}"

        def trabalho():
            sys.path.insert(0, str(PASTA))
            from webp_para_imagem import converter
            try:
                converter(imagem, destino_tmp)
            except Exception as e:
                self.sinais.estimativa.emit(f"Não foi possível estimar: {e}")
                return
            tamanho = destino_tmp.stat().st_size
            destino_tmp.unlink(missing_ok=True)
            self.sinais.estimativa.emit(f"Tamanho previsto: {formatar_tamanho(tamanho)} (exato)")

        threading.Thread(target=trabalho, daemon=True).start()


class Janela(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Conversor")
        self.resize(820, 640)

        self.pilha = QStackedWidget()
        self.setCentralWidget(self.pilha)
        self.painel_video = PainelVideoGif()
        self.painel_webp = PainelWebp()
        self.pilha.addWidget(self.painel_video)
        self.pilha.addWidget(self.painel_webp)

        menu = self.menuBar().addMenu("Conversões")
        acao_video = QAction("Vídeo → GIF", self)
        acao_video.triggered.connect(lambda: self.pilha.setCurrentWidget(self.painel_video))
        acao_webp = QAction("WEBP → Imagem", self)
        acao_webp.triggered.connect(lambda: self.pilha.setCurrentWidget(self.painel_webp))
        menu.addAction(acao_video)
        menu.addAction(acao_webp)

        menu_servico = self.menuBar().addMenu("Serviço")
        acao_cafe = QAction("Trazer o café, Mestre Netto?", self)
        acao_cafe.triggered.connect(self._servico)
        menu_servico.addAction(acao_cafe)

    def _servico(self):
        QMessageBox.information(
            self, "Mordomia",
            "Infelizmente, senhor, meus talentos se limitam a paletas de GIF e "
            "conversão de imagens — o café continua sendo trabalho seu.\n\n"
            "— A.")


def main():
    for ferramenta in ("ffmpeg", "ffprobe"):
        if not shutil.which(ferramenta):
            sys.exit(f"{ferramenta} não encontrado. Rode: sudo apt install ffmpeg")
    app = QApplication(sys.argv)
    janela = Janela()
    janela.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
