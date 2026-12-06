# Plano — Espaço: onde foi o disco (tree + IA local)

Janela no estilo do TreeSize para achar o que mais ocupa uma pasta. Quem mede é o comando `tree`; a tela é
toda em caracteres (árvore, barras e faixa-mapa clicáveis) nas cores do Alfred. O botão direito numa pasta
pede à IA local (Ollama) um veredito: algum processo ou programa usa isto? A ferramenta só lê: não apaga
nem move nada.

Este documento é a referência para todas as fases. Cada fase lê este arquivo antes de começar e registra
aqui o que mediu ou decidiu.

## 1. Decisões

| ID | Tema | Decisão | Status |
|----|------|---------|--------|
| E1 | Local | `utilitarios/`. | Decidido (06/12/2026) |
| E2 | Quem mede | O comando `tree` (`--du -J`), não o `du` nem leitura própria. | Decidido (06/12/2026) |
| E3 | Base da IA | Tree da pasta mais fatos coletados antes: processos com arquivo aberto ali, pacote dono e data da última mudança. | Decidido (06/12/2026) |
| E4 | Construção | Script Python (`espaco.py`, usável sozinho no terminal) mais janela Rust própria (`espaco-rs`), como manda o `docs/guia-interface-rust.md`. | Decidido (06/12/2026) |
| E5 | Tela | Empilhada: árvore com barras, faixa-mapa proporcional (clique entra na pasta) e veredito embaixo. | Decidido (06/12/2026) |
| E6 | Nome | `espaco`: `espaco.py`, binário `espaco`, atalho `Espaço.desktop`. | Decidido (06/12/2026) |
| E7 | `tree` ausente | A ferramenta instala. Leitura minha de "a biblioteca mais segura": o gerenciador oficial do sistema (`apt-get`, `dnf`, `pacman`, `zypper`; `brew` no macOS). Nunca `curl \| sh` nem binário avulso. Na janela a senha vai pelo diálogo do sistema (`pkexec`); no terminal, `sudo`. | Decidido (06/12/2026) |
| E8 | Visual | Cores do Alfred (direção A · Gravata): fundo `#16181b`, painel `#1f2226`, linha `#292d32`, texto `#ece9e2`, texto fraco `#b1b5bb`, destaque `#cfae67`, verde `#7fd69a`. | Decidido (06/12/2026); os valores saíram do desenho do Alfred |
| E9 | Só leitura | Nenhum botão de apagar ou mover. | Decidido (06/12/2026) |
| E10 | Fato vence a IA | Quem decide `EM USO` é o código (há processo com arquivo aberto). A IA escreve o que a pasta é e o motivo; nunca rebaixa um fato. | Decidido (06/12/2026) |
| E11 | IA só local | Ollama em `localhost:11434`. Modelo de nuvem do Ollama (nome terminado em `cloud`) é recusado: a lista de arquivos é dado pessoal. | Decidido (06/12/2026) |
| E12 | Modelo na GPU | Fica carregado entre um clique e outro (padrão do Ollama); é descarregado ao fechar a janela e no fim do `avaliar` pelo terminal. | Decidido (06/12/2026) |
| E13 | Fonte | Monoespaçada em tudo. Não embute a Newsreader do Alfred. | Decidido (06/12/2026) |
| E14 | Progresso real | Um `tree` por subpasta da raiz, em sequência: a barra anda a cada subpasta e o cancelar age entre elas. | Decidido (06/12/2026) |
| E15 | Sem sudo | O escaneamento roda como você. Pasta sem permissão aparece marcada, sem tamanho. | Decidido (06/12/2026) |

## 2. Suposições (corrigir se estiver errado)

- Tamanho é o aparente (`tree --du`): arquivo esparso e hardlink repetido contam cheio. Pode diferir do `du` e
  do `df`.
- Não atravessa para outro disco montado dentro da pasta (`tree -x`) nem segue link simbólico.
- Arquivos soltos de uma pasta viram uma linha só, `[N arquivos]`, como no TreeSize.
- Sem modelo preenchido, o botão direito mostra só os fatos, sem veredito.
- Sem root, processos de outros usuários não são visíveis: o veredito diz isso em vez de afirmar "sem uso".
- macOS: processos pelo `lsof`; pacote dono não é consultado. Nada disso foi testado em macOS.

## 3. Máquina (06/12/2026)

- `tree` v2.3.1 em `/usr/bin/tree`. `tree --du -J -L 2 docs/` devolveu o tamanho somado da pasta e uma
  entrada por linha.
- `tree --du` com `-L` subconta: no teste, uma pasta de 149 bytes apareceu com 80. Por isso o script nunca
  usa `-L` e lê a árvore inteira.
- O `tree` sai com código 0 mesmo com pasta sem permissão; o erro vem dentro do JSON.

| Medição (06/12/2026) | Pasta | Tempo | Pico de memória |
|---|---|---|---|
| `tree --du -J -a -x -D` direto | este repositório: 3 290 pastas, 15 970 arquivos, 8,6 GB | 0,2 a 0,5 s | 14 MB |
| `espaco.py escanear --janela` | o mesmo | 0,3 s | 25 MB |

- Não medido ainda: pasta com milhões de arquivos (fica fora do repositório); se a fonte monoespaçada do
  egui tem `▸ ▾ █ ░` e os traços de caixa; o veredito com um modelo de verdade (os testes usam um Ollama
  falso).

## 4. Arquitetura

```
utilitarios/
  espaco.py          o trabalho; só biblioteca padrão
  espaco-rs/         a janela (eframe/egui 0.28, rfd 0.14): Cargo.toml, Cargo.lock, src/main.rs
  Espaço.desktop     abre espaco-rs/target/release/espaco
  testes/            test_espaco.py (unittest) e um Ollama falso
  about.md           novo: a pasta ainda não tem
```

### `espaco.py`

- `espaco.py [pasta]`: pergunta a pasta se faltar e imprime a árvore com barras no terminal.
- `espaco.py escanear --janela <pasta>`: uma linha por pasta para a janela, na ordem em que o `tree` entrega.
  Abertura: tamanho total e nome. Fecho: quantidade e soma dos arquivos soltos e a mudança mais recente.
  Entre as subpastas da raiz, uma linha de progresso (`k de n`).
- `espaco.py avaliar <pasta> [--llm <modelo>]`: coleta os fatos, imprime, e com modelo pede o veredito.
- `espaco.py instalar`: instala o `tree` (E7). `escanear` sem `tree` sai com uma linha que a janela reconhece.
- Leitura do `tree`: `tree --du -J -a -x -D --timefmt=%s --noreport`, linha a linha, cada linha passada ao
  `json` (nome com aspas, tab ou quebra de linha não quebra). Nunca carrega a saída inteira na memória.
- Fatos: Linux lê `/proc/<pid>/cwd`, `exe`, `fd/*` e `maps`; pacote dono por `dpkg -S`, `rpm -qf` ou
  `pacman -Qo`, o que existir.
- Veredito, no molde do `rede/portas.py` (`stream` e `think` desligados, temperatura 0,2):
  `<o que é> — <EM USO | DE PROGRAMA INSTALADO | SEM USO APARENTE | DESCONHECIDO>: <motivo curto>`.
  A IA recebe os dois primeiros níveis da pasta, do maior para o menor, até 6 000 caracteres, mais os fatos.
- Cancelar: `SIGTERM` tratado como Ctrl+C; o `tree` filho morre junto.

### `espaco-rs`

De cima para baixo, tudo em texto monoespaçado:

1. Menu **Serviço** (a brincadeira do mordomo, assinada "— A.").
2. Pasta, **Procurar…**, **Escanear**, **Cancelar**, **Modelo da LLM** (pasta e modelo lembrados).
3. Prévia do comando, começando com `$ `, igual ao que roda.
4. Caminho clicável (`/home/netto ▸ dev`): clique sobe.
5. Árvore: `▸`/`▾`, nome, tamanho, barra e percentual do pai. Clique abre e fecha; duplo clique entra.
   Botão direito: **Perguntar à IA: isto é usado?**
6. Faixa-mapa: um bloco por filho, largura proporcional. Clique entra.
7. Veredito: fatos e resposta, ao vivo.

O processo roda fora da thread da tela (canal `mpsc` e `request_repaint`), a lista só desenha as linhas
visíveis, e fechar a janela no meio encerra o script e espera.

## 5. Fases

| Fase | Entrega | Depende de | Modelo | Esforço | Pronto quando |
|------|---------|------------|--------|---------|---------------|
| F1 Script | `espaco.py` e `testes/` | — | médio | médio | `python3 -m unittest` em `utilitarios/testes` passa (pasta sem permissão, pasta vazia, nome com tab e quebra de linha, `tree` ausente, processo com arquivo aberto vira `EM USO`, modelo `cloud` recusado, Ollama falso); `python3 utilitarios/espaco.py docs/` mostra o mesmo total de `tree --du docs/`; tempo e memória numa pasta grande anotados na seção 3. |
| F2 Janela | `espaco-rs`, `Espaço.desktop`, linha no `.gitignore` | F1 | médio | médio | `cargo build --release` sem aviso; janela de verdade abre pelo atalho, escaneia uma pasta real, abre, entra pelo mapa, sobe pelo caminho e mostra o veredito do botão direito; cancelar e fechar no meio não deixam `tree` nem `python3` para trás (`pgrep`). |
| F3 Documentos e revisão | `utilitarios/about.md`, entrada no `README.md` com imagem, paleta do Alfred no `docs/guia-interface-rust.md`, `/code-review` | F2 | pequeno | baixo | os três documentos descrevem o código como ficou; achados do review corrigidos ou anotados aqui. |

Sem paralelismo: a F2 depende do contrato de saída da F1. Commit só com pedido.

| Fase | Situação |
|------|----------|
| F1 | Feita em 06/12/2026: 57 testes passam; total de `docs/` igual ao do `tree` (149 849 bytes). O contrato das linhas `@` está no `about.md`. |
| F2 | A fazer |
| F3 | A fazer (o `about.md` já nasceu na F1, com o script) |

## 6. Fora do MVP

- Apagar, mover ou abrir a pasta no gerenciador de arquivos.
- Escanear como root; tamanho ocupado em blocos; exportar relatório.
- Virar ferramenta do Alfred.

## 7. Riscos

- O `tree --du` monta a árvore inteira na memória antes de imprimir: pasta com milhões de arquivos pesa.
  E14 limita o pico a uma subpasta por vez; a F1 mede.
- O formato "uma entrada por linha" do JSON é do `tree` 2.x. Linha que o `json` não lê encerra o
  escaneamento com erro claro, em vez de tamanho errado.
- `SEM USO APARENTE` não é "pode apagar": processo de outro usuário e uso futuro não aparecem. O texto do
  veredito diz o que não foi possível ver.
- A IA pode inventar: o prompt pede "desconhecido" na dúvida e os fatos são decididos pelo código (E10).
- Se a fonte do egui não tiver `▸ ▾ █ ░`, a F2 troca por `+ - # .`.
