# conversor

Janela que reúne os conversores da pasta `convert/` num só executável, em
vez de ficar chamando script por script no terminal. Existem duas versões:
a original em Python/PyQt6 (`conversor.py`) e a reescrita em Rust/egui
(`conversor-rs/`), que é a atual.

## conversor-rs/ (Rust, versão atual)

Reescrita pedida depois da versão Python: linguagem compilada, leve, nativa
em Linux e macOS, sem precisar de interpretador, venv ou `pip install` na
máquina do usuário.

- **Como as dependências se resolvem**: é um binário Rust. As bibliotecas
  (crates: `eframe`/`egui` para a janela, `image` para decodificar/codificar
  WEBP·PNG·JPEG·GIF, `rfd` para os diálogos nativos de abrir/salvar arquivo)
  estão listadas em `conversor-rs/Cargo.toml` e o `cargo` baixa e compila
  tudo por conta própria no primeiro `cargo build`/`cargo run` — não tem
  passo manual de instalar lib nenhuma, só precisa ter o Rust instalado
  (`cargo`/`rustc`).
- **A única dependência que o Rust não resolve**: o painel Vídeo → GIF
  chama o binário `ffmpeg`/`ffprobe` do sistema (não existe crate Rust que
  substitua decodificar vídeo com a mesma robustez). Se não achar o
  `ffmpeg`, a janela mostra um aviso vermelho com o comando certo pro SO
  (`sudo apt install ffmpeg` no Linux, `brew install ffmpeg` no macOS).
- **WEBP → Imagem não usa ffmpeg**: usa a crate `image` direto no processo,
  decodificando os quadros do WEBP (estático ou animado) e salvando como
  PNG, JPEG (com fundo branco por trás do alpha) ou GIF (mantendo a
  animação). Isso evita um bug real que apareceu na versão anterior: o
  decoder nativo de WEBP do ffmpeg instalado não entende os chunks `ANIM`/
  `ANMF` de WEBP animado e falha com "image data not found" — a crate
  `image` (via `image-webp`, pura em Rust) decodifica esses arquivos sem
  problema.
- **Menu bar**: "Conversões" troca a área central entre os painéis
  **Vídeo → GIF** e **WEBP → Imagem**; "Serviço" é o mordomo de plantão.
- **Painéis**: campo de arquivo com "Procurar…", opções de conversão, uma
  linha verde-sobre-preto mostrando o que vai rodar (o comando ffmpeg de
  verdade no painel de vídeo; entrada/saída/formato no painel de WEBP, que
  não é um comando de shell porque roda dentro do próprio processo),
  botão "Prever tamanho" (não trava a janela: roda numa thread e manda o
  resultado por um canal) e botão "Converter" com a saída ao vivo
  (stdout/stderr do ffmpeg, linha a linha) num console preto.

### Uso

```
cd conversor-rs
cargo run --release
```

Gera o binário em `conversor-rs/target/release/conversor`; depois de
compilado uma vez, pode rodar direto esse binário sem precisar do `cargo`
de novo. Requer Rust (`cargo`/`rustc`) e `ffmpeg`/`ffprobe` no `PATH` para
o painel de vídeo.

## conversor.py (Python/PyQt6, versão anterior)

Mantido na pasta por histórico. Mesma ideia (menu bar + painéis estilo
mini-terminal), mas em Python: usa `subprocess` pra chamar
`video_para_gif.py` e `webp_para_imagem.py` de verdade, com
`SCRIPT_ENV_ATIVO=1` pra pular o `.env` temporário de cada script (o
PyQt6 já cobre as dependências da janela). `webp_para_imagem.py` também
foi corrigido pra usar Pillow em vez de ffmpeg, pelo mesmo motivo do bug
de WEBP animado acima.

```
python3 conversor.py
```

Requer `ffmpeg`/`ffprobe` e PyQt6 (`sudo apt install ffmpeg python3-pyqt6`).

## Por que não só usar os scripts no terminal?

Podia. Mas aí não teria o menu "Serviço".
