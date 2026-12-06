# interfaces/

A janela comum das ferramentas de linha de comando. Um crate Rust (egui/eframe 0.28, rfd 0.14) com um
binário por assunto: cada binário só descreve os campos de cada script; o menu, o formulário, a prévia do
comando, o console, as perguntas do script e o cancelamento ficam em `src/lib.rs`.

Ficam fora daqui as janelas com comportamento próprio (`convert/conversor-rs`, `musica/criar-musica-rs`):
cada uma é um crate separado. A receita delas está em `docs/guia-interface-rust.md`.

## Arquivos

- `Cargo.toml`: dependências e o perfil `release` (`opt-level = 3`, `lto`, `strip`).
- `src/lib.rs`: a janela.
- `src/bin/<nome>.rs`: uma janela por arquivo. O nome do arquivo é o nome do binário.
- `target/`: o compilado, fora do git.

| Binário | Título | Scripts | Atalho |
|---|---|---|---|
| `analisar` | Análise | `analise/analisar_imagem.py`, `analise/procurar_escondido.py` | `analise/Analisar.desktop` |
| `baixar` | Downloads | `download/baixar_vid.py`, `download/baixar_tiktok.py`, `download/baixar_site.py` | `download/Baixar.desktop` |
| `implantacao` | Implantação segura | `seguranca/implantacao_segura.py` | `seguranca/Implantacao.desktop` |
| `instalar-windows` | Windows | `windows/instalar_windows_vm.py` | `windows/Instalar Windows.desktop` |
| `portas` | Portas e rede | `rede/portas.py` | `rede/Portas.desktop` |
| `saude` | Saúde | `receptor_saude_kdeconnect/receptor.py` | `receptor_saude_kdeconnect/Saude.desktop` |
| `transcrever` | Transcrição | `transcricao/transcrever.py`, `transcricao/transcrever_videos.py`, `transcricao/mapear_historia.py` | `transcricao/Transcrever.desktop` |
| `utilitarios` | Utilitários | `utilitarios/ssh-complete.sh` | `utilitarios/Utilitários.desktop` |
| `youtube-ia` | YouTube | `youtube/editar_video.py`, `youtube/gerar_descricao.py`, `youtube/gerar_thumbnail.py` | `youtube/YouTube IA.desktop` |

## `src/lib.rs`

- `abrir(titulo, ferramentas)`: abre a janela (860 × 720). O menu **Ferramentas** troca de ferramenta e fica
  desligado enquanto um script roda.
- `Ferramenta { nome, descricao, programa, script, campos }`: `script` é o caminho a partir da raiz do
  repositório; `programa` é quem o roda (`python3`, `bash`).
- `campo(rotulo, opcao, tipo, dica)`, `obrigatorio(...)` (sem ele preenchido o botão Rodar fica desligado e
  aparece "Falta: <rótulo>.") e `lembrado(...)` (o valor volta na próxima abertura).
- `Tipo`: `Texto`; `Arquivo`, `Pasta` e `Salvar` (texto com botão de diálogo); `Varios` (caixa de várias
  linhas, com os botões Arquivos… e Pasta…); `Escolha(&[...])` (uma opção entre várias) e `Marca` (caixa de
  marcar; a dica não aparece na tela, então o que a marca faz vai no rótulo).

## Como o campo vira argumento

Uma função só (`argumentos`) serve à prévia e à execução: a tela nunca mostra um comando diferente do que
roda. Os argumentos saem na ordem dos campos.

- Valor vazio: o campo não manda nada.
- `Marca` marcada: só a opção (`--tor`).
- `Varios`: um argumento posicional por linha; a opção do campo não é usada.
- Opção vazia: o valor vai como argumento posicional.
- Opção longa (`--opcao`): `--opcao=valor`, num argumento só.
- Opção curta (`-o`): dois argumentos, `-o` e o valor.
- `Escolha`: a primeira opção é a inicial. A opção vazia aparece como "padrão" e não manda nada: o padrão é
  o do script.

## Execução

- O script roda num pseudoterminal (`pty.spawn`), com a pasta pessoal como pasta atual e
  `PYTHONUNBUFFERED=1`. Por isso as perguntas dele, e a senha do sudo, são respondidas na linha
  **Responder**; ela esconde o texto quando a última linha da saída tem "senha" ou "password".
- O caminho do repositório entra no binário na compilação (`CARGO_MANIFEST_DIR`). Moveu a pasta do
  repositório: recompile.
- Console: tira as sequências ANSI, trata o `\r` das barras de progresso e guarda os últimos 150 000 bytes
  quando passa de 200 000. Termina com `[concluído]` ou `[falhou]`, pelo código de saída.
- **Cancelar**: o primeiro clique manda um Ctrl+C ao pseudoterminal, para o script limpar o que criou; o
  segundo mata o processo. Fechar a janela no meio cancela, espera até 20 s e então mata.
- Campos lembrados: `~/.config/interfaces/<título>.txt`, uma linha `rótulo=valor` cada. O valor se repete
  nos campos lembrados de mesmo rótulo das outras ferramentas da janela.

## Contrato com os scripts

- Lista com botões: a linha de saída `@item<TAB>texto<TAB>Botão<TAB>arg␟arg<TAB>Botão…` (argumentos
  separados por `\x1f`) vira uma linha da lista em vez de ir ao console. Cada botão roda o mesmo script com
  aqueles argumentos. A lista some ao rodar pelo formulário ou trocar de ferramenta.
- Linha da lista com `SUSPEITO` fica vermelha; com `ATENÇÃO`, amarela.
- Cancelar chega ao script como Ctrl+C (SIGINT): é nele que o script limpa o que criou.

## Espelhos

- Mudou opção, padrão ou significado de opção num script → mude o campo no `src/bin/<nome>.rs` dele e
  recompile. A dica do campo descreve o comportamento do script: se ele muda, ela muda.
- Mudou o nome de um binário → mude o `Exec=` do atalho `.desktop` da pasta do script.
- Mudou o título passado a `abrir()` → o arquivo de campos lembrados muda de nome e os valores antigos
  deixam de ser lidos.
- Binário novo → atalho `.desktop` na pasta dos scripts que ele chama (regra do `CLAUDE.md`) e linha nova
  na tabela acima.

## Compilar

```bash
cargo build --release --manifest-path interfaces/Cargo.toml
```

Um binário só: acrescente `--bin <nome>`. Os atalhos abrem `interfaces/target/release/<nome>`: mudança no
código só chega à janela depois de compilar em `release`.

## Testes

Não há teste automatizado neste crate.
