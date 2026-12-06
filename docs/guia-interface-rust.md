# Guia: como recriar o estilo das interfaces deste repositório

Receita das janelas `convert/conversor-rs` e `musica/criar-musica-rs`: Rust com
egui/eframe, visual de "mini-terminal", um binário aberto por um alias.

## 0. Caminho curto: só descrever os campos

Se a janela só precisa montar a linha de comando de um script, não escreva uma
interface: crie `interfaces/src/bin/<nome>.rs` com a lista de `Ferramenta` e
`Campo` (veja `baixar.rs`). Menu, formulário, prévia, console, perguntas do
script e cancelamento já vêm de `interfaces/src/lib.rs`. O resto deste guia é
para uma janela com comportamento próprio.

## 1. Estrutura de pastas

```
<assunto>/
  <ferramenta>.py        # o trabalho, utilizável sozinho no terminal
  <nome>-rs/
    Cargo.toml
    Cargo.lock           # versionado
    src/main.rs          # a janela inteira num arquivo
    target/              # compilado; vai para o .gitignore
```

## 2. Cargo.toml

```toml
[package]
name = "<nome>"          # vira o nome do binário e do alias
version = "0.1.0"
edition = "2021"

[dependencies]
eframe = "0.28"
egui = "0.28"
rfd = "0.14"             # diálogos nativos de abrir/salvar

[profile.release]
opt-level = 3
lto = true
strip = true
```

Copie o `Cargo.lock` de uma interface que já compila, para repetir as versões.

## 3. Anatomia da janela, de cima para baixo

1. **Menu bar** (`TopBottomPanel::top` + `egui::menu::bar`): um menu com as
   funções, que troca o painel central (`enum Aba`), e o menu **Serviço**, com
   uma brincadeira do mordomo numa `egui::Window` assinada "— A.".
2. **Título** do painel (`ui.heading`).
3. **Formulário**: uma linha `ui.horizontal` por campo; arquivo é rótulo, texto e
   botão "Procurar…". Texto de dica (`hint_text`) diz o que o vazio significa.
4. **Prévia do comando**: monoespaçada, verde `Color32::from_rgb(0, 200, 0)`
   sobre preto, começando com `$ `. Atualiza a cada quadro.
5. **Botões**: ação principal e, se demorar, "Cancelar". Quando a ação estiver
   desligada, escreva ao lado o que falta.
6. **Console**: `TextEdit::multiline` monoespaçado dentro de `ScrollArea`, com a
   saída ao vivo e, no fim, `[concluído]` ou `[falhou]`.

Textos e nomes em português.

## 4. Padrões de código

- **Uma função monta os argumentos** e serve à prévia e à execução, para a tela
  nunca mostrar um comando diferente do que roda. Passe os argumentos em lista
  para `Command`, nunca por um shell. Use `--opcao=valor`, para um texto que
  comece com `-` não ser lido como opção.
- **Nunca trave a janela**: o processo roda fora da thread da interface; uma
  thread por saída (stdout e stderr) manda linhas por um `mpsc::channel` e chama
  `ctx.request_repaint()`. O `update` esvazia o canal com `try_recv`.
- **Script Python**: rode com `PYTHONUNBUFFERED=1`, senão a saída chega só no fim.
- **Caminho do script**: `concat!(env!("CARGO_MANIFEST_DIR"), "/../x.py")`.
  Se mover a pasta do repositório, recompile.
- **Cancelar e fechar**: se o processo segura GPU, servidor ou arquivo
  temporário, mande `SIGTERM` (`kill -TERM`) e, no `on_exit`, espere ele acabar.
  Não use `SIGINT`: ele chega ignorado quando a janela é aberta em segundo plano.
  No script, trate `SIGTERM` como Ctrl+C e não deixe um `print` que falhe
  impedir a limpeza.

`musica/criar-musica-rs/src/main.rs` é o exemplo completo de tudo acima.

## 5. Compilar e criar o alias

```bash
cargo build --release --manifest-path <assunto>/<nome>-rs/Cargo.toml
```

No `~/.bashrc`, com o caminho completo do repositório:

```bash
alias <nome>='/caminho/do/repo/<assunto>/<nome>-rs/target/release/<nome>'
```

Abra um terminal novo (ou `source ~/.bashrc`).

## 6. Conferir antes de dar por pronto

- A janela abre e cada painel aparece pelo menu.
- Uma execução de verdade termina em `[concluído]`.
- Cancelar no meio e fechar a janela no meio não deixam processo para trás.
- Para testar sem tela: `Xvfb`, `openbox`, `xdotool` e `xwd`.
