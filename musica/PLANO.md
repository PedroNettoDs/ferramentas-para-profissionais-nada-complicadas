# Plano — criar música a partir de uma referência (GPU local)

Ferramenta de linha de comando que recebe uma música de referência, um estilo e uma letra e
gera músicas novas na mesma pegada com o ACE-Step 1.5, rodando na RTX 3060 desta máquina.
Nada sai da máquina.

Este documento é a referência para todas as subsessões. Cada fase (seção 5) lê este arquivo
antes de começar e registra aqui o que mediu ou decidiu.

---

## 1. Decisões

| ID | Tema | Decisão | Status |
|----|------|---------|--------|
| M1 | Motor de geração | ACE-Step 1.5 local, falando pela API REST (`uv run acestep-api --port 8011`; a 8001 é do Chroma, ver seção 6). | Decidido (25/11/2026) |
| M2 | Interface | Linha de comando: `musica/criar_musica.py`, no padrão das outras ferramentas do repositório. | Decidido (25/11/2026) |
| M3 | SoundCraft | Fora do MVP. O MVP só gera WAV. Montagem no SoundCraft é a fase opcional F2, só se o usuário pedir depois de ouvir o resultado da F1. | Decidido (25/11/2026) |
| M4 | Onde fica o ACE-Step | Clone persistente em `~/dev/ACE-Step-1.5`, fora deste repositório. Os modelos (~10 GB) ficam em `checkpoints/` dentro dele. Exceção ao "nada instalado" do repositório: modelo de 10 GB não cabe em venv temporário. | Decidido (25/11/2026) |
| M5 | Modelo padrão | `acestep-v15-turbo` (2B). XL (`acestep-v15-xl-turbo`) só por opção, porque a documentação classifica 12 GB como "marginal" para ele. | Decidido (25/11/2026): turbo medido com pico de ~7,0 GB de VRAM e batch 8 sem erro. XL não testado (download ~20 GB). |
| M6 | Uso da referência | Só como guia de estilo (`reference_audio`). A ferramenta não oferece `cover` de música de terceiros. | Decidido (25/11/2026) |
| M7 | Análise da referência | A API não expõe a análise de áudio. A ferramenta mede duração, BPM e tom por conta própria e manda esses valores na geração. Ferramenta de análise: `librosa`, rodado com `uv run --project ~/dev/ACE-Step-1.5 --with librosa python` (não instalado no venv do ACE-Step; o `--with` usa ambiente temporário e não altera o clone). A "Audio Understanding" interna exige o LM carregado e devolve metadados gerados pelo LM, não medição; fica de fora. | Decidido (25/11/2026): librosa |

## 2. Suposições (corrigir se estiver errado)

- Uso pessoal. Antes de monetizar, conferir a licença dos pesos (F0 registra na seção 7).
- A letra pode ser em PT-BR. O ACE-Step segue o prompt em mais de 50 idiomas.
- Uma geração por vez. A GPU não é dividida com Ollama, Whisper ou outro modelo enquanto o
  ACE-Step roda.

## 3. Máquina (25/11/2026)

- GPU: NVIDIA GeForce RTX 3060, **12 GB**, driver 595.99.02. Sem `nvcc` instalado.
- RAM: 31 GB, com ~22 GB em uso e swap de 15 GB cheio na hora da leitura. O ACE-Step liga o
  offload para a CPU sozinho abaixo de 20 GB de VRAM, então RAM livre importa. Fechar programas
  pesados antes de gerar.
- Disco: 374 GB livres.
- Python do sistema: 3.14. O ACE-Step exige 3.11–3.12; o `uv` (0.13.6, já instalado) baixa a
  versão certa sozinho.
- `ffmpeg` instalado.

## 4. Arquitetura

```
criar_musica.py ──► analisa a referência (duração, BPM, tom)
       │
       ├──► sobe `uv run acestep-api --port 8011` em ~/dev/ACE-Step-1.5 se não estiver no ar (e derruba no fim)
       │
       ├──► POST /release_task  (multipart: reference_audio + prompt, lyrics, bpm, key_scale,
       │                          audio_duration, batch_size, seed, model, audio_format=wav)
       ├──► POST /query_result  (repete até status 1 = pronto ou 2 = falhou)
       └──► GET  /v1/audio?path=…  ──► musica/saida/<nome>/<nome>-v1.wav … -vN.wav + <nome>.json
```

Fatos da API (docs/en/API.md do ACE-Step 1.5):

- Geração assíncrona: `/release_task` devolve `task_id`; `/query_result` recebe
  `{"task_id_list": [...]}`; status 0 = na fila ou rodando, 1 = pronto, 2 = falhou.
- Parâmetros: `prompt` (estilo, gênero, instrumentos), `lyrics`, `audio_duration` (10–600 s),
  `bpm` (30–300), `key_scale`, `time_signature` (2, 3, 4, 6), `batch_size` (padrão 2, máx. 8),
  `seed` + `use_random_seed`, `inference_steps` (turbo: 8), `model`, `audio_format` (`wav`),
  `thinking` (liga o LM planejador "5Hz").
- Referência: upload multipart no campo `reference_audio`, ou `reference_audio_path` com caminho
  absoluto no servidor.
- Refazer trecho: `task_type=repaint` com `src_audio`, `repainting_start`, `repainting_end`
  (-1 = até o fim).
- Outros: `GET /health`, `GET /v1/models`, `POST /v1/init` (carrega modelo).
- Variáveis: `ACESTEP_API_PORT`, `ACESTEP_CHECKPOINTS_DIR`, `ACESTEP_OFFLOAD_TO_CPU`,
  `ACESTEP_INIT_LLM=false` (sem o LM), `ACESTEP_LM_BACKEND` (`vllm` ou `pt`).
- LM planejador: `acestep-5Hz-lm-0.6B`, `-1.7B`, `-4B`. Para 8–12 GB o README indica o 0.6B.

### 4.1 Linha de comando (alvo da F1)

```bash
python3 musica/criar_musica.py REFERENCIA --estilo "pagode romântico, cavaquinho, voz masculina" \
    --letra letra.txt --versoes 4 --duracao 120
python3 musica/criar_musica.py REFERENCIA --estilo "..." --instrumental
python3 musica/criar_musica.py refazer musica/saida/x/x-v2.wav --de 30 --ate 45 --estilo "..."
```

- BPM e tom vêm da análise; `--bpm` e `--tom` sobrescrevem.
- `--modelo turbo|xl`, `--semente N`, `-o PASTA` (padrão `musica/saida/<nome-da-referência>/`).
- `--versoes` de 1 a 8 (a F0 mediu batch 8 de 60 s com pico de ~7,6 GB de VRAM).
- O `.json` ao lado dos WAV guarda a análise, os parâmetros e a semente de cada versão, para
  repetir uma versão boa.
- Só biblioteca padrão no script. A análise usa `librosa` com
  `uv run --project ~/dev/ACE-Step-1.5 --with librosa python …` (decisão M7), sem mexer no clone.
- `musica/saida/` entra no `.gitignore`.

## 5. Fases, subsessões e força do modelo

Cada fase é uma subsessão **nova** (contexto `fresh`), com brief curto que aponta para este
arquivo. Fases em sequência, uma por vez, na pasta do repositório (sem worktree). Nenhuma fase
faz commit nem troca de branch; o commit é decisão do usuário.

| Fase | Entrega | Depende de | Modelo | Esforço | Pronto quando |
|------|---------|------------|--------|---------|---------------|
| F0 Instalar e medir | ACE-Step em `~/dev/ACE-Step-1.5`, modelos baixados, medições e respostas da seção 6 preenchidas | — | Haiku 5.5 | medium | API no ar; uma música gerada sem referência e outra usando a primeira como referência; tabela da seção 6 preenchida |
| F1 Ferramenta | `musica/criar_musica.py` (gerar + `refazer`), entrada no `README.md`, `musica/saida/` no `.gitignore` | F0 | Sonnet 5.5 | medium | Um comando gera ≥ 2 versões WAV + `.json` a partir de uma referência na 3060; `refazer` troca um trecho; erro claro sem ACE-Step instalado |
| F2 SoundCraft (opcional) | Sessão `.scraft` com cada versão numa faixa, via `soundcraft-cli run --save` | F1 + pedido do usuário | Sonnet 5.5 | medium | Sessão abre no SoundCraft com as faixas importadas |

Se a F0 travar em dependência ou CUDA depois de duas tentativas, ela para, registra o erro
exato na seção 6 e devolve. A sessão principal decide se repete em Sonnet.

A conferência da F1 é feita pela sessão principal (leitura do diff e de um WAV gerado), sem
fase de revisão separada: o script é pequeno e não mexe com segredo nem rede externa.

### 5.1 Orçamento de uso

Leitura em 25/11/2026 (plano Pro): semanal de todos os modelos em 68%, Fable em 90%, janela de
5 h em 11%; renovação em 29/11 às 04:00 (Brasília).

- Não usar Fable. Nunca `xhigh`, `max` ou `/code-review ultra`.
- Instalação e medição em Haiku; código em Sonnet; Opus só no plano e na conferência.
- Cada sessão já começa com dezenas de milhares de tokens de ferramentas, skills e MCP. Desligar
  neste projeto os plugins sem uso (stripe, sanity, honeycomb, remotion, forge, hostinger,
  offensive, gsd) reduz o custo de toda mensagem. Fazer pelo `claude` no terminal (`/plugin`)
  ou em `enabledPlugins` no `.claude/settings.json` do projeto.
- Encerrar a subsessão ao fim da fase. Fase nova, sessão nova.
- Se o semanal passar de 85% antes da F1, a F1 espera a renovação.

## 6. Resultados da F0 (25/11/2026)

Medido com a API no ar e a GPU limpa (só o sistema, ~1,1 GB de VRAM). Pico de VRAM é a
amostra de `nvidia-smi` a cada 1 s, do sistema inteiro; o início da linha de base é o que já
estava em uso.

| Medida | Valor |
|--------|-------|
| Versão do Python que o `uv sync` usou | 3.12.13 |
| Tamanho em disco de `checkpoints/` | 11 GB (turbo, VAE, LM 1.7B e 0.6B, Qwen3-Embedding 0.6B) |
| Pico de VRAM, turbo 2B, 30 s, `batch_size` 1, sem LM | 7049 MiB (início 1098 MiB; ~6 GB do ACE-Step) |
| Pico de VRAM, turbo 2B, 30 s, `batch_size` 1, com LM 0.6B | 7356 MiB (início 1092 MiB) |
| Maior `batch_size` sem erro de memória (turbo, 60 s) | 8 (teto da API; pico 7591 MiB, 46 s). Batch 2 e 4 também sem erro |
| Tempo para gerar 30 s (turbo, sem LM) | 28,8 s na primeira chamada (inclui carga do modelo); 10–12 s nas seguintes. 60 s de áudio, batch 1: 12,3 s |
| Tempo para gerar 30 s (turbo, com LM 0.6B) | 67,5 s |
| Pico de RAM do processo da API | 5122 MiB sem LM (primeira carga); 7604 MiB com LM 0.6B |
| Upload multipart em `reference_audio` funcionou? | Sim. O log da API mostra "Processing reference audio", 30 s, 48 kHz |
| Função de análise de áudio (BPM/tom/descrição) no pacote `acestep`? Nome e como chamar | Não há função que devolva BPM/tom de um WAV. A "Audio Understanding" é `understand_music(llm_handler, audio_codes)` em `acestep/inference.py:1118`, e na API `full_analysis_only` em `release_task`. Ambas precisam do LM carregado e devolvem o que o LM escreve, não medição. Não usada |
| `librosa` disponível no ambiente do ACE-Step? | Não no venv. Com `uv run --project ~/dev/ACE-Step-1.5 --with librosa python` funciona (librosa 1.0.1). Teste num WAV de 30 s gerado: 89,1 BPM, tom aproximado G (estimativa por cromagrama, não conferida com gabarito) |
| XL turbo carrega na 3060? Pico de VRAM | Não testado: o download do `acestep-v15-xl-turbo` tem ~20 GB, acima do limite de 15 GB |

Observações de execução:

- **Porta:** a 8001 já está ocupada por um Chroma em Docker (`docker-proxy`, porta 8001 do host,
  usado pelo claude-mem). A API subiu na **8011** (`acestep-api --port 8011`). A F1 deve usar 8011
  ou `ACESTEP_API_PORT`, e não 8001.
- **Ollama:** durante uma rodada, o `ollama` ocupou ~4,3 GB de VRAM sozinho. Com ele carregado, o
  batch 2 de 60 s travou por mais de 10 min, com swap cheio e sem erro de memória. A F1 deve avisar
  se a VRAM livre for menor que ~7 GB.
- **Referência:** a segunda música (`f0-com-ref-v1.wav`) usou a primeira de antes da reinicialização
  como referência. Depois, a primeira foi regerada com a API limpa, então os dois arquivos não são
  do mesmo par.
- **Arquivos** em `~/dev/ACE-Step-1.5/teste-f0/`: `f0-sem-ref-v1.wav` (30 s, sem referência),
  `f0-com-ref-v1.wav` (30 s, com referência), além de `f0-60s-*`, `f0-30s-lm06-v1.wav`.

## 7. Cuidados

- **Licença (lida em 25/11/2026):** o model card `ACE-Step/Ace-Step1.5` no Hugging Face declara
  `license: mit`, para código e pesos. O próprio card diz que o modelo é "Commercial-Ready" e que
  as músicas geradas podem ser usadas comercialmente. Os dados de treino são descritos como
  licenciados, de domínio público/livres de royalties e sintéticos. Os modelos auxiliares
  (Qwen3-Embedding-0.6B, o VAE) têm licença própria, não conferida aqui.
  **Uso comercial liberado pelos termos do card.** Não há cláusula extra além da MIT no card.
- **Referência não é cópia:** usar música de terceiros só como guia de estilo. Publicar algo
  muito próximo da referência pode dar problema de direitos autorais e Content ID.
- **GPU disputada:** Ollama, Whisper e ACE-Step na mesma 3060 ao mesmo tempo estouram a VRAM.
  A ferramenta derruba a API no fim para liberar a GPU.
- **RAM:** com o swap cheio, o offload para a CPU pode deixar tudo muito lento ou matar o
  processo. Medir na F0 e avisar na saída da ferramenta se faltar memória.

## 8. Fora do MVP

- Treino de LoRA com músicas próprias (interface Gradio do ACE-Step).
- Separar stems e converter em MIDI (Basic Pitch) para tocar com instrumentos próprios.
- Automação do SoundCraft por MCP.

## 9. Resultados da F1 (25/11/2026)

`musica/criar_musica.py` pronto. Testado na RTX 3060 com `teste-f0/f0-sem-ref-v1.wav` como
referência (análise: 30,0 s, 89 BPM, D major).

| Teste | Resultado |
|-------|-----------|
| `criar_musica.py REF --estilo "instrumental pop, piano, soft drums, warm bass" --instrumental --versoes 2 --duracao 30` | 2 WAV de 30,0 s, volume médio −18,3 e −16,1 dB. 47 s no total (24 s de geração) |
| `criar_musica.py refazer …-v1.wav --de 10 --ate 20` | `-refeito-1.wav` de 30,0 s, −19,7 dB. 32 s no total (15 s de geração). O trecho mudou; fora dele a diferença é pequena (~11% do nível médio), não é cópia amostra a amostra |
| `--acestep /nao/existe` | Mensagem com o comando de instalação, saída 1 |
| SIGINT (Ctrl+C) durante a geração | "Interrompido.", API derrubada, sem temporários |

No fim: porta 8011 fechada e VRAM em ~1,1 GB.

- Formato do `key_scale`: `"D major"`, `"F# minor"` (`VALID_KEYSCALES` em `acestep/constants.py`).
- As sementes são sorteadas pela ferramenta e mandadas na requisição, para o `.json` ter a de cada versão.
- Além da seção 4.1: `--idioma` (padrão `pt`; o padrão da API é `en`). `refazer` usa estilo, letra e
  modelo do `.json` da geração quando não informados.
- Uma pasta que já tem `<nome>.json` não é sobrescrita: usar `-o`.
- Não testados: geração com letra cantada, XL, API já no ar antes de rodar, VRAM baixa, tarefa com status 2.
