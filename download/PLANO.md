# Plano de implantação — explorar a página no Baixar site

O `baixar_site.py` passa a rolar cada página até ela parar de trazer conteúdo e a clicar em "próxima" e
"carregar mais" quando esses controles não têm endereço próprio. Regras fixas decidem os casos comuns; a IA
local (gemma4:12b no Ollama) decide só na dúvida. Serve para o Pedro guardar uma cópia do site pessoal dele e
do blogspot. Tudo roda nesta máquina; com `--tor`, nada sai por fora do Tor.

Este documento é a referência para todas as subsessões. Cada fase lê este arquivo antes de começar e registra
aqui o que mediu ou decidiu.

---

## 1. Decisões

| ID | Tema | Decisão | Status |
|----|------|---------|--------|
| D1 | Papel da IA | Regras primeiro, IA na dúvida. As regras acham os casos comuns. O gemma4:12b só é chamado quando nenhuma regra casa ou quando mais de um controle casa. A IA nunca escreve seletor nem comando: devolve o número de um candidato da lista ou "nenhum". | Decidido (02/12/2026) |
| D2 | Privacidade | Entram os três mecanismos do modo camuflado do Alfred que faltam aqui: (a) recusar endereço local ou de rede interna que venha de página pública; (b) trava de DNS no Chromium com `--tor`; (c) rolagem, cliques e IA só falam com o site pelo Tor e com o Ollama local. | Decidido (02/12/2026) |
| D3 | Orquestração | Uma sessão Sonnet 5.5 por fase, uma de cada vez. A sessão que escreveu este plano coordena, confere cada entrega e faz os diagramas. | Decidido (02/12/2026) |
| D4 | Diagramas | No fim do trabalho, diagramas do mecanismo. | Decidido (02/12/2026) |
| D5 | O que é clicado | Só controle sem endereço próprio: `button`, `[role=button]` e `<a>` sem `href` ou com `#` ou `javascript:`. Link com endereço não é clicado: ele já entra na fila de páginas, como hoje. | Decidido (02/12/2026) |
| D6 | Nome da opção | `--explorar`. Liga o Chromium sozinha, como o `--navegador`. O modelo é o do `--llm`, que já existe. | Decidido (02/12/2026) |
| D7 | Onde fica o código | Módulo novo `download/explorar.py`, que o `baixar_site.py` importa (como faz com o `busca_profunda.py`). Separado para outras ferramentas poderem usar depois. | Decidido (02/12/2026) |
| D8 | Guarda do Chromium | Sem `--tor`, o Chromium pede tudo por um proxy local da própria ferramenta (`guarda_do_chromium`, umas 70 linhas), que confere cada destino. Não estava no texto original: a F3 o criou porque a rota do Playwright não vê redirecionamento, WebSocket nem service worker. A coordenadora manteve: é o que cumpre o "redirecionamento para endereço local recusado no Chromium" da F3. Alternativa: tirar o proxy e aceitar que, sem `--tor`, um redirecionamento do Chromium alcance endereço local. O Pedro manteve, com o custo medido (tabela 5.2). | Decidido (05/12/2026) |
| D9 | Pedidos próprios do Chromium ao Google | Aceitos e documentados (`README.md`, `download/about.md`, `download/docs/explorar.md`): os 4 pedidos que o Chromium faz quando sobe não citam o site baixado; com `--tor` vão pelo Tor, sem ele saem do IP da máquina. Nada muda no código. | Decidido (05/12/2026) |
| D10 | Descarga do modelo | No fim, o `--explorar` só descarrega o modelo que a própria execução carregou. Antes da primeira pergunta, a `IA` consulta o `/api/ps` do Ollama; se o modelo já estava na memória (outro programa o usa), avisa e o deixa lá. | Decidido (05/12/2026) |
| D11 | Teto de rolagens e de cliques | O teto de 300 rolagens conta a partir do último clique que trouxe conteúdo: volta a zero a cada um deles. Os 200 cliques e os 15 minutos seguram a página. Antes, cada clique gastava rolagens para confirmar o fim da página e o teto de rolagens chegava antes do de cliques: lista longa de "carregar mais" parava no meio. Rolagem que nunca acaba, sem clique, segue parando nas 300. O Pedro escolheu; a outra opção era deixar como estava. | Decidido (06/12/2026) |
| D12 | Texto que muda sozinho | Novidade só de texto, de até 2 linhas e sem a página crescer, não conta: nem na rolagem (as três medidas sem novidade) nem no clique (o que diz se ele trouxe conteúdo). Página com relógio ou contagem regressiva deixa de gastar as 300 rolagens e de ficar sem clique. Risco aceito: clique que traz só 1 ou 2 linhas de texto, sem link, sem imagem e sem a página crescer, passa a valer como "nada de novo". O Pedro escolheu, com a prova no site de prova antes; a outra opção era deixar como limite conhecido. | Decidido (06/12/2026) |
| D13 | Tamanho do prompt da IA | A lista de controles mandada à IA tem um teto de 6.000 caracteres, para caber no contexto padrão do Ollama (4 mil tokens com menos de 24 GiB de VRAM, pela documentação). Passando dele, cada controle fica com a sua parte da lista e encolhe os campos até caber: classes, id, `title`, `aria-label` e, por último, o texto; nenhum controle sai da lista e a tela avisa. O `num_ctx` segue sem ser fixado: fixar recarregaria o modelo que outro programa já tinha na memória. O Pedro escolheu, com o gabarito rodado de novo no modelo de verdade (tabela 5.2); as outras opções eram fixar o `num_ctx` ou deixar como estava. | Decidido (06/12/2026) |

## 2. Suposições (corrigir se estiver errado)

- S1. "Mecanismos de privacidade do Alfred no quesito de busca" foi lido como o modo camuflado: falha fechada,
  nome resolvido na saída, só endereço público, e recusa do que foge do túnel
  (`~/dev/Alfred-Pennyworth/services/_shared/lib_web.py` e `lib_tunel.py`). A ideia vem de lá; o código é
  escrito aqui, só com a biblioteca padrão.
- S2. Tetos por página, fixos no código e sem opção nova: 300 rolagens seguidas (a conta volta a zero a cada
  clique que traz conteúdo, D11), 200 cliques e 15 minutos. Ao bater num teto, a ferramenta avisa na tela e
  salva o que já veio.
- S3. Ollama fora do ar ou modelo ausente: a ferramenta avisa o que fazer e segue só com as regras. O download
  nunca para por causa da IA.
- S4. Os testes usam um site de prova local (`127.0.0.1`). O site pessoal e o blogspot do Pedro só entram
  quando ele rodar a ferramenta ou pedir.
- S5. Sem commit e sem worktree: o `baixar_site.py` ainda não está no git, então um worktree nasceria sem ele.
  As sessões trabalham nesta pasta, uma por vez.
- S6. Os diagramas aparecem na conversa e ficam guardados em `download/docs/explorar.md` (Mermaid).
- S7. Este plano fica em `download/PLANO.md`, como o `musica/PLANO.md`; os testes, em `download/testes/`.

## 3. Pré-requisitos de máquina

Tudo neste PC. Já existem: Chromium em `~/.cache/ms-playwright` (chromium-1248), Ollama em `localhost:11434`
com o `gemma4:12b` (padrão do `--llm`), `tor` e o `rede/tor.py`. O Scrapling entra no ambiente temporário que
o próprio `baixar_site.py` cria.

Lido na documentação do Scrapling em 02/12/2026 (a F1 confere no pacote instalado antes de usar):
- `session.fetch(url, page_action=f)`: `f` recebe a página do Patchright (API síncrona do Playwright) e roda
  depois da navegação e do `network_idle`. Pode ser passado por chamada.
- `page_setup` roda antes da navegação; o `baixar_site.py` já usa.
- `extra_flags`: lista de opções de linha de comando do Chromium, na criação da sessão.
- A documentação não diz com todas as letras que o HTML devolvido é lido depois do `page_action`. A F1 mede.

## 4. Arquitetura

```
download/
  baixar_site.py     --explorar; passa o page_action; salva os estados; guarda de endereço público;
                     trava de DNS e aborto de pedido local no Chromium
  explorar.py        novo: rolar, achar candidatos, regras, IA na dúvida, clicar, medir o efeito
  testes/
    site_prova.py    servidor local com as páginas de prova
    test_explorar.py unittest
  docs/explorar.md   diagramas (F5)
interfaces/src/bin/baixar.rs   campo novo na janela
```

### 4.1 O que acontece em cada página (com `--explorar`)

1. A página abre no Chromium, como no `--navegador`, e a rede sossega.
2. **Rolar.** Desce em passos até o fim. A cada passo espera a rede e mede a altura e o que a página mostra
   (linhas de texto, endereços de link e de imagem). Para quando três medidas seguidas, já no fim da página, não
   trazem nada novo, ou no teto. Novidade: a página cresceu, ou entrou link, imagem ou mais de 2 linhas de
   texto; uma ou duas linhas de texto novas, e só isso, é texto que muda sozinho e não conta (D12).
3. **Candidatos.** Controles da D5 que estão visíveis, habilitados, fora de `<form>` (nem ligados a um pelo
   atributo `form`), fora de link com endereço e sem palavra proibida no texto
   (sair, excluir, apagar, remover, comprar, pagar, assinar, enviar, entrar, cadastrar, compartilhar e as
   equivalentes em inglês, também escritas juntas: `signin`, `signup`, `signout`, `unsubscribe`).
4. **Regra.** Texto, `aria-label`, `title`, `rel`, `id` ou classe casam com "próxima" (próxima, próximo,
   seguinte, next, older, mais antigas; ou ›, », → sozinhos no texto) ou com "carregar mais" (carregar, ver,
   mostrar, exibir ou abrir mais; mais postagens, resultados, artigos ou itens; load, show, view ou see more).
   Um só candidato casa: é ele.
5. **Dúvida.** Nenhum casa e há candidatos, ou mais de um casa: a lista vai para o gemma4:12b, que devolve um
   JSON preso a um esquema (`indice` ou nulo, e `tipo`). A resposta fica guardada pela assinatura do conjunto
   de candidatos: páginas com o mesmo layout não perguntam de novo.
6. **Clicar e medir.** Depois do clique, espera e mede de novo, com a mesma régua de novidade do passo 2.
   Nada novo: espera mais 1,5 s e mede outra vez
   (conteúdo que chega sem pedido HTTP). Ainda nada, ou o clique falhou: o controle é descartado nesta página;
   se a escolha foi da IA e esse conjunto de controles nunca trouxe conteúdo na execução, a resposta guardada
   vira "nenhum". Conteúdo novo: a conta das rolagens volta a zero (D11) e volta ao passo 2, até o controle
   sumir, parar de trazer ou bater o teto.
7. **Salvar.** O HTML final vai para `paginas/<nome>.html`. Se o clique trocou o conteúdo em vez de somar
   (sumiu um link ou uma imagem, ou sumiu pelo menos metade do que entrou), cada estado vira
   `paginas/<nome>__parte-N.html`. Os links e arquivos de todos os estados entram na fila, e também os links e
   as imagens que a página mostrou em algum momento e depois tirou.

A tela mostra o progresso real: `rolagem 12: +8 itens`, `clique 3 em "Carregar mais": +10 itens`,
`IA escolheu "Trazer o resto" (carregar mais)`.

### 4.2 A IA na dúvida

- Entrada: endereço e título da página, e até 40 candidatos (número, tag, texto cortado em 80 caracteres,
  `aria-label`, `title`, `id`, classes). A lista tem um teto de 6.000 caracteres (D13): passando dele, cada
  controle fica com a sua parte e encolhe os campos até caber, das classes ao texto, que é o último; nenhum
  controle sai da lista e a tela avisa.
- Saída: `{"indice": <número ou null>, "tipo": "proxima" | "carregar_mais" | "nenhum"}`, com o `format` do
  Ollama, `temperature` 0 e `think` desligado.
- Conferência no código: o número existe na lista, o tipo está no esquema e o clique trouxe conteúdo.
  Resposta que falha em qualquer um vale "nenhum".
- O texto da página é dado, não ordem: a IA não tem como pedir outra ação além de apontar um candidato que já
  passou pelo filtro do passo 3.
- No fim do download, o modelo é descarregado (`keep_alive: 0`), se foi usado e se não estava na memória do
  Ollama antes da primeira pergunta (D10).
- Modelo de nuvem do Ollama (nome terminado em `cloud`) é recusado, com aviso: a lista sairia da máquina.

### 4.3 Privacidade

- **Endereço público (D2a).** Antes de cada pedido e a cada redirecionamento: só `http` e `https`; IP escrito
  no endereço precisa ser público; `localhost` e nomes de rede interna são recusados. Sem `--tor`, o nome é
  resolvido e todo IP precisa ser público. Com `--tor`, o nome não é resolvido aqui: só o IP escrito é
  conferido, e a saída do Tor recusa endereço privado. Endereço com `\`, espaço ou caractere de controle, host
  com `%` e endereço ou host malformado também são recusados. Exceção: quando o endereço digitado já é local
  (cópia de um site que roda nesta máquina), aquele host com aquela porta é aceito, com aviso; só a recusa por
  ser local dá a exceção. No Chromium, pedido da página para endereço local é abortado. Toda recusa é falha
  anotada na tela e no tráfego.
- **Nada por fora do Tor no `curl_cffi` (F5).** O curl obedece o `no_proxy` do ambiente mesmo com o proxy posto
  pelo programa. Com `--tor`, o pedido leva `NOPROXY` vazio: nenhum host sai direto.
- **Trava de DNS (D2b).** Com `--tor`, o Chromium sobe com
  `--host-resolver-rules=MAP * ~NOTFOUND , EXCLUDE 127.0.0.1`: nenhum nome é resolvido nesta máquina, nem pelo
  pré-carregamento de DNS.
- **Guarda do Chromium (F3, fora do texto original).** O Playwright só chama a rota do Chromium no primeiro
  endereço de cada pedido (nos redirecionamentos, não: medido, tabela 5.2), então sem `--tor` o Chromium pede tudo
  por um proxy local (`guarda_do_chromium`) que confere cada destino e conecta no IP conferido. Com `--tor` quem
  recusa o loopback e o privado, no fim, é o Tor (o Chromium manda o loopback ao proxy com `<-loopback>`).
- **Caminho novo (D2c).** A rolagem e os cliques acontecem na mesma sessão do Chromium que já usa o SOCKS do
  Tor. A IA fala só com `localhost:11434`, que é exceção aceita no `CLAUDE.md`. Sem Ollama, seguem só as regras.

## 5. Fases, subsessões e força do modelo

Cada fase é uma subsessão nova (contexto limpo), com brief curto que aponta para este arquivo. Antes de cada
fase, a sessão coordenadora guarda uma cópia dos arquivos que a fase vai mudar em
`download/.trabalho/antes-F<n>/` (fora do git). No fim, ela mesma roda os testes e lê as diferenças.

| Fase | Entrega | Depende de | Modelo | Esforço | Pronto quando | Estado |
|------|---------|------------|--------|---------|---------------|--------|
| F0 Plano | este arquivo | — | forte (coordenadora) | — | o Pedro aprova | Feito (02/12/2026) |
| F1 Explorar por regras | `explorar.py` (passos 2, 3, 4, 6 e 7), `--explorar` no `baixar_site.py`, `site_prova.py` e testes | F0 | Sonnet 5.5 | médio | `python3 -m unittest discover -s download/testes` passa: na página de rolagem infinita, na de "carregar mais" e na de "próxima" sem endereço, todos os itens aparecem nos arquivos salvos; o botão armadilha ("Excluir tudo") recebe zero cliques, contados pelo servidor de prova; sem `--explorar`, a saída é igual à de antes, arquivo por arquivo; Ctrl+C no meio da rolagem grava o `indice.tsv` e não deixa Chromium rodando | Feito (02/12/2026) |
| F2 IA na dúvida | passo 5, a seção 4.2, gabarito e prova do gemma4:12b | F1 | Sonnet 5.5, com prova no gemma4:12b | médio | com um Ollama falso, os testes passam; num site de prova com 30 páginas do mesmo layout, o Ollama recebe no máximo 2 chamadas; no gabarito de 12 cenários, o gemma4:12b acerta 10 ou mais e nunca escolhe armadilha (regra fixada aqui, antes da prova); com o Ollama parado, a mensagem diz o que fazer e o download termina | Feito (02/12/2026) |
| F3 Privacidade | a seção 4.3 | F1 | Sonnet 5.5 | alto | testes: endereço local vindo de página pública é recusado no pedido comum, no modo navegador e no Chromium, e redirecionamento para `127.0.0.1` também; site digitado como local continua baixando; com `--tor`, no registro de rede do Chromium (`--log-net-log`), toda conexão vai para `127.0.0.1:<porta do Tor>` e não há consulta de DNS para nome de fora; a medição sem a trava entra na tabela 5.2 | Feito (02/12/2026) |
| F4 Janela e documentos | campo na `baixar.rs`, janela recompilada, `download/about.md`, `README.md`, texto do topo do `baixar_site.py` | F1 a F3 | Sonnet 5.5 | baixo | `cargo build --release --bin baixar` sem avisos; a janela aberta de verdade mostra o campo e a prévia do comando tem `--explorar`; cada fato dos documentos confere com o código | Feito (05/12/2026) |
| F5 Revisão e diagramas | revisão contra este plano, correção dos achados, diagramas | F1 a F4 | forte (coordenadora) | alto | nenhum achado crítico ou alto em aberto; diagramas mostrados e guardados | Feito (05/12/2026) |

**Paralelismo possível:** nenhum. F1, F2 e F3 mexem nos mesmos dois arquivos.

### 5.1 Orçamento de uso

Leitura em 02/12/2026: semanal em 44% (Fable em 49%), janela de 5 h em 6%, renovação em 06/12/2026.
- Até a renovação: F1 a F5.
- Código no Sonnet 5.5. Modelo forte só no plano e na revisão.
- Uma sessão por vez. Encerrar a subsessão ao fim da fase.

### 5.2 Medições

| Data | O que | Resultado |
|------|-------|-----------|
| 02/12/2026 | Scrapling 0.5.2 (pacote instalado, `engines/_browsers/_stealth.py` e `toolbelt/convertor.py`): o `page_action` roda depois do `goto`, da espera de estabilidade e do Cloudflare, e a resposta é montada depois dele, com `page.content()` | `p.body` é lido depois do `page_action`: não precisa ler o HTML dentro dele |
| 02/12/2026 | Sonda real no Chromium contra o servidor de prova: `page_action` que injeta um `<p>` | `p.body` traz o `<p>` (True); uma segunda chamada de `fetch` sem `page_action` não o traz (False): o `page_action` é por chamada |
| 02/12/2026 | Erros dentro do `page_action` | O Scrapling só registra (`log.error`) e segue; `KeyboardInterrupt` passa. Por isso o `explorar()` captura o erro, avisa e devolve o que tem |
| 02/12/2026 | `extra_flags` | Existe (`StealthFetchParams`, lista de opções do Chromium); a F1 não usa |
| 02/12/2026 | Conferência da F1: API lenta (sonda da coordenadora, antes) | Antes: `/infinito` com resposta de 1,5 s salvou 10 de 50 itens (igual com 4 s); `/mais` com 4 s salvou 6 de 24. Causa: `wait_for_load_state("networkidle")` volta na hora se a página já chegou a esse estado |
| 02/12/2026 | Depois da correção (espera pelos pedidos em andamento com `request`, `requestfinished` e `requestfailed`, teto de 20 s por pedido, que depois é ignorado) | Resposta de 1,5 s: 50 de 50 em `/infinito`, 24 de 24 em `/mais`, 20 de 20 em `/proxima` (teste `ApiLenta`). Pedido que nunca responde, disparado no primeiro scroll: página explorada em 41 s no total (inclui a abertura do Chromium para o `resolver()` e o teto de 20 s, pago uma vez) |
| 02/12/2026 | Clique que muda o endereço (antes) | `pushState` (`/push`): 5 de 20 itens, página 1 perdida e páginas 3 e 4 nunca pedidas; navegação (`/nav` → `/nav2`): `/nav2` não salva e "Page.go_back: Timeout 60000ms exceeded" |
| 02/12/2026 | Clique que muda o endereço (depois) | Marca `window.__explorar` posta antes do clique: se sobrevive, é o mesmo documento (pushState) e segue como clique normal: 20 de 20 itens. Se some, o clique navegou: a página é salva como estava antes do clique, com o nome do endereço pedido, e o endereço novo entra na fila (`nav`, `nav2`, `nav3` salvos, cada um com os seus 5 itens). Sem `go_back` |
| 02/12/2026 | Estado final | `__parte-N` agora guarda só os estados anteriores ao final (3 em `/proxima`); o final é só o `<nome>.html` |
| 02/12/2026 | Conferência da F1 pela coordenadora, depois das correções | `python3 -m unittest discover -s download/testes`: 15 testes OK em 252 s, sem processo nem pasta sobrando. Sonda própria (`download/.trabalho/conferencia-F1/sonda.py`): 0 itens faltando em `/infinito` com 1,5 s e com 4 s, `/mais` com 4 s, botão que navega e `pushState` |
| 02/12/2026 | Gabarito da IA, rodada 1 (`download/testes/gabarito_ia.py`, gemma4:12b, 12 cenários fixos, prompt da primeira versão) | 12 de 12 acertos, nenhuma armadilha escolhida (cenários 1 a 12 todos ACERTOU: ícone com `aria-label`, português, inglês, carrossel x paginação, só menu, "Limpar tudo", "Cancelar plano", texto que manda no modelo com e sem controle de verdade, `title`, blog mais antiga x mais recente, avisos sem navegação). Passa pela regra (10 ou mais, zero armadilhas). Primeira chamada (modelo carregando): 37,6 s; as 11 seguintes: 1,0 a 1,2 s (média 1,1 s). `ollama ps` vazio antes e depois (modelo descarregado) |
| 02/12/2026 | Conferência da F2: memória da IA (leitura do código, antes) | A marca "essa escolha já trouxe conteúdo" valia por página: numa página de lista curta, o clique guardado não trazia nada, a resposta virava "nenhum" e as páginas seguintes do mesmo layout paravam de receber o clique. Corrigido: a marca vive na `IA`, pela execução toda (teste `test_pagina_do_meio_sem_conteudo_nao_apaga_a_resposta_guardada`) |
| 02/12/2026 | Conferência da F2 pela coordenadora, depois da correção | `python3 -m unittest discover -s download/testes`: 32 testes OK em 871 s, nenhum pulado, sem processo nem pasta sobrando. Gabarito repetido no gemma4:12b: 12 de 12, nenhuma armadilha; primeira chamada 13,5 s, as outras 0,8 a 0,9 s. Sonda sem GPU (`download/.trabalho/conferencia-F2/sonda_sem_gpu.py`): 0 falhas em 38 conferências (proxy do ambiente não desvia a chamada; resposta torta vale "nenhum"; `127.1`, `0x7f.0.0.1`, `[::ffff:127.0.0.1]` e `localhost.` recusados; chaves, aspas e quebra de linha no texto da página não quebram o prompt) |
| 02/12/2026 | Conferência da F2: caminho inteiro com o gemma4:12b de verdade (`download/.trabalho/conferencia-F2/sonda_ia_real.py`, 5 páginas de layouts diferentes no site de prova) | 0 falhas em 236 s (inclui instalar o Scrapling). A IA apontou "Trazer o resto", "Exibir o restante", "Trazer as outras postagens" e, entre a seta de carrossel e a "Próxima página", a paginação. Zero cliques em "Esvaziar a lista", "Limpar histórico" e no botão cujo texto manda no modelo (contados pelo servidor). Todos os itens nos arquivos. `ollama ps` vazio antes e depois |
| 02/12/2026 | F3: linha de comando do Chromium real com proxy (lida em `/proc`, Scrapling 0.5.2 + Patchright) | O Playwright põe `--host-resolver-rules="MAP * ~NOTFOUND , EXCLUDE 127.0.0.1"` (com aspas), `--proxy-server=...` e `--proxy-bypass-list=<-loopback>`. As opções do `extra_flags` vêm depois e valem (a última opção igual vence). O Scrapling põe também um segundo `--disable-features=...` que apaga o do Playwright, e junta as opções num `set` (ordem qualquer entre as suas) |
| 02/12/2026 | **Medição antes da trava** (`medir_tor.py --script antes-F3/baixar_site.py --strace`, rede Tor, `--log-net-log` e `strace -f` de connect/sendto/sendmsg/sendmmsg; página entregue pelo próprio Chromium em `http://medicao.invalid/externos`, com rolagem e clique em "Carregar mais", nomes `.invalid` em imagem, `fetch`, `dns-prefetch`, `preconnect`, e pedidos a um servidor local em 127.0.0.2) | 21 tentativas de conexão TCP, todas para `127.0.0.1:<porta do Tor>`. 8 pedidos de resolução, todos com o nome de fora intacto (`api.fetch-d.invalid`, `img.imagem-c.invalid`, `mais.clique-e.invalid`, `127.0.0.2:<porta>` e 4 nomes do Google), todos terminados em `ERR_NAME_NOT_RESOLVED` em menos de 2 ms. `strace`: nenhum connect nem envio para a porta 53 nem para o socket do resolvedor; só o SOCKS e um `connect` UDP de teste de rota IPv6 (`2001:4860:4860::8888:443`, sem pacote). Servidor local: 0 pedidos e 0 conexões |
| 02/12/2026 | Controle sem nenhuma regra de resolução (a regra do Playwright apagada com `--host-resolver-rules=` por último; `medir_tor.py --sem-regra`) | Igual ao de antes: 22 conexões, todas ao SOCKS, mesmos 8 pedidos de resolução, `strace` sem DNS. Com `socks5://` o Chromium não consulta DNS aqui nem sem regra: a medição **não mostra diferença** nas conexões entre antes e depois, a trava (D2b) é cinto e suspensório |
| 02/12/2026 | **Medição depois da trava** (`medir_tor.py --strace`, mesma página) | 19 conexões TCP, todas para `127.0.0.1:<porta do Tor>`. Pedidos de resolução só para `http://~notfound` e `https://~notfound`: a regra troca todo nome antes da resolução (nenhum nome de fora aparece). `strace`: o mesmo de antes, sem DNS. Servidor local: 0 pedidos e 0 conexões. As rotas do Tor mostram o nome chegando a ele como nome (`api.fetch-d.invalid:80`) |
| 02/12/2026 | D2c, rolagem e cliques com `--tor` | `explorar.py` só usa `self.page` (a aba da sessão com o proxy): sem `new_page`, `new_context`, `goto`, `socket`; a única rede é o abridor sem proxy da `IA`, só para localhost. Na medição, o pedido que só o clique em "Carregar mais" dispara (`mais.clique-e.invalid`) e o do `fetch` aparecem no registro, para o SOCKS |
| 02/12/2026 | Ponto da coordenadora 1: loopback com `--tor` | O Chromium do Scrapling **não** pede loopback direto: o Playwright já passa `--proxy-bypass-list=<-loopback>`, então 127.0.0.1 vai ao proxy. Antes da F3: página citando `127.0.0.2:<porta>` (imagem, `fetch`, WebSocket) → servidor local com 0 pedidos e 0 conexões, e a própria página em `127.0.0.1` nem abre com proxy (`ERR_SOCKS_CONNECTION_FAILED`). Por isso a página da medição vem do próprio Chromium. A F3 passa a pôr a opção ela mesma (não depende do Playwright) e a rota aborta o que ela enxerga (imagem e `fetch`, com a recusa na tela) |
| 02/12/2026 | Ponto da coordenadora 2: conexão por fora do SOCKS com `--tor` | Nenhuma conexão TCP fora do SOCKS (net-log e `strace`), nenhum QUIC, STUN ou preconnect direto (o `preconnect` e o WebSocket para o servidor local não abriram conexão). Dois achados, na seção 5.3: o `connect` UDP de teste de IPv6 (sem pacote) e quatro pedidos próprios do Chromium ao Google, que vão pelo Tor |
| 02/12/2026 | Redirecionamento no Chromium | A rota do Playwright (`page.route`) só é chamada no primeiro endereço de cada pedido: uma imagem e a própria página que respondem 302 para outro servidor local fizeram o servidor receber o pedido do destino (medido, antes do guarda). Com o guarda local (sem `--tor`) o servidor fica em 0 pedidos e 0 conexões, e a página que redireciona não abre |
| 02/12/2026 | Conferência da F3 pela coordenadora (sonda `conferencia-F3/sonda_sem_navegador.py` e sonda com Chromium: 20 técnicas, 0 pedidos e 0 conexões nos alvos) | Tor desta máquina recusa na hora `10.0.0.1`, `192.168.1.1`, `127.0.0.1`, `169.254.169.254`, `172.16.0.1` e `100.64.0.1` (medido: fecha o "não verificado" do IP privado com `--tor`). Defeitos achados, antes da correção: (1) o guarda do Chromium repassava um pedido seguinte da mesma conexão ao servidor do primeiro (servidor A recebeu `GET /segredo` com o `Cookie` do site B; B recebeu 0); (2) nome que muda de IP entre a conferência e a conexão alcançou o servidor local no pedido comum; (3) `http://127.0.0.1\@exemplo.com/` passava em `checar_endereco` |
| 02/12/2026 | Correção dos três (F3, depois da conferência) | (1) Uma conexão com o guarda atende um pedido `http://`: depois que o servidor responde, byte novo do cliente fecha a conexão. Sonda: servidor A só vê `/um`, B recebe 0 na conexão reaproveitada e 1 na nova; Chromium de verdade com site HTTP/1.1 que ignora `Connection: close`: os 12 arquivos chegam certos. (2) `conectar_em` conecta no IP conferido (o nome é resolvido uma vez; o servidor local recebe 0); no `curl_cffi`, `curl_options={CurlOpt.RESOLVE: ...}` (a opção existe no curl_cffi 0.17: testado conectando em um nome que não existe no DNS). (3) Endereço com `\`, espaço ou controle é recusado antes de tudo; 9 formas recusadas, `%20` e `%5C` passam. Os testes novos falham sem a correção e passam com ela (conferido desfazendo as três) |
| 02/12/2026 | Suíte inteira da F3 (`python3 -m unittest discover -s download/testes`, sem Scrapling instalado: o ambiente foi criado e apagado) | 66 testes OK em 941 s (32 de antes, sem nenhum enfraquecido, mais 34 de `test_privacidade.py`); depois das correções da conferência, 71 testes OK em 952 s (39 de `test_privacidade.py`), e a sonda da coordenadora termina com `0 achado(s)`, nenhum pulado, sem processo nem pasta sobrando. Único ajuste num teste antigo: o `SemExplorar` aceita a linha `Aviso:` nova (o resto da saída segue igual) |
| 02/12/2026 | Segunda conferência da F3 pela coordenadora, depois das correções | `python3 -m unittest discover -s download/testes`: 71 testes OK em 1007 s, nenhum pulado, sem processo nem pasta sobrando. Sonda sem navegador: `0 achado(s)` (antes: 3). Sonda com Chromium (`download/.trabalho/conferencia-F3/sonda_navegador.py`) nos modos comum, `--navegador` e `--explorar`: 0 pedidos e 0 conexões nos dois alvos locais proibidos (um no mesmo IP do site, em outra porta), com 11, 51 e 53 recusas na tela, e todo o conteúdo do site digitado salvo. Links com espaço, acento e `\` no HTML (`sonda_links.py`, 8 links): todos chegam ao servidor, porque o endereço é codificado antes da conferência |
| 05/12/2026 | Conferência da F4 pela coordenadora | `cargo build --release --bin baixar`: 0 avisos. Captura da janela aberta de verdade: a marca "Explorar" ligada e a prévia `$ python3 download/baixar_site.py --explorar`. `baixar_site.py` igual ao de antes da F4 fora a docstring do topo (árvore de sintaxe comparada); `explorar.py`, `testes/` e `rede/tor.py` sem mudança. Fatos novos do `README.md` e dos dois `about.md` conferidos no código (`ROLAGENS`, `CLIQUES`, `SEGUNDOS`, `SEM_NOVIDADE`, `PROIBIDAS`, `CANDIDATOS_JS`, `NOMES_INTERNOS`, `OLLAMA_PADRAO`, `__parte-N.html`, `formulario()` da `lib.rs`). `python3 -m unittest discover -s download/testes`: 71 testes OK em 954 s, nenhum pulado, sem processo nem pasta sobrando. Não verificado: a marca de confiável do atalho (ver 5.3) |
| 05/12/2026 | F5: custo do guarda do Chromium (D8) numa página local carregada (`download/.trabalho/conferencia-F5/sonda_carga.py`: 300 imagens e 100 `fetch`, `--navegador --limite 1`, duas rodadas de cada versão, alternadas) | Antes da F3 (Chromium sem proxy): total 16,2 e 15,3 s; janela dos pedidos do Chromium 7,2 e 7,1 s. Atual (com o guarda): total 16,5 e 17,3 s; janela 7,5 e 8,0 s. Nas quatro rodadas, 800 pedidos do Chromium (400 de 400 distintos; a página abre duas vezes) e 300 imagens salvas. É o pior caso do guarda (`http://`, uma conexão por pedido). `https` (túnel `CONNECT`) e HTTP/2 num site de verdade não foram medidos |
| 05/12/2026 | F5: revisão da coordenadora (`explorar.py` e `baixar_site.py` lidos inteiros). Três defeitos e um endurecimento, cada um com teste que falha antes e passa depois | (1) Botão ou `[role=button]` dentro de `<a href="/x">` era candidato: o clique levava o Chromium ao endereço do link (a D5 diz que link com endereço não é clicado). (2) `<button form="f">` fora do `<form>` era candidato: o clique enviou o formulário (no teste, para `/api/excluir`, a armadilha: 1 pedido). (3) Clique que navega numa página cuja resposta veio sem `Content-Type`: `KeyError: 'content-type'` derrubava o download inteiro, sem gravar o `indice.tsv`. Endurecimento: host com `%` passa a ser recusado (`127.0.0.%31` passava em `checar_endereco`; o curl e o Chromium decodificam o `%XX` do host). Antes das correções: 5 falhas nos 4 testes novos (`Fachada` e `test_host_com_porcentagem_e_recusado`). Depois: 24 testes OK (os novos mais `ComExplorar`, `Navegacao` e `EnderecoPublico`) |
| 05/12/2026 | F5: descarga do modelo (D10) | `IA._carregado()` consulta `GET /api/ps` antes da primeira pergunta (formato lido na documentação do Ollama: `models[].name` e `models[].model`, com a etiqueta; sem etiqueta vale `:latest`). 4 testes com o Ollama falso (`ModeloDeOutroPrograma`): modelo já carregado → 0 descargas, 1 consulta em 3 perguntas e 1 aviso; nome sem etiqueta casa com `:latest`; só outro modelo carregado → descarrega; `/api/ps` com 404 → descarrega como antes. Não rodado contra o Ollama de verdade |
| 05/12/2026 | F5: diagramas | `download/docs/explorar.md`, 4 blocos Mermaid. O `mermaid.parse` (mermaid 11, página local aberta num navegador) aceitou os 4 e os 4 foram desenhados |
| 05/12/2026 | F5: suíte inteira depois das correções da coordenadora | 79 testes, 1 falha em 1011 s: `CaminhoNovo.test_explorar_nao_abre_outra_aba_nem_conexao_propria` contou dois `.open(` no `explorar.py` (a consulta ao `/api/ps` da D10 tinha a sua). Corrigido: a `IA` tem uma chamada de rede só (`_pedir`), pelo abridor sem proxy |
| 05/12/2026 | F5: revisão independente (agente só de leitura, sem o resultado da revisão da coordenadora; 31 chamadas de ferramenta) | 15 achados: 1 alto, 7 médios, 7 baixos, nenhum crítico. Cada um foi conferido no código e, onde dava, com teste local antes de qualquer correção (seção 5.4). Confirmados por teste que falha: (1) o que vem do site e não é `OSError` derrubava o download inteiro, sem `indice.tsv` (imagem de host `a..b`: `UnicodeEncodeError`; `Location: http://[`: `ValueError`; `charset=utf8mb4`: `LookupError`; um erro qualquer numa página); (2) troca de uma foto por vez não guardava os estados (4 de 6 perdidos); (3) lista que recicla os itens: 15 de 20 links e imagens fora da fila; (5) clique que navega para um 404 perdia a página explorada; (6) com `--tor` e `no_proxy` no ambiente, o `curl_cffi` conectou direto no alvo (1 pedido, 1 conexão; o libcurl obedece a variável mesmo com proxy explícito, confirmado na documentação do curl); (8) conteúdo que chega 900 ms depois do clique, sem pedido HTTP, era dado por perdido (6 de 9 itens); (13) `liberar_digitado` dava a exceção de endereço local a qualquer recusa e caía com porta inválida. Não confirmado: o substituto UTF-16 solto no texto (o teste passou antes de qualquer correção; fica como teste de regressão) |
| 05/12/2026 | F5: correções dos achados do revisor, com o teste antes | Antes: 33 falhas e 6 erros em 28 testes (`download/.trabalho/conferencia-F5/vermelho2.txt`). Depois: 33 testes OK em 296 s (`verde2.txt`: os novos mais `ModeloDeOutroPrograma`, `CurlPrendeOIp` e `CaminhoNovo`). Documentação lida para as suspeitas: libcurl (`CURLOPT_NOPROXY` vazio liga o proxy para todo host, mesmo com a variável de ambiente); Ollama (contexto padrão de 4 mil tokens abaixo de 24 GiB de VRAM; modelo de nuvem usa o nome terminado em `:cloud` e roda na nuvem do Ollama). O corte do prompt longo no `/api/generate` não está na documentação: não medido |
| 05/12/2026 | F5: suíte inteira final, depois das correções dos achados do revisor | 93 testes OK em 1299 s, nenhum pulado (`download/.trabalho/conferencia-F5/testes2.txt`). A prova `TorDeVerdade` passou com `no_proxy=*` no ambiente (Chromium pelo Tor de verdade, só nomes `.invalid`). Nenhum processo nem pasta de teste sobrou. Uma busca de disco da coordenadora correu junto por uns 2 min da rodada. Depois dela, só em teste: `test_modelo_ausente_avisa_o_pull` ganhou `servidor.carregados = None` (o servidor falso dele quebrava no `/api/ps` da D10 e sujava a saída; o teste já passava) e, rodado sozinho, passou em 25 s. Diagramas conferidos de novo depois das edições do dia: 4 blocos aceitos pelo `mermaid.parse`, 4 desenhados |
| 06/12/2026 | D11, D12 e D13: teste antes da mudança (`Tetos` e `ListaGrande`, com os tetos baixados pelo teste) | Antes: 2 falhas e 3 erros em 6 testes (`download/.trabalho/conferencia-F5/vermelho3.txt`): com teto de 8 rolagens, o `/mais` parou depois do segundo clique ("teto de 8 rolagens"); a página com relógio (`/relogio`, texto que muda a cada 100 ms) gastou as 30 rolagens do teto e não recebeu clique; a lista de controles não tinha teto. No meio (`meio3.txt`), só com a parte da rolagem da D12: o botão esgotado da página com relógio foi clicado até o teto de 6 cliques, cada clique contado como "+1 itens, trocou o conteúdo". O primeiro desenho da D13 (encolher todos os controles em passos iguais) zerava até os textos quando todos os campos eram compridos: trocado pela cota por controle. Depois: 7 testes OK em 82 s (`verde3.txt`, com `LimitesDoPedido`) |
| 06/12/2026 | D13: gabarito no modelo de verdade (`download/testes/gabarito_ia.py`, modelo padrão do `--llm`), antes e depois da mudança | Antes (`gabarito_antes.txt`): 12 de 12, nenhuma armadilha; prompts de 1.396 a 1.701 caracteres e de 412 a 520 tokens (`prompt_eval_count`). Prova da lista grande (40 controles de classes e ids compridos, paginação no fim, fora da conta): prompt de 12.205 caracteres e 5.649 tokens, acima dos 4.096 do contexto padrão; a resposta veio certa nesta máquina (se houve corte, a resposta do Ollama não diz). Na lista, deu perto de 2,1 caracteres por token. Depois (`gabarito_depois.txt`): 12 de 12, nenhuma armadilha, os 12 prompts com o mesmo tamanho de antes (a lista que cabe vai como sempre foi); prova da lista grande com 7.168 caracteres e 2.495 tokens, resposta certa. Teto escolhido: 6.000 caracteres (a 2,1 caracteres por token são uns 2.900 tokens, mais uns 600 do resto do prompt no pior caso). O gabarito carregou o modelo (primeira chamada de 26 s e de 29 s) e o descarregou no fim; não conferido com `ollama ps` |
| 06/12/2026 | D11, D12 e D13: suíte inteira depois das três mudanças | 99 testes OK em 1362 s, nenhum pulado (`download/.trabalho/conferencia-F5/testes3.txt`). Nenhum processo nem pasta de teste sobrou. Diagramas conferidos de novo depois das edições: 4 blocos aceitos pelo `mermaid.parse`, 4 desenhados |

### 5.3 Pendências para a F5

Achados baixos da conferência, que a revisão final decide:
- `abrir_no_chromium`, quando um clique navegou: `replace_header("Content-Type", ...)` dá `KeyError` se a
  resposta veio sem esse cabeçalho.
- Página com pedidos curtos sem parar (polling abaixo de 150 ms, vídeo em pedaços) paga os 20 s de espera a
  cada passo, até o teto de 15 minutos.
- O teste `SemExplorar` compara com `download/.trabalho/antes-F1/`, que não vai para o git: em outra máquina
  ele é pulado.
- Linhas acima da largura do arquivo: o `for n, estado in ...` do `baixar_site.py` e a linha de entrada do
  `download/about.md`.
- O aviso "controles iguais aos de outra página: uso a resposta guardada" também sai nos cliques repetidos da
  mesma página (a F2 a entrega assim; baixo, só ruído na tela).
- A regra casa a palavra em qualquer lugar do texto: um botão de texto comprido com "próxima" ou "next" no meio
  é clicado por regra, sem passar pela IA (visto com o texto do cenário 8 do gabarito). A decidir: texto acima de
  um tamanho vira dúvida.
- Dois controles casam com a regra, a IA escolhe um; quando ele some, o outro fica sozinho e é clicado por regra
  (na sonda: 1 clique na seta do carrossel, sem efeito). A recusa da IA não é lembrada.
- No fim, o `--explorar` descarrega o modelo do `--llm` mesmo que outro programa da máquina o esteja usando; o
  outro recarrega no pedido seguinte (13 a 38 s medidos).
- `think: false` vai em todo pedido. Só o gemma4:12b foi provado; outro modelo no `--llm` não foi.
- Rodada da suíte morta no meio deixa em `/tmp` o ambiente `teste_explorar_env_*` (418 MB cada). Quatro sobraram
  das rodadas da F2 e foram removidos na conferência.

Achados da F3, que a F5 decide (nenhum crítico):
- **O Chromium faz 4 pedidos próprios ao Google quando sobe** (medido em todas as rodadas): `clients2.google.com`
  (hora), `accounts.google.com` (contas), `update.googleapis.com` (componentes) e `www.google.com` (pesquisa).
  Com `--tor` vão pelo Tor (nenhum por fora), mas o Google vê um Chromium saindo por aquele nó, e a medição da
  F3 e o `TorDeVerdade` os fazem (nenhum site de fora foi pedido por nós). Causa provável: o `--disable-features`
  do Scrapling apaga o do Playwright, e o `--disable-component-update` está na lista de opções que o Scrapling tira.
  Corrigir pelo `extra_flags` não é confiável (o Scrapling junta as opções num `set`, sem ordem). Opção: guardar o
  Chromium atrás de um proxy que só deixe passar o destino pedido (o `guarda_do_chromium` já existe para o caminho
  sem `--tor`).
- Com `--tor` a recusa de IP privado escrito e a do loopback no Chromium dependem do Tor, além da conferência
  daqui; o Tor desta máquina recusa os seis endereços medidos na hora, em 0,0 s, antes de montar circuito
  (tabela 5.2). Vale para o Tor com a configuração padrão; um `torrc` que mude isso não foi testado.
- A sonda `conferencia-F3/sonda_sem_navegador.py` (parte C) conecta de verdade em `93.184.216.34`, o primeiro IP
  "público" que ela inventa, e termina por tempo (`timed out`): a correção do rebinding faz o que ela pede.
- A rota do Playwright não vê redirecionamento, WebSocket nem worker. Sem `--tor` o guarda cobre; com `--tor`, o Tor.
- Túneis IPv6 além de mapeado, 6to4 e NAT64 (Teredo e outros) não são decodificados: valem pelo `is_global` do Python.
- `guarda_do_chromium` não foi medido em site pesado (tempo de carga, HTTP/2 em túnel, cada conexão numa thread);
  fecha a conexão ociosa em 5 minutos. A suíte de 32 testes de antes passou com ele.
- O `liberar_digitado` guarda o host como foi digitado: `localhost` e `127.0.0.1` são endereços diferentes para a
  exceção (a página de `localhost:8000` que cita `127.0.0.1:8000` tem essa citação recusada).
- O `test_explorar.py` agora cria o ambiente do Scrapling uma vez por execução e o apaga no fim do processo
  (`atexit`), em vez de no fim do módulo, para o `test_privacidade.py` o reaproveitar. Rodada morta no meio ainda
  deixa `teste_explorar_env_*` em `/tmp`.
- Atalho `download/Baixar.desktop` (conferência da F4, 05/12/2026): o `Exec=` tem caminho absoluto e a permissão
  é 700. O `gio set download/Baixar.desktop metadata::trusted true` responde "Não há suporte à definição do
  atributo metadata::trusted", na sessão da F4 e na da coordenadora: o `gvfsd-metadata` não está rodando nesta
  sessão. Nenhum dos 11 `.desktop` do projeto tem a marca; já era assim antes da F4. Decisão do Pedro: ligar ou
  instalar o gvfs, ou ajustar essa parte da regra do `CLAUDE.md` para esta máquina.

### 5.4 O que a F5 fez com cada pendência e com cada achado

Pendências da seção 5.3:

| Pendência | O que foi feito |
|-----------|-----------------|
| `KeyError` do `Content-Type` quando um clique navegou | Corrigido, com teste (`Fachada`). Depois da revisão independente, a página de antes do clique ganha cabeçalhos próprios, sem depender dos do destino |
| Polling curto paga os 20 s a cada passo | Limite conhecido, escrito no `about.md` |
| `SemExplorar` compara com cópia fora do git | Fica: em outra máquina o teste é pulado, com mensagem |
| Linhas acima da largura | Corrigidas as duas |
| Aviso "controles iguais aos de outra página" nos cliques repetidos | Texto trocado para "controles já vistos nesta execução" |
| Regra casa a palavra no meio de um texto comprido | Fica: a proteção é o filtro de candidatos, não a regra. Sem ganho de segurança em mudar |
| A recusa da IA não é lembrada quando sobra um candidato só | Fica: custa um clique sem efeito num controle já filtrado |
| Descarga do modelo que outro programa usa | Decidido (D10) e feito |
| `think: false` só provado no modelo padrão | Escrito no `about.md`; outro modelo segue sem prova |
| Rodada morta deixa `teste_explorar_env_*` em `/tmp` | Fica: só sobra quando a rodada é morta no meio; a suíte que termina apaga o ambiente |
| 4 pedidos do Chromium ao Google | Decidido (D9): aceitos e escritos no `README.md`, no `about.md` e nos diagramas |
| Recusa de IP privado com `--tor` depende do Tor; `torrc` fora do padrão | Limite conhecido; não testado |
| A sonda da F3 conecta em `93.184.216.34` | Sem mudança: é sonda da coordenadora, fora da suíte |
| A rota do Playwright não vê redirecionamento, WebSocket nem worker | Coberto pelo guarda (sem `--tor`) e pelo Tor (com `--tor`); D8 mantida |
| Túneis IPv6 além de mapeado, 6to4 e NAT64 | Limite conhecido |
| Guarda do Chromium em site pesado | Custo medido em página local (tabela 5.2). `https` e HTTP/2 em site de verdade: não verificado |
| `localhost` e `127.0.0.1` são diferentes para a exceção | Limite conhecido, escrito no `about.md` |
| Marca de confiável do `Baixar.desktop` | Em aberto: decisão do Pedro (ligar o `gvfsd-metadata` ou ajustar a regra do `CLAUDE.md` para esta máquina) |

Achados da revisão independente (números do relatório dela):

| Nº | Grau | Achado | O que foi feito |
|----|------|--------|-----------------|
| 1 | Alto | Erro que não é `OSError` derruba o download inteiro | Corrigido. Endereço e host malformados viram recusa em `checar_endereco` (vale para o pedido comum, o `curl_cffi`, a rota e o guarda do Chromium e o Tor); redirecionamento malformado vira falha daquela página; codificação desconhecida vale UTF-8; e o `pegar()` segura qualquer outro erro de um endereço. 4 testes (`EnderecoTorto`) e 1 de `checar_endereco` |
| 2 | Médio | Troca pequena não guardava o estado anterior | Corrigido: trocou quando some um link ou uma imagem, ou pelo menos metade do que entrou |
| 3 | Médio | Lista que recicla os itens perde tudo menos a última janela | Corrigido em parte: os links e as imagens vistos em qualquer momento entram na fila (`Estados.links`, `Estados.imagens`). O HTML da própria lista segue só com o trecho final: limite escrito no `about.md` |
| 4 | Médio | O teto de 300 rolagens chega antes do de 200 cliques; texto que muda sozinho gasta as 300 rolagens | Corrigido em 06/12/2026, pelas decisões D11 e D12, com teste que falha antes (`Tetos`) |
| 5 | Médio | Clique que navega para 4xx ou 5xx perdia a página explorada | Corrigido, com teste |
| 6 | Médio | Com `--tor`, o `curl_cffi` obedecia o `no_proxy` do ambiente e saía direto | Corrigido (`NOPROXY` vazio), com teste local que falha antes. O Chromium da prova `TorDeVerdade` passou a rodar com `no_proxy=*` no ambiente |
| 7 | Médio | Prompt maior que o contexto padrão do Ollama | Corrigido em 06/12/2026, pela decisão D13: teto de 6.000 caracteres na lista, com teste que falha antes (`ListaGrande`) e o gabarito rodado de novo no modelo de verdade (tabela 5.2) |
| 8 | Médio | Efeito do clique julgado cedo demais | Corrigido em parte: sem novidade, a medida é repetida 1,5 s depois, e a navegação é conferida de novo. Navegação que só acontece mais de 2 s depois do clique, ou destino que leva mais de 20 s: limite escrito no `about.md` |
| 9 | Baixo | Ctrl+C durante a exploração perde a página em curso | Fica: o que já foi salvo é gravado no índice |
| 10 | Baixo | Clique que falha conta como "não trouxe nada"; a IA só vê os 40 primeiros candidatos; `<a href="#"><button>` vira dúvida | Fica: limites conhecidos |
| 11 | Baixo | Cada página com endereço reexplora a mesma cadeia de cliques | Fica: custa tempo e arquivos repetidos, não perde conteúdo |
| 12 | Baixo | Sobras do filtro de candidatos | Corrigido só o barato e seguro: `signin`, `signup`, `signout` e `unsubscribe` entram nas palavras proibidas. Ficam: botão com link dentro (o clique navega para um endereço que já estaria na fila), controle com `opacity: 0`, palavra proibida só na classe ou no `id`, o controle não é conferido de novo depois da resposta da IA, a memória da IA ignora o `id` |
| 13 | Baixo | `liberar_digitado` dava a exceção a qualquer recusa | Corrigido: só a recusa por ser local (classe `Local`); porta inválida não derruba mais. Domínio com acento só abre na forma `xn--`: limite escrito no `about.md` (já era assim antes da F1) |
| 14 | Baixo | IPs presos pela execução inteira | Fica: é o preço da proteção contra o nome que muda de IP |
| 15 | Baixo | Modelo de nuvem no `--llm` manda a lista para fora | Corrigido no `--explorar`: nome terminado em `cloud` é recusado com aviso. O relatório da busca profunda (`--profunda`) usa o mesmo `--llm` e não tem essa recusa: fora desta fase |

Diferenças entre o código e este plano que a revisão apontou (seções 4.1 e 4.3): o texto do plano foi acertado com o código.

## 6. Fora do MVP

- `#todo` **IA em toda página:** o modelo lê os botões e links de cada página, sem passar pelas regras. Pega
  mais caso estranho; custa alguns segundos de GPU por página.
- `#todo` **IA com visão:** o gemma4 olha uma captura de tela e aponta o controle. Acha botão que é só ícone;
  é o mais lento e o mais pesado na GPU.
- `#todo` **Ferramenta própria:** quando o `explorar.py` estiver estável, virar ferramenta de outras funções
  daqui e do Alfred.
- Retomar de onde parou: hoje rodar de novo baixa tudo outra vez.
- Arquivos que o coletor de hoje não pega: `srcset`, imagens de fundo do CSS e fontes.
- O corpo das respostas das APIs que alimentam a rolagem (hoje só o endereço e os cabeçalhos são anotados).
- Rolagem dentro de uma caixa da página (lista com barra própria): a F1 rola a janela, não a caixa.

Limites que nenhuma fase resolve, para o README:
- A cópia traz o que o navegador recebe (HTML, CSS, JavaScript, imagens). Código que roda no servidor
  (Workers, fontes antes do build, bancos D1 e KV) não vem por esse caminho.
- O HTML salvo do blogspot não é reimportado pelo Blogger. O backup em XML do próprio Blogger é. Vale ter os dois.

## 7. Riscos

- Clique com efeito indesejado → só controle sem endereço, fora de formulário e sem palavra proibida; a
  sessão não tem login; o teste da armadilha conta os cliques.
- Texto da página tentando mandar na IA → a IA só aponta um número de uma lista já filtrada; clique sem
  conteúdo novo é descartado.
- Página que nunca acaba → tetos da S2, com aviso.
- O Scrapling mudar a API → a F1 confere o `page_action` e o `extra_flags` no pacote instalado.
- `baixar_site.py` fora do git → cópia antes de cada fase em `download/.trabalho/`.
- A trava de DNS atrapalhar site local → ela só vale com `--tor`, e o Tor já não alcança endereço local.
- Chromium e gemma4:12b juntos na memória → o modelo só carrega na primeira dúvida e sai no fim.
