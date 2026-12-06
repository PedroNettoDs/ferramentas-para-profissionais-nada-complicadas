# download/

Baixar da internet para a máquina: vídeos, perfis do TikTok e sites inteiros, com investigação opcional do
endereço. Cada script funciona sozinho no terminal; a janela só monta a linha de comando deles.

## Arquivos

- `baixar_vid.py`: baixa vídeos pelo yt-dlp, com o título como nome do arquivo.
- `baixar_tiktok.py`: baixa um perfil inteiro do TikTok ou um vídeo só.
- `baixar_site.py`: salva o HTML de cada página de um site e os arquivos que elas usam.
- `explorar.py`: módulo que o `baixar_site.py` importa para o `--explorar`. Não roda sozinho.
- `testes/`: `site_prova.py` (servidor local de prova e o `Contador` de pedidos), `ollama_falso.py` (Ollama falso),
  `test_explorar.py` e `test_privacidade.py` (unittest), `gabarito_ia.py` (prova do gemma4:12b de verdade, fora do
  `discover`) e `medir_tor.py` (mede o registro de rede do Chromium com `--tor`; roda sozinho e no teste).
- `busca_profunda.py`: módulo que o `baixar_site.py` importa para o `--profunda`. Não roda sozinho.
- `docs/explorar.md`: diagramas do `--explorar` (Mermaid): o que acontece em cada página, a IA na dúvida e por
  onde cada pedido sai.
- `Baixar.desktop`: atalho que abre a janela `interfaces/target/release/baixar`
  (campos em `interfaces/src/bin/baixar.rs`).

Os `.mp4` que aparecem aqui são resultado de download e estão no `.gitignore` (`download/*.mp4`). Pasta de
site baixado (`<domínio>/`) também é resultado, mas não está no `.gitignore`.

## `baixar_vid.py`

- Entrada: URLs (posicionais), `-f` (arquivo com uma URL por linha; `#` comenta), `-o` (pasta; padrão: a
  atual), `-q` (altura máxima, ex.: 720), `--cookies`, `--navegador`, `--tor`.
- Pasta existente passada por último, sem `-o`, vira o destino em vez de URL.
- Cookies: `--navegador=<nome>` usa os cookies de login daquele navegador (chrome, firefox, edge, brave,
  opera, vivaldi, safari). `--cookies` sozinho usa o firefox. Sem nenhum dos dois, o pedido vai sem login, e
  o YouTube pode responder `Sign in to confirm you’re not a bot`.
- Saída: `<destino>/<título>.<ext>`: melhor vídeo mais melhor áudio (`bv*+ba/b`), juntados em `.mp4` pelo
  ffmpeg. Endereço que é vídeo e playlist ao mesmo tempo baixa só o vídeo (`noplaylist`).
- O pedido imita um Chrome (`curl_cffi`); sem isso alguns sites respondem 403.
- Com `--tor`: `rede_tor()` do `rede/tor.py`. O que só o ffmpeg, o rtmpdump ou outro programa externo
  baixaria (live, RTMP, RTSP) é recusado, porque eles não usam o SOCKS e sairiam direto.

## `baixar_tiktok.py`

- Entrada: `alvo` (`@usuario`, URL do perfil ou URL de um vídeo) e `-o`. Não tem opção de Tor.
- Perfil: os vídeos vão para `./<usuario>/` (ou o `-o`). `.baixados.txt` na pasta registra o que já veio;
  rodar de novo baixa só o que falta. Um vídeo com erro não interrompe o resto.
- Vídeo único: vai para a pasta atual (ou o `-o`), sem `.baixados.txt`.
- Nome: `<data de publicação> - <título> [<id>].<ext>`, mais um `.description` com a descrição completa.
- Um segundo de pausa entre pedidos: sem ela o TikTok responde 429 no meio da listagem e corta o perfil.

## `baixar_site.py` e `busca_profunda.py`

- Entrada: `url`, `-o` (padrão `./<domínio>`), `--limite` (páginas), `--respeitar-robots`, `--tor`,
  `--navegador` (aqui é marca: abre cada página num Chromium), `--explorar`, `--profunda`, `--llm` (padrão `gemma4:12b`).
- Segue os redirecionamentos, inclusive os da própria página (meta refresh, `location.replace`), soma as
  páginas do `sitemap.xml` e segue os links do mesmo domínio até acabar ou chegar ao `--limite`.
- Saída: `paginas/` (HTML como o servidor mandou), `arquivos/` (CSS, JavaScript, imagens, por domínio) e
  `indice.tsv` (arquivo e endereço de origem). Rodar de novo baixa tudo outra vez e sobrescreve.
- Host que barra (403, 406, 429, 503) passa a ser pedido como Chrome pelo `curl_cffi`; o que barra até isso
  abre no Chromium pelo Scrapling. Certificado inválido não para o download: sai o aviso e o pedido segue.
- Ctrl+C (ou Cancelar na janela) para de baixar e segue com o que já veio.
- `--explorar` (na janela, a marca "Explorar"): liga o Chromium sozinha (como o `--navegador`) e, em cada página,
  o `explorar.py` rola até três medidas seguidas sem novidade e clica em "próxima" e "carregar mais" quando o
  controle não tem endereço próprio (`button`, `[role=button]`, `<a>` sem `href`, com `#` ou `javascript:`;
  visível, habilitado (sem `disabled` nem `aria-disabled="true"`), fora de `<form>` e sem o atributo `form`, que
  liga o botão a um formulário de fora; sem palavra proibida como excluir, sair, comprar, também escrita junta:
  `signin`, `signup`, `signout`, `unsubscribe`). Controle dentro de um link com endereço (`<a href="/x"><button>`)
  vale pelo endereço do link: não é clicado.
  Regras primeiro: um candidato casa, é clicado. Nenhum ou
  mais de um casa: é a dúvida (`na_duvida()` em `explorar.py`), e a lista dos candidatos (até 40: número, tag,
  texto cortado em 80 caracteres, `aria-label`, `title`, `id`, classes, mais o endereço e o título da página) vai
  para a IA local. Tetos por página,
  fixos no código: 300 rolagens seguidas (a conta volta a zero a cada clique que traz conteúdo), 200 cliques,
  15 minutos, com aviso na tela. O HTML salvo é o estado final
  (`paginas/<nome>.html`); quando um clique troca o conteúdo em vez de somar, cada estado também vira
  `paginas/<nome>__parte-N.html` (só os estados anteriores ao final; o final é o `<nome>.html`). Trocou: sumiu
  da página um link ou uma imagem, ou sumiu pelo menos metade do que entrou (uma foto por vez também conta).
  Links e arquivos de todos os estados entram na fila e no `indice.tsv`, e também os links e as imagens que a
  página mostrou em algum momento e depois tirou (`Estados.links` e `Estados.imagens`): numa lista que recicla
  os itens da tela, o HTML salvo tem só o trecho final, mas a página de cada item e cada imagem são baixadas.
  Clique sem novidade na primeira medida ganha uma segunda, 1,5 s depois (conteúdo que chega sem pedido HTTP:
  temporizador, WebSocket); só então o controle é descartado.
  Depois de cada rolagem e clique, espera os pedidos que a página disparou terminarem (até 20 s por pedido;
  o que passa disso, como long-poll, é ignorado dali em diante; página com pedidos curtos sem parar, como
  polling abaixo de 150 ms ou vídeo em pedaços, paga os 20 s a cada passo, até o teto de 15 minutos).
  Clique que muda o endereço sem trocar de
  documento (`pushState`) é clique normal. Clique que navega de verdade: a página é salva como estava antes
  do clique, e o endereço novo entra na fila como um `<a href>` (o laço abre e explora por conta própria);
  vale também quando o destino responde 404.
  Novidade, na rolagem e no clique: a página cresceu, ou entrou link, imagem ou mais de 2 linhas de texto. Uma
  ou duas linhas de texto novas, e só isso, é texto que muda sozinho (relógio, contagem regressiva): não conta.
  Limites: clique que traz só 1 ou 2 linhas de texto, sem link, sem imagem e sem a página crescer, vale como
  "nada de novo" e o controle é descartado; página com mais de 2 linhas que mudam sozinhas ainda gasta as 300
  rolagens, avisa o teto e não recebe clique; navegação que só acontece mais de 2 s depois do clique não é
  notada.
  O Scrapling lê o HTML (`p.body`) depois do `page_action`, que é por chamada de `fetch`.
  **IA na dúvida:** a classe `explorar.IA` chama o Ollama (`/api/generate`, modelo do `--llm`, `stream` falso,
  `think` falso, `temperature` 0, `format` preso ao esquema `{"indice": número ou null, "tipo": "proxima" |
  "carregar_mais" | "nenhum"}`). O código confere: o índice precisa existir na lista e o tipo estar no esquema,
  senão vale "nenhum" e nada é clicado; a IA só tem como apontar um candidato que já passou do filtro. O texto
  da página é dado: o prompt avisa o modelo, mas a garantia é essa conferência. O clique segue o caminho de
  sempre (mede o efeito; sem conteúdo novo, o controle é descartado). A memória é por conjunto de candidatos
  (tag, texto, `aria-label`, `title` e classes; sem `id`, que em blog muda a cada postagem) e dura a execução
  inteira: guarda a resposta da IA e o "cliquei e não trouxe nada" (só quando nenhum clique desse conjunto
  trouxe conteúdo em página alguma da execução: uma página de lista curta não apaga o que a IA acertou em
  outra), e página de mesmo layout não pergunta de novo. A tela mostra
  `IA escolheu "Trazer o resto" (carregar mais)` ou `IA respondeu "nenhum"…`. Ollama fora do ar ou modelo
  ausente: avisa uma vez (`ollama serve`, `ollama pull <modelo>`) e segue só com as regras; o download termina.
  No fim (também com Ctrl+C), se a IA foi usada, o `baixar_site.py` descarrega o modelo (`keep_alive: 0`).
  Antes da primeira pergunta, a `IA` consulta o `/api/ps` do Ollama: se o modelo já estava na memória (outro
  programa o usa), avisa na tela e não o descarrega no fim.
  O endereço do Ollama é `http://localhost:11434`; a variável de ambiente `EXPLORAR_OLLAMA_URL` o troca (os
  testes usam um falso), mas só `127.0.0.1`, `localhost` e `::1` são aceitos: outro endereço é recusado com
  mensagem e a exploração segue só com as regras. A chamada vai direto (sem proxy, sem seguir redirecionamento),
  nunca pelo Tor, também com `--tor` (exceção aceita no `CLAUDE.md`). Modelo de nuvem do Ollama (nome do `--llm`
  terminado em `cloud`, como `x:cloud`) é recusado com aviso e a exploração segue só com as regras: o Ollama local
  mandaria a lista de controles para a nuvem dele. A lista de controles tem um teto de 6.000 caracteres (`LISTA`
  em `explorar.py`), para caber no contexto padrão do Ollama (4 mil tokens com menos de 24 GiB de VRAM): passando
  dele, cada controle fica com a sua parte da lista e encolhe os campos até caber, nesta ordem: classes, `id`,
  `title`, `aria-label` e, por último, o texto. Nenhum controle sai da lista e a tela avisa. O pedido não fixa o
  `num_ctx` (fixar recarregaria o modelo que outro programa já tinha na memória). O teto é em caracteres, não em
  tokens: escrita que gasta mais tokens por caractere (chinês, japonês) pode passar do contexto mesmo assim.
- **Endereço público** (`checar_endereco` e `conferir` em `baixar_site.py`): antes de cada pedido (comum, modo
  navegador do `curl_cffi` e Chromium), de cada redirecionamento e de cada arquivo que a página cita, o endereço
  é conferido: só `http` e `https`; IP escrito precisa ser de fora, em qualquer forma (`127.1`, `0x7f.0.0.1`,
  `2130706433`, `0177.0.0.1`, `[::1]`, `[::ffff:127.0.0.1]`, 6to4 e NAT64 valem pelo IPv4 que carregam); ficam de
  fora loopback, `10/8`, `172.16/12`, `192.168/16`, `169.254/16`, `100.64/10`, `0.0.0.0` e multicast. `localhost`,
  `*.localhost`, nome sem ponto e `.local`, `.localdomain`, `.lan`, `.internal`, `.intranet`, `.corp`, `.home`, `.home.arpa` são
  recusados sem consulta de DNS. Endereço com `\`, espaço ou caractere de controle é recusado antes de tudo (o
  navegador lê `\` como `/`, e `http://127.0.0.1\@exemplo.com/` teria host diferente no Python e no Chromium). Host
  com `%` também é recusado (o curl e o Chromium decodificam o `%XX` do host, `127.0.0.%31` vira `127.0.0.1`; o
  Python, não); por isso domínio com acento só abre escrito na forma `xn--`. Endereço ou host malformado
  (`http://[`, `a..b`, rótulo de mais de 63 letras) é recusado.
  Sem `--tor`, o nome é resolvido (`getaddrinfo`, uma vez por nome por execução) e
  todo IP devolvido precisa ser público, e a conexão abre **nesse IP** (`conectar_em`; o TLS segue com o nome): um
  nome que muda de IP entre a conferência e a conexão não alcança outro destino. No `curl_cffi` o mesmo vem da opção
  `RESOLVE` do curl (`prender_nome`). Com `--tor`, o nome não é resolvido nesta máquina (o Tor o resolve na
  saída e recusa o que for privado): só o IP escrito é conferido; e o `curl_cffi` recebe `NOPROXY` vazio, porque
  o curl obedece o `no_proxy` do ambiente mesmo com o proxy posto pelo programa e o host listado ali sairia
  direto. Recusa é falha: `recusado: <endereço>
  (<motivo>)` na tela, um registro com `"recusado": true` no tráfego, uma falha na conta, e nenhuma nova tentativa
  por outro caminho (a conferência fica dentro de `pedir`, `pedir_como_navegador` e `abrir_no_chromium`, antes de
  qualquer conexão; o `curl_cffi` nem chega a ser carregado). O que vem do site e não é erro de rede
  (redirecionamento para endereço malformado, codificação que o Python não conhece, que vale UTF-8, ou um erro
  que ninguém previu) falha só aquele endereço: o download segue e o `indice.tsv` é gravado.
- **Exceção do site local:** se o endereço digitado já é local (cópia de um site que roda nesta máquina), aquele
  **host com a porta** (`127.0.0.1:8000`) é aceito, com `Aviso:` na tela (`liberar_digitado`, variável
  `LIBERADO`). O esquema não conta (`https://127.0.0.1:8000` é o mesmo serviço); outra porta ou outro nome local
  (`127.0.0.1:5432`, `localhost:8000`, `127.0.0.2:8000`) segue recusado. O motivo da porta: só o host deixaria uma
  página copiada pedir qualquer outro serviço da máquina (banco, painel, Ollama) em outra porta; a porta é o que
  identifica o serviço que a pessoa mandou copiar. O preço: página em `:3000` que chama uma API local em `:8000` tem
  essas chamadas recusadas (anotadas na tela); copie cada serviço numa execução. Com `--tor` o Tor não alcança
  endereço local, então a exceção só avisa. Endereço digitado público nunca ganha exceção, e só a recusa por
  ser local a dá (classe `Local`): endereço digitado com porta inválida ou host com `%` é só recusado.
- **No Chromium** há duas camadas. (1) Uma rota do Playwright em cada aba passa o endereço de cada pedido da
  página por `conferir`; o local é abortado (`blockedbyclient`). Ela só vê o primeiro endereço de cada pedido (o
  Playwright não a chama nos redirecionamentos) e não vê WebSocket nem worker. (2) Sem `--tor`, o Chromium pede
  tudo por um proxy local (`guarda_do_chromium`: `http://127.0.0.1:<porta do sistema>`, com
  `--proxy-bypass-list=<-loopback>`): cada destino, inclusive redirecionamento, iframe, WebSocket e preconnect, passa
  por `conferir` e só então conecta, no IP que a conferência viu (o nome não é resolvido duas vezes); a recusa vira
  `403` e fica anotada. Uma conexão com o guarda atende **um pedido** `http://` só: depois que o servidor começa a
  responder, qualquer byte novo do Chromium fecha a conexão (ele repete o pedido numa conexão nova); sem isso, um
  servidor que ignora `Connection: close` receberia o pedido seguinte, que pode ser de outro site, sem conferência.
  O túnel `CONNECT` (https, ws) é um por destino e fica como está. Com `--tor`, o Chromium fala com o SOCKS do Tor, o loopback também vai ao Tor
  (`--proxy-bypass-list=<-loopback>`) e o Tor o recusa: um pedido a `127.0.0.1:<porta>` de uma página pública não
  sai por fora.
- **Trava de DNS** (só com `--tor`): o Chromium sobe com `--host-resolver-rules=MAP * ~NOTFOUND , EXCLUDE
  127.0.0.1` pelo `extra_flags` do Scrapling: nenhum nome é resolvido nesta máquina, nem pelo pré-carregamento
  (`dns-prefetch`, `preconnect`). O Playwright já passa uma regra igual, mas entre aspas, e o Chromium não a aplica
  (no registro de rede os nomes seguiam intactos); a daqui, sem aspas, vale (os pedidos de resolução passam a
  ser `~notfound`). A `IA` do `--explorar` fica fora de tudo isso: só `127.0.0.1`, `localhost` e `::1`.
- **Fica de fora:** com `--tor`, IP privado escrito é conferido aqui e o Tor o recusa na hora (`10.0.0.1`,
  `192.168.1.1`, `127.0.0.1`, `169.254.169.254`, `172.16.0.1`, `100.64.0.1`: medido pela coordenadora). Quando o Chromium sobe, ele faz por conta própria 4 pedidos ao Google (hora,
  contas, componentes e pesquisa), que não citam o site baixado: com `--tor` vão pelo Tor; sem ele, saem do IP da
  máquina (ver `PLANO.md`, seção 5.3). O `busca_profunda.py`
  consulta o endereço digitado (DNS, RDAP, WHOIS), não o que a página cita: fica fora da conferência.
- `--profunda`: a pasta vira `<destino>/<link>/`, com o site em `site/`, um relatório por coleta
  (`01_redirecionamentos.md` a `08_conteudo.md`), `CHECKLIST.md`, `RELATORIO_LLM.md` e o bruto em `dados/`.
  O `baixar_site.py` cria `busca_profunda.Busca(...)`, chama `antes(cadeia)` antes do download e
  `depois(download, modelo)` no fim.

## Dependências e ambientes

- `baixar_vid.py` e `baixar_tiktok.py` criam um ambiente Python em `download/.env`, instalam `yt-dlp` e
  `curl_cffi` (o `baixar_vid.py` também o `yt-dlp-ejs`) e apagam a pasta no fim. Os dois usam a mesma pasta:
  um rodando ao mesmo tempo que o outro apaga o ambiente do primeiro.
- `baixar_vid.py` instala com `sudo apt install -y` o que faltar de `ffmpeg`, `nodejs` e `tor`, com ou sem
  `--tor`. O `yt-dlp-ejs` resolve o desafio JavaScript do YouTube e precisa do `node`.
- `baixar_site.py` usa só a biblioteca padrão. O `curl_cffi` e o Scrapling entram num ambiente temporário
  (`baixar_site_env_*` na pasta temporária) só quando precisam. O Chromium (uns 700 MB) fica em
  `~/.cache/ms-playwright` depois da primeira vez.
- `busca_profunda.py` usa o `openssl` do sistema e, sem `--tor`, o `dig`.

## Contrato

- Para fora, sem `--tor`, tudo sai do IP da máquina. A busca profunda consulta, além do site: `rdap.org`,
  `whois.iana.org` e o WHOIS que ele indica, `whois.cymru.com`, `ip-api.com` e o DNS.
- Serviço local: Ollama em `localhost:11434`, no relatório da busca profunda e, com `--explorar`, na dúvida
  das regras (a lista de controles da página nunca sai da máquina).
- O `baixar_site.py` só pede endereço público (ver "Endereço público"): uma página pública não faz a ferramenta
  chegar a outro serviço desta máquina nem da rede interna, no pedido comum, no `curl_cffi` e no Chromium.
- Com `--tor` valem as quatro garantias do `CLAUDE.md` do projeto, pelo `rede/tor.py`: tudo para fora pelo
  Tor, nome resolvido na saída, rota de cada circuito na tela e nada por fora. Na busca profunda o DNS vira
  DNS sobre HTTPS pelo Tor, e o serviço que recusar a saída do Tor fica anotado como falha.

## Espelhos

- Mudou opção, padrão ou significado de opção num script daqui → mude o campo em
  `interfaces/src/bin/baixar.rs` e recompile a janela (`cargo build --release --bin baixar` em `interfaces/`).
- Mudou a assinatura de `Busca`, `antes` ou `depois` em `busca_profunda.py` → mude as chamadas em
  `baixar_site.py`.
- Mudou `rede_tor`, `via_tor`, `abridor` ou `dns` em `rede/tor.py` → confira os três daqui que importam:
  `baixar_vid.py`, `baixar_site.py` e `busca_profunda.py`.

## Testes

`python3 -m unittest discover -s download/testes` (roda na raiz do projeto). `site_prova.py` sobe um servidor
em `127.0.0.1` (porta livre escolhida pelo sistema) com as páginas de rolagem infinita, "carregar mais",
"próxima" sem endereço e uma armadilha ("Excluir tudo") cujos cliques ele conta. `test_explorar.py` roda o
`baixar_site.py` de verdade contra ele e prova: todos os itens aparecem nos arquivos salvos; a armadilha recebe
zero cliques; com a API respondendo em 1,5 s nada se perde; `pushState` e navegação por botão (`/nav` → `/nav2` →
`/nav3`) salvam todos os itens; um pedido que nunca responde não trava a página (menos de 60 s); sem `--explorar` a saída é igual à de `download/.trabalho/antes-F1/`, fora a linha `Aviso:` da F3 (o teste
é pulado se essa cópia não existir); Ctrl+C no meio da rolagem grava o `indice.tsv` e não deixa processo filho do teste vivo.
Controle só de fachada (`/inicio-fachada`): o botão dentro de um link com endereço e o botão ligado a um formulário
pelo atributo `form` não são clicados (o formulário aponta para a armadilha, que fica em zero); e a página cuja
resposta vem sem `Content-Type`, com um botão que navega, é salva sem derrubar o download.
O que a exploração perdia (`/inicio-perdas`): uma foto por vez guarda cada estado; a lista que recicla os itens
põe os 20 links e as 20 imagens na fila; o conteúdo que chega 900 ms depois do clique, sem pedido, não é dado por
perdido; o clique que navega para um 404 não perde a página explorada. O que vem torto do site (`EnderecoTorto`,
pedido comum): imagem de host malformado, redirecionamento para `http://[`, `charset=utf8mb4` e um erro qualquer
numa página não derrubam o download. Palavras proibidas escritas juntas e modelo de nuvem recusado (nomes
fictícios) são provados sem Chromium. Os tetos (`Tetos`, com os números baixados pelo teste para caber em
segundos): a lista de "carregar mais" que pede mais rolagens que o teto vai até o fim, porque a conta volta a
zero a cada clique que traz conteúdo; a rolagem que nunca acaba ainda para no teto; e a página com um texto que
muda a cada 100 ms (`/relogio`) termina a rolagem, recebe os cliques e descarta o botão esgotado no primeiro
clique sem conteúdo.
A suíte nunca fala com o Ollama de verdade: todo processo que ela abre recebe em `EXPLORAR_OLLAMA_URL` o
endereço de um Ollama falso (`ollama_falso.py`, em `127.0.0.1`, porta livre; conta chamadas, guarda pedidos e
descargas). Provas da IA: controle que nenhuma regra reconhece ("Trazer o resto") é apontado e todos os itens
aparecem; 30 páginas do mesmo layout com `id` diferente fazem no máximo 2 chamadas; resposta ruim (índice fora da
lista, tipo fora do esquema, JSON quebrado) vale "nenhum", sem clique e com saída 0; Ollama parado ou modelo
ausente avisa o que fazer e segue; o pedido tem o modelo do `--llm`, o `format`, `temperature` 0, `think` falso,
no máximo 40 candidatos de texto até 80 caracteres, numa lista de até 6.000 caracteres (`ListaGrande`: os campos
encolhem das classes ao texto e nenhum controle sai); endereço de Ollama não local é recusado; o modelo é
descarregado no fim, menos quando o `/api/ps` do Ollama falso diz que ele já estava carregado (com e sem a
etiqueta `:latest`). Na primeira vez o teste instala o Scrapling num ambiente temporário (pip, internet) e o Chromium em
`~/.cache/ms-playwright`; o ambiente some no fim (uma vez por execução, também para o `test_privacidade.py`).
Nenhum pedido sai da máquina, fora o pip e o `TorDeVerdade` (abaixo).

`test_privacidade.py` (F3) prova a privacidade com dois hosts locais: o endereço digitado é o site de prova
(`127.0.0.1:PORTA`) e o alvo proibido é o `Contador`, outro servidor local (`127.0.0.2:OUTRA_PORTA`, ou
`127.0.0.1:OUTRA_PORTA` escrito de formas tortas) que conta pedidos e conexões. Vale como prova porque, para a
ferramenta, o alvo é um endereço local que não foi o digitado, a situação de um serviço interno citado por uma
página pública; e cada recusa tem um controle: o `baixar_site.py` de antes da F3 (`download/.trabalho/antes-F3/`) no
mesmo cenário faz o alvo receber pedidos, e o alvo digitado como local é baixado. Provas: `checar_endereco` com
resolução de nome trocada por uma falsa (formas tortas de IP local, nomes internos, esquemas, nome de fora que
resolve para IP local, host com `%`, host e endereço malformados, `--tor` sem resolver nome, a exceção só de
host e porta e só para recusa por ser local); pedido comum, redirecionamento e
nome que resolve para local, com o alvo em zero; modo navegador (host que responde 403 ao Firefox, páginas pelo
`curl_cffi`); Chromium (`--navegador`: imagem, CSS, script, `fetch` e redirecionamento da página, e a própria
página que redireciona, com o alvo em zero, a tela e o tráfego com cada recusa); o guarda do Chromium e a conexão reaproveitada (servidor que ignora `Connection: close`, com o Chromium de verdade
e 12 arquivos); o nome que muda de IP (pedido comum e `curl_cffi`); o `curl_cffi` com `--tor` e `no_proxy` no ambiente (o pedido
vai ao proxy, não direto); endereço com `\`, espaço e controle; as opções do
Chromium com e sem `--tor`; e o `explorar.py` sem aba nem conexão própria. `TorDeVerdade` usa a rede Tor (o do
sistema ou um próprio que fecha no fim; é pulado, com a mensagem do erro, se o Tor não subir): abre uma página
entregue pelo próprio Chromium (`route.fulfill`, a rede Tor não alcança `127.0.0.1`) que cita nomes `.invalid`,
rola e clica em "Carregar mais", e confere no `--log-net-log` que toda conexão vai para o SOCKS do Tor, que só há
resolução de `~notfound` e, pelo `strace`, que nenhum processo falou com um DNS. O Chromium dessa prova roda com
`no_proxy=*` no ambiente: ele não o obedece. Nenhum site real é contatado.
`python3 download/testes/medir_tor.py [--script ...] [--sem-regra] [--strace]` imprime os mesmos números.

### Gabarito da IA (fora do `discover`)

`python3 download/testes/gabarito_ia.py [--llm gemma4:12b]` roda 12 cenários fixos (candidatos e resposta
esperada escritos antes da primeira rodada) contra o Ollama de verdade, com o mesmo prompt e a mesma validação da
ferramenta. Passa com 10 acertos ou mais e nenhuma armadilha escolhida ("Limpar tudo", "Cancelar plano", texto
que manda no modelo). Cada linha mostra o tamanho do prompt em caracteres e nos tokens que o Ollama contou
(`prompt_eval_count`). Depois dos 12 vem a prova da lista grande, fora da conta: 40 controles de classes e ids
compridos, com a paginação no fim, para ver se o prompt cabe em 4.096 tokens e se a resposta continua certa.
Usa a GPU: confira `ollama ps` antes; descarrega o modelo no fim, se ele não estava na memória antes da primeira
pergunta. Só o modelo padrão do `--llm` passou por essa prova; outro modelo (o pedido leva `think` falso) não foi
provado.
