# utilitarios/ — ferramentas pequenas da máquina

Utilitários do dia a dia que não pertencem a outro assunto: o autocomplete do ssh e o Espaço (onde foi o
disco). O plano do Espaço, com as decisões E1–E15, está no `PLANO.md`.

## Arquivos

### `ssh-complete.sh`
Liga ou desliga no `~/.zshrc` o autocomplete de usuário e host do ssh (`status`, `on`, `off`). Janela:
`interfaces/src/bin/utilitarios.rs`; atalho: `Utilitários.desktop`.

### `espaco.py`
Mede uma pasta com o `tree` e mostra o que mais ocupa. Só lê: não apaga nem move nada. Só biblioteca padrão.

- `espaco.py [pasta] [--nivel N]`: árvore com barras no terminal (2 níveis por padrão; as 10 maiores linhas
  de cada pasta, o resto vira `… mais N`). Sem pasta, pergunta.
- `espaco.py escanear --janela <pasta>`: as linhas `@` do contrato abaixo.
- `espaco.py avaliar <pasta> [--llm M] [--janela]`: os fatos da pasta e, com modelo, o veredito da IA local.
- `espaco.py instalar`: instala o `tree`.
- `espaco.py descarregar --llm M`: tira o modelo da memória do Ollama.

Como mede (`varrer`):
- Um `tree --du -J -a -x -D --timefmt=%s --noreport` por subpasta da pasta medida, em sequência: é o que dá
  progresso real. Os arquivos soltos da pasta medida são somados pelo próprio script (`lstat`).
- A saída do `tree` é lida linha a linha (`eventos`), uma entrada por linha, cada uma passada ao `json`: a
  saída inteira nunca fica na memória. Linha que o `json` não lê encerra com erro, em vez de tamanho errado.
- Nunca usa `-L`: com `--du` ele subconta as pastas.
- Tamanho é o aparente, como o `tree --du` soma: inclui o tamanho do próprio diretório, e hardlink repetido
  conta de novo. O total é igual ao de `tree --du -a <pasta>`.
- Só as pastas viram nó; os arquivos de cada pasta viram uma soma (`[N arquivos]`). A data de mudança mais
  recente sobe até a pasta medida.
- Não segue link simbólico. Subpasta em outro disco não é medida (motivo `outro disco`); pasta que não abre
  fica com o motivo `sem permissão` e só o tamanho do diretório.

Como avalia (`cmd_avaliar`):
- Fatos: processos com arquivo dentro da pasta (aberto, mapeado na memória ou o próprio executável; no Linux
  pelo `/proc`, no macOS pelo `lsof -Fpcn`), pacote dono (`dpkg -S`, `rpm -qf` ou `pacman -Qo`, o primeiro
  que existir) e a mudança mais recente. A pasta atual de um processo não conta como uso, nem o próprio
  script. Sem root, os processos de outros usuários não abrem: a linha dos fatos diz quantos ficaram de fora.
- Estado: `EM USO` se há processo; senão `DE PROGRAMA INSTALADO` se há pacote dono. Esses dois são decididos
  pelo código e a IA só explica. Sem nenhum dos dois, a IA escolhe entre `SEM USO APARENTE` e
  `DESCONHECIDO`; estado fora da lista vira `DESCONHECIDO`, e resposta fora do formato não vira veredito.
- A IA recebe os fatos e a árvore em dois níveis, em linhas inteiras, até 6 000 caracteres.
- Ollama em `localhost:11434/api/generate`, direto (ignora `http_proxy`), com `stream` e `think` desligados,
  temperatura 0,2 e resposta presa a um esquema JSON. Modelo de nome terminado em `cloud` é recusado antes
  de medir a pasta e de falar com o Ollama. Sem `--janela`, o pedido leva `keep_alive: 0` e o modelo sai da memória ao responder;
  com `--janela` ele fica, e quem tira é o `descarregar`.

Como instala o `tree` (`comando_instalar`): pelo gerenciador do sistema, o primeiro que existir entre
`apt-get`, `dnf`, `pacman` e `zypper`; no macOS, `brew`. No terminal a senha vai pelo `sudo`; fora dele, pelo
`pkexec`. Quando o `tree` falta num comando de medir, no terminal o script pergunta antes de instalar; fora
dele, diz o comando e sai.

### `testes/test_espaco.py`
Testes do `espaco.py` com o `tree` de verdade numa pasta temporária, um Ollama falso em `127.0.0.1` e
programas falsos num `PATH` próprio (para "sem tree", instalar e cancelar).

## Contratos

Linhas de `escanear --janela`, campos separados por tab:

| Linha | Significado |
|---|---|
| `@abre <motivo> <nome>` | Abre uma pasta. Motivo: vazio, `sem permissão` ou `outro disco`. A primeira é a pasta medida, com o caminho inteiro; as outras trazem só o nome. |
| `@fecha <tamanho> <arquivos> <bytes_arquivos> <mtime>` | Fecha a última pasta aberta: tamanho total em bytes, quantidade e soma dos arquivos soltos, mudança mais recente (segundos desde 1970). |
| `@progresso <k> <n> <nome>` | Vai começar a subpasta `k` de `n` da pasta medida. |
| `@fim <segundos>` | Terminou. |
| `@falta tree <comando>` | Sem `tree`; `<comando>` é o que o `instalar` rodaria (vazio se não há gerenciador conhecido). Sai com código 3. |

No nome, `\`, tab, quebra de linha e retorno de carro saem como `\\`, `\t`, `\n` e `\r`.

Saída de `avaliar`, uma linha cada: `Pasta:`, `Processos com arquivo aberto:`, `Pacote dono:`,
`Última mudança:` e, com modelo, `Pedindo o veredito ao <modelo>...` e
`Veredito: <o que é> — <estado>: <motivo>`.

Códigos de saída: 0 certo; 3 sem `tree`; 130 cancelado (Ctrl+C ou `SIGTERM`, que mata o `tree` em
andamento); 2 em opção inválida; 1 nos demais erros, com a mensagem no erro padrão e sem traceback para
pasta sem permissão e para saída do `tree` que o script não sabe ler.

## Espelhos

- Mudou uma linha `@` ou o texto de `avaliar` → mude a tabela acima e a janela `espaco-rs` (fase F2 do
  `PLANO.md`; ainda não existe).
- Mudou o que o `tree` recebe (`TREE`) → confira a linha do `PLANO.md` que cita o comando.

## Testes

```bash
python3 -m unittest discover -s utilitarios/testes
```

Não testado: macOS (`lsof`, `brew`), subpasta em outro disco, `rpm` e `pacman`, e o veredito com um modelo
de verdade.
