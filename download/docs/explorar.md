# Como o `--explorar` funciona

Diagramas do `baixar_site.py --explorar`: o que acontece em cada página, quem decide o clique e por onde cada
pedido sai. O texto de referência é o `download/about.md`; o código está em `download/explorar.py` e
`download/baixar_site.py`.

## 1. Onde a exploração entra no download

O `baixar_site.py` percorre uma fila de páginas do mesmo domínio. Com `--explorar`, cada página abre no Chromium
e passa pelo `explorar.py` antes de ser salva. Os links e arquivos de todos os estados da página voltam para a
fila, e também os links e as imagens que a página mostrou e depois tirou (lista que recicla os itens da tela).

```mermaid
flowchart TD
    fila["Fila de páginas do site"] --> abre["Abre a página no Chromium"]
    abre --> explora["explorar.py rola e clica"]
    explora --> salva["Salva paginas/nome.html e as partes"]
    salva --> coleta["Coleta links e arquivos de todos os estados e do que a página mostrou e tirou"]
    coleta --> fila
    coleta --> arquivos["Baixa CSS, JavaScript e imagens"]
```

## 2. O que acontece em cada página

Primeiro a rolagem, até três medidas seguidas no fim da página não trazerem nada novo. Novidade é a página
crescer, ou entrar link, imagem ou mais de 2 linhas de texto: relógio e contagem regressiva não contam, nem na
rolagem nem no clique. Depois os cliques: só em
controle sem endereço próprio. Cada clique é medido; sem novidade, a medida é repetida 1,5 s depois (conteúdo que
chega sem pedido HTTP), e o que ainda assim não traz conteúdo é descartado. Trocou o conteúdo: sumiu um link ou uma
imagem, ou sumiu pelo menos metade do que entrou.

```mermaid
flowchart TD
    A["Página aberta no Chromium"] --> B["Rolar um passo e esperar os pedidos"]
    B --> C{"Três medidas seguidas sem novidade no fim da página?"}
    C -- "não" --> B
    C -- "sim" --> D["Listar candidatos: sem endereço, visível, habilitado, fora de formulário, sem palavra proibida"]
    D --> E{"Quantos casam com próxima ou carregar mais?"}
    E -- "não há candidato" --> Z["Salvar a página"]
    E -- "um" --> G["Clicar"]
    E -- "nenhum ou vários" --> F{"A IA local aponta um?"}
    F -- "sim" --> G
    F -- "nenhum, ou sem Ollama" --> Z
    G --> H{"O que o clique fez?"}
    H -- "somou conteúdo" --> B
    H -- "trocou o conteúdo" --> I["Guardar o estado de antes como parte-N"]
    I --> B
    H -- "nada novo, nem 1,5 s depois" --> J["Descartar o controle"]
    J --> D
    H -- "navegou" --> K["Salvar a página de antes do clique; o endereço novo vai para a fila"]
    K --> Z
    T["Teto: 300 rolagens seguidas sem clique que traga conteúdo, 200 cliques ou 15 minutos"] -. "avisa e salva o que veio" .-> Z
```

## 3. A IA na dúvida

A IA só entra quando nenhuma regra casa ou quando mais de um controle casa. Ela recebe a lista já filtrada e só
pode devolver o número de um item dela, ou "nenhum". A resposta fica guardada pelo conjunto de controles: páginas
do mesmo layout não perguntam de novo.

```mermaid
sequenceDiagram
    participant E as explorar.py
    participant M as Memória da execução
    participant O as Ollama local
    E->>M: este conjunto de controles já foi visto?
    alt já visto
        M-->>E: resposta guardada
    else conjunto novo
        E->>O: até 40 controles numa lista de até 6000 caracteres, esquema JSON fixo, modelo local
        O-->>E: índice de um controle e o tipo, ou nenhum
        Note over E: confere se o índice existe na lista e se o tipo está no esquema
        E->>M: guarda a resposta
    end
    Note over E: clica e mede. Sem conteúdo novo, o controle é descartado
    E->>O: no fim da execução, keep_alive 0 descarrega o modelo, se ele não estava na memória antes
```

## 4. Por onde cada pedido sai

Todo pedido ao site passa por `conferir()`, que só aceita `http` e `https` para endereço público. A única exceção
é o host com a porta que a pessoa digitou, quando ele já é local. A IA fala só com o Ollama desta máquina, e
modelo de nuvem do Ollama (nome terminado em `cloud`) é recusado: ele mandaria a lista de controles para fora.

```mermaid
flowchart LR
    P["Pedido comum"] --> CH{"conferir: http ou https, endereço público"}
    N["Modo navegador do curl_cffi"] --> CH
    C["Chromium"] -- "rota do Playwright e proxy de guarda" --> CH
    CH -- "recusado" --> X["Falha anotada na tela e no tráfego"]
    CH -- "sem --tor" --> D["Conecta no IP que a conferência viu"]
    CH -- "com --tor" --> T["SOCKS do Tor: o nome é resolvido na saída; o no_proxy do ambiente não vale"]
    D --> S["Site"]
    T --> S
    I["IA do explorar.py"] --> OL["Ollama em localhost:11434, direto, nunca pelo Tor"]
```

No Chromium há duas camadas. A rota do Playwright vê o primeiro endereço de cada pedido da página. Sem `--tor`, o
proxy de guarda (`guarda_do_chromium`) vê todos, inclusive redirecionamento, WebSocket e worker. Com `--tor`, o
Chromium fala com o SOCKS do Tor, que recusa endereço local, e sobe com a trava de DNS: nenhum nome é resolvido
nesta máquina.

## Limites

- Rolagem dentro de uma caixa com barra própria não é coberta: só a janela rola.
- Lista que recicla os itens da tela: os links e as imagens vistos no caminho entram na fila, mas o HTML salvo da
  própria lista tem só o trecho final.
- Texto que muda sozinho só é ignorado até 2 linhas: página com mais linhas que mudam sozinhas ainda gasta as 300
  rolagens, avisa o teto e não recebe clique. Pelo mesmo motivo, clique que traz só 1 ou 2 linhas de texto, sem
  link, sem imagem e sem a página crescer, vale como nada de novo.
- A lista mandada à IA cabe em 6.000 caracteres (os campos encolhem das classes ao texto; nenhum controle sai).
  O teto é em caracteres, não em tokens: escrita que gasta mais tokens por caractere (chinês, japonês) pode
  passar do contexto padrão do Ollama mesmo assim.
- A cópia traz o que o site entrega ao navegador. Código de servidor e banco de dados não vêm.
- O Chromium faz, por conta própria, 4 pedidos ao Google quando sobe (hora, contas, componentes e pesquisa). Eles
  não citam o site baixado; com `--tor`, vão pelo Tor.
